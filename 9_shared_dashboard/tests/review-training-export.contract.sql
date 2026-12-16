-- After review-training-export.setup.sql followed by 008 on a fresh database.
begin;

set local role anon;
do $test$
begin
  begin
    perform source_row from public.bibi_review_training_sources;
    raise exception 'Public access to raw review snapshots';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_ai_training_examples('wrong');
    raise exception 'Export accepted a missing server token';
  exception when insufficient_privilege then null; end;
  if (public.bibi_ai_training_examples(repeat('t',64))->>'count')::int is distinct from 2 then
    raise exception 'Authorized RPC was not available to the Worker role';
  end if;
end $test$;
reset role;

do $test$
declare
  token text:=repeat('t',64);
  prior uuid:='20000000-0000-4000-8000-000000000001';
  unresolvable uuid:='20000000-0000-4000-8000-000000000002';
  followup uuid:='20000000-0000-4000-8000-000000000003';
  stable uuid:='20000000-0000-4000-8000-000000000004';
  newest uuid:='20000000-0000-4000-8000-000000000006';
  first_page jsonb; page jsonb; claim jsonb; checked jsonb; stamp jsonb; run uuid;
  gzip text:='H4sIAAAAAAACA6uuBQBDv6ajAgAAAA==';
  digest text:=encode(sha256(decode(gzip,'base64')),'hex');
  manifest jsonb; provenance jsonb; asset text;
begin
  if not exists(select from public.bibi_review_training_sources where correction_id=prior and backfilled) or
      exists(select from public.bibi_review_training_sources where correction_id=unresolvable) then
    raise exception 'Backfill did not require an exact original source match';
  end if;
  first_page:=public.bibi_ai_training_examples(token,null,null,null,null,1);
  stamp:=first_page->'snapshot';
  if first_page->>'count' is distinct from '2' or first_page->>'unresolved_count' is distinct from '1' or
      first_page->>'next_cursor' is distinct from followup::text or first_page#>>'{corrections,0,id}' is distinct from followup::text or
      first_page#>>'{rows,0,1,raw_txt}' is distinct from '한 달 뒤 배송도 느렸어요' or
      first_page#>>'{rows,0,1,related_review_id}' is distinct from 'root-sample' or
      first_page#>>'{rows,0,1,m1}' is distinct from '1' or first_page#>>'{rows,0,1,r}' is distinct from '5' or
      first_page#>>'{corrections,0,confirmed_at}' is null or first_page#>>'{corrections,0,applied_at}' is not null then
    raise exception 'Latest accepted label, exact fallback raw and followup lineage mismatch';
  end if;
  page:=public.bibi_ai_training_examples(token,followup,(stamp->>'revision')::bigint,(stamp->>'generation')::bigint,(stamp->>'processed_revision')::bigint,1);
  if page->'snapshot' is distinct from stamp or page->>'next_cursor' is not null or page#>>'{corrections,0,id}' is distinct from stable::text or
      page->>'corrections_sha256' is distinct from encode(sha256(convert_to(followup::text||E'\n'||stable::text,'UTF8')),'hex') or
      page->>'corrections_sha256' is distinct from first_page->>'corrections_sha256' then raise exception 'Inconsistent keyset page or digest'; end if;

  perform public.bibi_review_submit(token,newest,'creator','#sample3','correct','[{"aspect":"texture","quote":"식감이 아쉬워요"}]');
  checked:=public.bibi_review_decide(token,newest,'reviewer',true);
  begin
    perform public.bibi_ai_training_examples(token,followup,(stamp->>'revision')::bigint,(stamp->>'generation')::bigint,(stamp->>'processed_revision')::bigint,1);
    raise exception 'Approval did not invalidate old page stamp';
  exception when serialization_failure then null; end;
  if public.bibi_ai_enrich(token,'[{"key":"#sample3","data":{"review_id":"sample3","pid":"test2","r":4,"t":1792022400000,"txt":"정상","raw_txt":"원문을 정정했어요"}}]')->>'updated'<>'1' then
    raise exception 'Re-enrich fixture did not run';
  end if;
  if checked is distinct from public.bibi_review_decide(token,newest,'reviewer',true) or
      (select count(*) from public.bibi_review_training_sources where correction_id=newest)<>1 then raise exception 'Approval replay mutated source'; end if;
  page:=public.bibi_ai_training_examples(token);
  stamp:=page->'snapshot';
  if page#>>'{corrections,1,id}' is distinct from newest::text or page#>>'{rows,1,1,raw_txt}' is distinct from '식감이 아쉬워요' or
      page#>>'{corrections,1,source_text_sha256}' is distinct from encode(sha256(convert_to('식감이 아쉬워요','UTF8')),'hex') or
      (page#>'{rows,1,1}') ? 'unrelated' then raise exception 'Approval-bound raw source disappeared or changed on enrichment'; end if;

  -- Live analysis still binds only to its current shared raw source.
  update public.bibi_ai_control set enabled=true where singleton;
  claim:=public.bibi_ai_claim(token,'fixture'); run:=(claim->>'run_id')::uuid;
  if run is null or exists(select from jsonb_array_elements(public.bibi_ai_corrections(token,run)->'corrections') c where c->>'id'=newest::text) then
    raise exception 'Historical training copy replaced the live analysis identity check';
  end if;
  manifest:=jsonb_build_array(jsonb_build_object('path','/mdl.json','total',1,'sha256',digest),
    jsonb_build_object('path','/asp.json','total',1,'sha256',digest));
  foreach asset in array array['/mdl.json','/asp.json'] loop
    perform public.bibi_ai_asset_put(token,run,asset,0,1,digest,gzip);
    perform public.bibi_ai_validate_asset(token,run,asset,1,digest);
  end loop;
  provenance:=jsonb_build_object('until','2026-11-24','checkpoint_id',repeat('a',64),
    'source_commit',repeat('b',40),'products',1,'review_count',3,'review_corrections_sha256',claim->>'review_corrections_sha256');
  perform public.bibi_ai_publish(token,run,manifest,provenance);
  begin
    perform public.bibi_ai_training_examples(token,followup,(stamp->>'revision')::bigint,(stamp->>'generation')::bigint,(stamp->>'processed_revision')::bigint,1);
    raise exception 'Publication did not invalidate a changing applied timestamp';
  exception when serialization_failure then null; end;
  if public.bibi_ai_training_examples(token)#>>'{corrections,0,applied_at}' is null then raise exception 'Training export did not show first applied time'; end if;

  stamp:=public.bibi_ai_training_examples(token)->'snapshot';
  perform public.bibi_clear(token,'fixture');
  begin
    perform public.bibi_ai_training_examples(token,followup,(stamp->>'revision')::bigint,(stamp->>'generation')::bigint,(stamp->>'processed_revision')::bigint,1);
    raise exception 'Old generation remained readable through stale continuation';
  exception when serialization_failure then null; end;
  if public.bibi_ai_training_examples(token)->>'count' is distinct from '0' or
      public.bibi_ai_training_examples(token)->>'unresolved_count' is distinct from '0' then raise exception 'Previous generation entered training'; end if;
end $test$;

rollback;
