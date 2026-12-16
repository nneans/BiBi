-- Run on an isolated clean fixture database after migrations 001–003 and 006,
-- or after migrations 001–006. All fixture changes roll back.
begin;
do $test$
declare
  token text:='__TEST_TOKEN__';
  actor text:='receipt-fixture';
  old_id uuid:=gen_random_uuid(); a_id uuid:=gen_random_uuid();
  b_id uuid:=gen_random_uuid(); dup_id uuid:=gen_random_uuid(); next_run uuid:=gen_random_uuid();
  old_data jsonb:=jsonb_build_object('pid','test','name','Legacy','txt','old','r',5,'t',1791936000000,'m1',0,'photo',0,'rel',0);
  a_row jsonb:=jsonb_build_array('#receipt-a',old_data||jsonb_build_object('name','A','txt','one'));
  b_row jsonb:=jsonb_build_array('#receipt-b',old_data||jsonb_build_object('name','B','txt','two'));
  meta jsonb:=jsonb_build_object('name','same-filename.csv','rows',1,'added',1,'dup',0,'bad',0,'hidden',0);
  manifest jsonb:='[{"path":"/mdl.json","total":1,"sha256":"__SHA__"},{"path":"/asp.json","total":1,"sha256":"__SHA__"}]';
  a_receipt jsonb; b_receipt jsonb; dup_receipt jsonb; claim jsonb; status jsonb; page jsonb; a_row_data jsonb;
  run uuid; a_rev bigint; b_rev bigint; k text; initial_time text;
begin
  insert into public.bibi_uploads(id,actor,generation,meta,chunk_count,completed,summary)
    values(old_id,actor,0,meta,0,true,meta);
  insert into public.bibi_reviews(key_hash,review_key,data)
    values(encode(sha256(convert_to('#old','UTF8')),'hex'),'#old',old_data);
  update public.bibi_control set revision=1,review_count=1 where singleton;
  update public.bibi_ai_control set enabled=true where singleton;

  perform public.bibi_start(token,a_id,actor,meta,1);
  perform public.bibi_chunk(token,a_id,actor,0,jsonb_build_array(a_row));
  if exists(select 1 from public.bibi_uploads where id=a_id and (completed or analysis_revision is not null)) then
    raise exception 'Staged upload already has a receipt';
  end if;
  a_receipt:=public.bibi_finish(token,a_id,actor);
  a_rev:=(a_receipt->>'analysis_revision')::bigint;
  if a_rev is distinct from 2 or a_receipt->>'upload_id' is distinct from a_id::text
     or a_receipt->>'upload_at' is null or public.bibi_finish(token,a_id,actor) is distinct from a_receipt then
    raise exception 'Receipt ID, date, or revision is missing or unstable';
  end if;
  page:=public.bibi_page(token,'',null,500);
  if not (page->'files' @> jsonb_build_array(a_receipt,meta))
     or exists(select 1 from jsonb_array_elements(page->'rows') row where (row->1) ? 'upload_id' or (row->1) ? 'upload_at') then
    raise exception 'Public history dropped an upload or leaked worker-only row membership';
  end if;

  claim:=public.bibi_ai_claim(token,actor); run:=(claim->>'run_id')::uuid;
  page:=public.bibi_ai_rows(token,run,'');
  select row->1 into a_row_data from jsonb_array_elements(page->'rows') row where row->>0='#receipt-a';
  if a_row_data->>'upload_id' is distinct from a_id::text or a_row_data->>'upload_at' is distinct from a_receipt->>'upload_at'
     or not exists(select 1 from jsonb_array_elements(page->'rows') row where row->>0='#old'
          and (row->1) ? 'upload_id' and row->1->>'upload_id' is null) then
    raise exception 'Worker membership was not immutable or was guessed for a legacy review';
  end if;
  perform public.bibi_start(token,b_id,actor,meta,1);
  perform public.bibi_chunk(token,b_id,actor,0,jsonb_build_array(b_row));
  b_receipt:=public.bibi_finish(token,b_id,actor);
  b_rev:=(b_receipt->>'analysis_revision')::bigint;
  status:=public.bibi_ai_status(token);
  if b_rev is distinct from a_rev+1 or (status->>'revision')::bigint is distinct from b_rev
     or (status->>'running_revision')::bigint is distinct from a_rev then
    raise exception 'Older active analysis was confused with newer upload history';
  end if;
  perform public.bibi_start(token,dup_id,actor,meta,1);
  perform public.bibi_chunk(token,dup_id,actor,0,jsonb_build_array(a_row));
  dup_receipt:=public.bibi_finish(token,dup_id,actor);
  if (dup_receipt->>'added')::int is distinct from 0 or dup_receipt->>'analysis_revision' is not null
     or (select upload_id from public.bibi_reviews where review_key='#receipt-a') is distinct from a_id
     or (public.bibi_status(token)->>'revision')::bigint is distinct from b_rev then
    raise exception 'Duplicate finish changed the analysis queue or first upload membership';
  end if;

  foreach k in array array['/mdl.json','/asp.json'] loop
    perform public.bibi_ai_asset_put(token,run,k,0,1,'__SHA__','__GZIP__');
    perform public.bibi_ai_validate_asset(token,run,k,1,'__SHA__');
  end loop;
  perform public.bibi_ai_publish(token,run,manifest,jsonb_build_object(
    'until','2026-11-21','checkpoint_id',repeat('a',64),'source_commit',repeat('b',40),
    'products',1,'review_count',claim->'review_count'));
  status:=public.bibi_ai_status(token);
  initial_time:=status->'upload_published'->>a_id::text;
  if initial_time is null or initial_time is distinct from status->>'last_success'
     or (status->'upload_published') ? b_id::text or (status->'upload_published') ? dup_id::text
     or public.bibi_finish(token,a_id,actor) is distinct from a_receipt then
    raise exception 'Publication timestamp was guessed, omitted, or rewrote the first receipt';
  end if;

  claim:=public.bibi_ai_claim(token,actor); run:=(claim->>'run_id')::uuid;
  if to_regprocedure('public.bibi_ai_pause_claude(text,uuid)') is null then
    perform public.bibi_ai_fail(token,run,'claude-wait-revision:'||b_rev);
  else
    perform public.bibi_ai_pause_claude(token,run);
  end if;
  status:=public.bibi_ai_status(token);
  if status->>'state' is distinct from 'waiting_claude' or (status->>'claude_waiting_revision')::bigint is distinct from b_rev
     or status->>'error' is not null then
    raise exception 'Claude wait revision missing or displayed as failed';
  end if;

  insert into public.bibi_ai_runs(id,revision,review_count,base_end,state,phase,completed_at)
    values(next_run,b_rev,3,0,'complete','publish',now()+interval '1 minute');
  update public.bibi_ai_control set processed_revision=b_rev,processed_count=3,
    last_success=now()+interval '1 minute',live_run=next_run,last_error=null where singleton;
  status:=public.bibi_ai_status(token);
  if status->'upload_published'->>a_id::text is distinct from initial_time
     or status->'upload_published'->>b_id::text is distinct from status->>'last_success' then
    raise exception 'A later publication rewrote the first publication receipt';
  end if;
  raise notice 'Immutable upload and first-publication receipts passed';
end
$test$;
rollback;
