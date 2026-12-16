begin;
do $test$
declare
  token text := '__TEST_TOKEN__';
  upload_a uuid := gen_random_uuid();
  upload_b uuid := gen_random_uuid();
  row_a jsonb := jsonb_build_array('#test-contract-a',jsonb_build_object('pid','test','name','테스트 새우','r',5,'txt','공유 저장 테스트','t',1791936000000,'m1',0,'photo',0,'rel',0));
  row_b jsonb := jsonb_build_array('#test-contract-b',jsonb_build_object('pid','test','name','테스트 새우','r',4,'txt','다른 PC 테스트','t',1792022400000,'m1',0,'photo',0,'rel',0));
  meta jsonb := jsonb_build_object('name','contract.csv','rows',1,'added',1,'dup',0,'bad',0,'hidden',0);
  result jsonb;
  prior_count bigint;
  prior_version bigint;
begin
  result := public.bibi_status(token);
  prior_count := (result->>'count')::bigint;
  perform public.bibi_start(token,upload_a,'contract-test',meta,1);
  perform public.bibi_chunk(token,upload_a,'contract-test',0,jsonb_build_array(row_a));
  if (public.bibi_status(token)->>'count')::bigint <> prior_count then raise exception 'Staging changed visible reviews'; end if;
  result := public.bibi_finish(token,upload_a,'contract-test');
  if (result->>'added')::int <> 1 then raise exception 'First review was not inserted'; end if;
  result := public.bibi_finish(token,upload_a,'contract-test');
  if (public.bibi_status(token)->>'count')::bigint <> prior_count+1 then raise exception 'Retry duplicated review'; end if;
  perform public.bibi_start(token,upload_b,'contract-test',meta,1);
  perform public.bibi_chunk(token,upload_b,'contract-test',0,jsonb_build_array(row_a));
  result := public.bibi_finish(token,upload_b,'contract-test');
  if (result->>'added')::int <> 0 or (result->>'dup')::int <> 1 then raise exception 'Cross-PC duplicate was not excluded'; end if;
  result := public.bibi_page(token,'',null,1);
  prior_version := (result->>'revision')::bigint;
  upload_b := gen_random_uuid();
  perform public.bibi_start(token,upload_b,'contract-test',meta,1);
  perform public.bibi_chunk(token,upload_b,'contract-test',0,jsonb_build_array(row_b));
  perform public.bibi_finish(token,upload_b,'contract-test');
  begin
    perform public.bibi_page(token,'',prior_version,1);
    raise exception 'Changed pagination version was silently accepted';
  exception when sqlstate '40001' then null; end;
  begin
    perform public.bibi_status('wrong-token');
    raise exception 'Invalid access token was accepted';
  exception when insufficient_privilege then null; end;
  upload_b := gen_random_uuid();
  perform public.bibi_start(token,upload_b,'contract-test',meta,1);
  perform public.bibi_chunk(token,upload_b,'contract-test',0,jsonb_build_array(row_b));
  perform public.bibi_clear(token,'contract-test');
  begin
    perform public.bibi_finish(token,upload_b,'contract-test');
    raise exception 'Old upload resurrected cleared data';
  exception when sqlstate '40001' then null; end;
  if (public.bibi_status(token)->>'count')::bigint <> 0 then raise exception 'Clear failed'; end if;
  raise notice 'All database contract checks passed';
end;
$test$;
rollback;
