-- Run on an isolated database with 001, 002, 003 and 007 installed.
begin;

set local role anon;
do $test$
begin
  begin
    perform id from public.bibi_review_corrections;
    raise exception 'Anonymous ledger access';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_review_list('wrong');
    raise exception 'Anonymous list without the server token';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_review_decide('wrong','10000000-0000-4000-8000-000000000001','forged',true);
    raise exception 'Direct anonymous approval without the server token';
  exception when insufficient_privilege then null; end;
end $test$;
reset role;

do $test$
declare
  token text:=repeat('t',64);
  a uuid:='10000000-0000-4000-8000-000000000001';
  b uuid:='10000000-0000-4000-8000-000000000002';
  c uuid:='10000000-0000-4000-8000-000000000003';
  rejected uuid:='10000000-0000-4000-8000-000000000004';
  stale uuid:='10000000-0000-4000-8000-000000000005';
  raw text:='배송이 늦었어요. 새우는 맛있어요.';
  reasons jsonb:='[{"aspect":"delivery","quote":"배송이 늦었어요"}]';
  empty_digest text:=encode(sha256(convert_to('','UTF8')),'hex');
  gzip text:='H4sIAAAAAAACA6uuBQBDv6ajAgAAAA==';
  digest text:=encode(sha256(decode(gzip,'base64')),'hex');
  claim jsonb; page jsonb; run uuid; checked jsonb; provenance jsonb; manifest jsonb; asset text; monday text;
begin
  update public.bibi_control set token_hash=encode(sha256(convert_to(token,'UTF8')),'hex'),review_count=3 where singleton;
  insert into public.bibi_reviews(key_hash,review_key,data)
    select encode(sha256(convert_to(key,'UTF8')),'hex'),key,source from (values
      ('#first',jsonb_build_object('pid','product','raw_txt',raw,'txt','다른 화면 텍스트')),
      ('#second',jsonb_build_object('pid','product','txt','없어요 없어요')),
      ('old-key',jsonb_build_object('pid','product','review_id','third','txt','할인했어요'))
    ) as rows(key,source);
  update public.bibi_ai_control set processed_revision=0,processed_count=3 where singleton;
  if public.bibi_ai_claim(token,'fixture')->>'reason'<>'disabled' then raise exception 'Disabled worker claimed'; end if;
  update public.bibi_ai_control set enabled=true where singleton;

  begin
    perform public.bibi_review_submit(token,a,'creator','#missing','correct',reasons);
    raise exception 'Unknown review submitted';
  exception when raise_exception then if sqlerrm='Unknown review submitted' then raise; end if; end;
  begin
    perform public.bibi_review_submit(token,a,'creator','#first','correct','[{"aspect":"quality","quote":"다른 화면 텍스트"}]');
    raise exception 'Display text accepted instead of raw';
  exception when raise_exception then if sqlerrm='Display text accepted instead of raw' then raise; end if; end;
  begin
    perform public.bibi_review_submit(token,a,'creator','#second','correct','[{"aspect":"quality","quote":"없어요"}]');
    raise exception 'Repeated quote accepted';
  exception when raise_exception then if sqlerrm='Repeated quote accepted' then raise; end if; end;
  checked:=public.bibi_review_submit(token,a,'creator','#first','correct',reasons);
  if checked->>'status'<>'pending' or checked is distinct from public.bibi_review_submit(token,a,'creator','#first','correct',reasons) then
    raise exception 'Pending submit/retry mismatch';
  end if;
  begin
    perform public.bibi_review_submit(token,a,'other-visitor','#first','correct',reasons);
    raise exception 'Cross-visitor ID collision accepted';
  exception when serialization_failure then null; end;
  perform public.bibi_review_submit(token,b,'creator','#second','dismiss','[]');
  perform public.bibi_review_submit(token,rejected,'creator','old-key','dismiss','[]');
  page:=public.bibi_review_list(token,'pending',null,2);
  monday:=to_char(date_trunc('week',now() at time zone 'Asia/Seoul'),'YYYY-MM-DD');
  if page->>'next_cursor'<>b::text or (page#>>array['week_events',monday,'pending'])::int<>3 or
      public.bibi_review_list(token,'pending',b,2) ? 'week_events' then raise exception 'Queue pagination or weekly counts'; end if;
  if public.bibi_review_decide(token,rejected,'reviewer',false)->>'status'<>'rejected' or
      public.bibi_ai_claim(token,'fixture')->>'reason'<>'unchanged' then raise exception 'Unapproved review queued work'; end if;
  perform public.bibi_review_submit(token,stale,'creator','old-key','dismiss','[]');
  update public.bibi_reviews set data=data||'{"raw_txt":"업로드 원문이 바뀌었어요"}'::jsonb where review_key='old-key';
  begin
    perform public.bibi_review_decide(token,stale,'reviewer',true);
    raise exception 'Stale source accepted';
  exception when serialization_failure then null; end;

  checked:=public.bibi_review_decide(token,a,'reviewer',true);
  if checked->>'status'<>'confirmed' or checked->>'revision'<>'1' or
      checked is distinct from public.bibi_review_decide(token,a,'reviewer',true) or
      public.bibi_status(token)->>'count'<>'3' then raise exception 'Confirmation changed review count or repeated'; end if;
  begin
    perform public.bibi_review_decide(token,a,'reviewer',false);
    raise exception 'Contradictory terminal decision accepted';
  exception when serialization_failure then null; end;
  claim:=public.bibi_ai_claim(token,'fixture'); run:=(claim->>'run_id')::uuid;
  page:=public.bibi_ai_corrections(token,run);
  if claim->>'review_corrections_count'<>'1' or claim->>'revision'<>'1' or
      page->>'corrections_sha256'<>encode(sha256(convert_to(a::text,'UTF8')),'hex') or
      page#>>'{corrections,0,source_text_sha256}'<>encode(sha256(convert_to(raw,'UTF8')),'hex') then
    raise exception 'Claim did not bind exact raw source and canonical ID';
  end if;
  perform public.bibi_review_decide(token,b,'reviewer',true);
  perform public.bibi_review_submit(token,c,'creator','#first','dismiss','[]');
  perform public.bibi_review_decide(token,c,'reviewer',true);
  if page is distinct from public.bibi_ai_corrections(token,run) then raise exception 'Active claim was not pinned'; end if;
  checked:=public.bibi_review_list(token,'confirmed');
  if checked#>>'{items,0,id}' is distinct from a::text or checked#>>'{items,0,superseded}' is distinct from 'true' or
      checked#>>'{items,1,superseded}' is distinct from 'false' or checked#>>'{items,2,superseded}' is distinct from 'false' then
    raise exception 'New confirmed decision did not identify only the prior exact-source decision as superseded';
  end if;

  manifest:=jsonb_build_array(jsonb_build_object('path','/mdl.json','total',1,'sha256',digest),
    jsonb_build_object('path','/asp.json','total',1,'sha256',digest));
  foreach asset in array array['/mdl.json','/asp.json'] loop
    perform public.bibi_ai_asset_put(token,run,asset,0,1,digest,gzip);
    perform public.bibi_ai_validate_asset(token,run,asset,1,digest);
  end loop;
  provenance:=jsonb_build_object('until','2026-11-24','checkpoint_id',repeat('a',64),
    'source_commit',repeat('b',40),'products',1,'review_count',3);
  begin
    perform public.bibi_ai_publish(token,run,manifest,provenance);
    raise exception 'Old worker published with no correction receipt';
  exception when serialization_failure then null; end;
  begin
    perform public.bibi_ai_publish(token,run,manifest,provenance||jsonb_build_object('review_corrections_sha256',empty_digest));
    raise exception 'Wrong correction receipt accepted';
  exception when serialization_failure then null; end;
  if exists(select from public.bibi_ai_assets where run_id=run) or
      jsonb_array_length(public.bibi_review_list(token,'applied')->'items')<>0 then raise exception 'Partial publish persisted'; end if;
  perform public.bibi_ai_publish(token,run,manifest,provenance||jsonb_build_object('review_corrections_sha256',claim->>'review_corrections_sha256'));
  perform public.bibi_ai_publish(token,run,manifest,'{}');
  if public.bibi_review_list(token,'applied')#>>'{items,0,id}'<>a::text or
      public.bibi_review_list(token,'applied')#>>'{items,0,superseded}' is distinct from 'false' or
      (public.bibi_review_list(token,'applied')#>>array['week_events',monday,'applied'])::int<>1 then raise exception 'Applied history missing or duplicated'; end if;

  claim:=public.bibi_ai_claim(token,'fixture'); run:=(claim->>'run_id')::uuid;
  page:=public.bibi_ai_corrections(token,run,null,1);
  if claim->>'revision'<>'3' or claim->>'review_corrections_count'<>'2' or page->>'next_cursor'<>b::text or
      page#>>'{corrections,0,id}'<>b::text or page->>'corrections_sha256'<>encode(sha256(convert_to(b::text||E'\n'||c::text,'UTF8')),'hex') or
      public.bibi_ai_corrections(token,run,b,1)#>>'{corrections,0,id}'<>c::text then raise exception 'Latest correction did not supersede or page correctly'; end if;

  update public.bibi_ai_control set lease_until=now()-interval '1 second' where singleton;
  begin
    perform public.bibi_ai_corrections(token,run);
    raise exception 'Expired worker fetched the snapshot';
  exception when serialization_failure then null; end;
end $test$;

rollback;
