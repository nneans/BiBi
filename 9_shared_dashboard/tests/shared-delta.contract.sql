begin;
do $test$
declare
  token text := '__TEST_TOKEN__';
  upload_a uuid := gen_random_uuid();
  upload_b uuid := gen_random_uuid();
  row_a jsonb := jsonb_build_array('#delta-a',jsonb_build_object('pid','test','name','Delta A','r',5,'txt','A','t',1791936000000,'m1',0,'photo',0,'rel',0));
  row_b jsonb := jsonb_build_array('#delta-b',jsonb_build_object('pid','test','name','Delta B','r',4,'txt','B','t',1792022400000,'m1',0,'photo',0,'rel',0));
  meta jsonb := jsonb_build_object('name','delta.csv','rows',2,'added',2,'dup',0,'bad',0,'hidden',0);
  base jsonb := public.bibi_status(token);
  result jsonb;
  stamp jsonb;
  next_cursor text;
  since bigint := (base->>'revision')::bigint;
  history bigint := (base->>'history_revision')::bigint;
  generation bigint := (base->>'generation')::bigint;
begin
  perform public.bibi_start(token,upload_a,'test-pc-a',meta,1);
  perform public.bibi_chunk(token,upload_a,'test-pc-a',0,jsonb_build_array(row_a,row_b));
  if public.bibi_status(token) is distinct from base then raise exception 'Staged reviews altered the bookmark'; end if;
  result:=public.bibi_finish(token,upload_a,'test-pc-a');
  if (result->>'added')::int is distinct from 2 then raise exception 'Two inserted rows expected'; end if;
  stamp:=public.bibi_status(token);
  if (stamp->>'revision')::bigint is distinct from since+1 or (stamp->>'history_revision')::bigint is distinct from history+1 then
    raise exception 'Review and file revisions did not advance';
  end if;
  if public.bibi_finish(token,upload_a,'test-pc-a') is distinct from result or public.bibi_status(token) is distinct from stamp then
    raise exception 'Replaying a finished upload changed its summary or revisions';
  end if;

  result:=public.bibi_changes(token,since,history,generation,'',null,null,1);
  next_cursor:=result->>'next_cursor';
  if jsonb_array_length(result->'rows') is distinct from 1 or next_cursor is null or jsonb_typeof(result->'files') is distinct from 'array' then
    raise exception 'First page lost its review, history or cursor';
  end if;
  stamp:=public.bibi_changes(token,since,history,generation,next_cursor,since+1,history+1,1);
  if jsonb_array_length(stamp->'rows') is distinct from 1 or stamp->>'next_cursor' is not null
    or stamp->>'files' is not null or stamp->'rows' is not distinct from result->'rows' then
    raise exception 'Delta cursor duplicated a review, lost a review, or repeated file history';
  end if;

  perform public.bibi_start(token,upload_b,'test-pc-b',meta||jsonb_build_object('name','duplicates.csv'),1);
  perform public.bibi_chunk(token,upload_b,'test-pc-b',0,jsonb_build_array(row_a,row_b));
  result:=public.bibi_finish(token,upload_b,'test-pc-b');
  if (result->>'added')::int is distinct from 0 or (result->>'dup')::int is distinct from 2 then
    raise exception 'Duplicate-only file counts are incorrect';
  end if;
  stamp:=public.bibi_status(token);
  if (stamp->>'revision')::bigint is distinct from since+1 or (stamp->>'history_revision')::bigint is distinct from history+2 then
    raise exception 'Duplicate-only upload altered review revision or lost file history';
  end if;
  perform public.bibi_finish(token,upload_b,'test-pc-b');
  if public.bibi_status(token) is distinct from stamp then raise exception 'Duplicate finish replay changed its history revision'; end if;
  result:=public.bibi_changes(token,since+1,history+1,generation);
  if jsonb_array_length(result->'rows') is distinct from 0 or not (result->'files' @> jsonb_build_array(jsonb_build_object('name','duplicates.csv'))) then
    raise exception 'History-only delta reloaded review rows or dropped a duplicate file';
  end if;
  begin
    perform public.bibi_changes(token,since,history,generation,next_cursor,since+1,history+1,1);
    raise exception 'Stale page was accepted after a file revision changed';
  exception when sqlstate '40001' then null; end;

  perform public.bibi_ai_enrich(token,jsonb_build_array(jsonb_build_object('key','#delta-a',
    'data',(row_a->1)||jsonb_build_object('review_id','delta-a','raw_txt','raw A'))));
  result:=public.bibi_changes(token,since+1,history+2,generation);
  if (result->>'revision')::bigint is distinct from since+2 or (result->>'history_revision')::bigint is distinct from history+2
    or jsonb_array_length(result->'rows') is distinct from 1 or result#>>'{rows,0,1,raw_txt}' is distinct from 'raw A' then
    raise exception 'Metadata change was not captured as a review update';
  end if;
  result:=public.bibi_page(token,'',since+2,1);
  if (result->>'history_revision')::bigint is distinct from history+2 or (result->>'generation')::bigint is distinct from generation then
    raise exception 'Legacy full-page signature has no synchronization bookmark';
  end if;

  perform public.bibi_clear(token,'test-clear');
  result:=public.bibi_changes(token,since+2,history+2,generation);
  if result->>'reset' is distinct from 'true' or (result->>'generation')::bigint is distinct from generation+1 then
    raise exception 'Clear generation did not force a fresh snapshot';
  end if;
  raise notice 'Shared delta, duplicate history and clear contract passed';
end;
$test$;
rollback;
