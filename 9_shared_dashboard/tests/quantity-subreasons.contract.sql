-- Execute only against an isolated database after the quantity migration.
begin;
do $test$
declare token text:=repeat('t',64); old_id uuid:=gen_random_uuid(); proposed uuid:=gen_random_uuid();
  raw text:='900g만 들어 있었어요.'; evidence jsonb; legacy jsonb; invalid jsonb; saved jsonb; claim jsonb;
begin
  update public.bibi_control set token_hash=encode(sha256(convert_to(token,'UTF8')),'hex'),review_count=1 where singleton;
  insert into public.bibi_reviews(key_hash,review_key,data) values(encode(sha256(convert_to('#quantity-test','UTF8')),'hex'),
    '#quantity-test',jsonb_build_object('pid','sample','name','fixture','r',4,'t',1791936000000,'m1',0,'rel',0,'raw_txt',raw));
  legacy:=jsonb_build_array(jsonb_build_object('aspect','quantity','quote',raw));
  evidence:=jsonb_build_array(jsonb_build_object('aspect','quantity','quote',raw,'subreason','weight'),
    jsonb_build_object('aspect','quantity','quote',raw,'subreason','count'));
  perform public.bibi_review_submit(token,old_id,'fixture','#quantity-test','correct',legacy);
  perform public.bibi_review_decide(token,old_id,'fixture',true);
  for invalid in select value from jsonb_array_elements(jsonb_build_array(
      '[{"aspect":"taste","quote":"900g만 들어 있었어요.","subreason":"size"}]'::jsonb,
      '[{"aspect":"quantity","quote":"900g만 들어 있었어요.","subreason":null}]'::jsonb,
      '[{"aspect":"quantity","quote":"900g만 들어 있었어요.","subreason":"bad"}]'::jsonb,
      jsonb_build_array(evidence->0,evidence->0))) loop
    begin
      perform public.bibi_review_submit(token,proposed,'fixture','#quantity-test','correct',invalid);
      raise exception 'Invalid subtype was accepted';
    exception when raise_exception then if sqlerrm='Invalid subtype was accepted' then raise; end if; end;
  end loop;
  saved:=public.bibi_review_submit(token,proposed,'fixture','#quantity-test','correct',evidence);
  if saved->'evidence' is distinct from evidence or saved is distinct from
      public.bibi_review_submit(token,proposed,'fixture','#quantity-test','correct',evidence) then
    raise exception 'Typed evidence was modified or could not replay';
  end if;
  perform public.bibi_review_decide(token,proposed,'fixture',true);
  if public.bibi_review_submit(token,old_id,'fixture','#quantity-test','correct',legacy)->'evidence' is distinct from legacy then
    raise exception 'Prior evidence changed';
  end if;
  update public.bibi_ai_control set enabled=true where singleton;
  claim:=public.bibi_ai_claim(token,'fixture');
  if (public.bibi_ai_corrections(token,(claim->>'run_id')::uuid)#>'{corrections,0,evidence}') is distinct from evidence or
      claim->>'review_corrections_sha256' is distinct from encode(sha256(convert_to(proposed::text,'UTF8')),'hex') then
    raise exception 'Claim changed the typed evidence or approval ID digest';
  end if;
  if (public.bibi_ai_training_examples(token)#>'{corrections,0,evidence}') is distinct from evidence then
    raise exception 'Training export lost the optional subtype';
  end if;
end $test$;
rollback;
