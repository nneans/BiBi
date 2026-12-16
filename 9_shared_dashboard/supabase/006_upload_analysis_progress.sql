-- Stable receipt data. Compatible with 003 alone or 003 through 005.
begin;

alter table public.bibi_uploads
  add column if not exists analysis_revision bigint check (analysis_revision>0),
  add column if not exists analysis_published_at timestamptz;
alter table public.bibi_reviews
  add column if not exists upload_id uuid references public.bibi_uploads(id) on delete set null;
create index if not exists bibi_reviews_upload_id_idx on public.bibi_reviews(upload_id)
  where upload_id is not null;
create index if not exists bibi_uploads_pending_revision_idx on public.bibi_uploads(analysis_revision)
  where completed and analysis_published_at is null and analysis_revision is not null;
create index if not exists bibi_uploads_analysis_published_idx
  on public.bibi_uploads(analysis_published_at desc,id desc)
  where completed and analysis_published_at is not null;

create or replace function public.bibi_finish(p_token text,p_id uuid,p_actor text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare item public.bibi_uploads; ctl public.bibi_control; chunk_total integer; accepted integer;
  added integer; after_count integer; lo bigint; hi bigint; bound_revision bigint; result jsonb;
  incremental boolean;
begin
  perform public.bibi_authorize(p_token);
  select * into ctl from public.bibi_control where singleton for update;
  select * into item from public.bibi_uploads where id=p_id for update;
  if not found or item.generation<>ctl.generation then raise exception 'Upload expired; start again' using errcode='40001'; end if;
  if item.actor<>p_actor then raise exception 'Upload belongs to another visitor' using errcode='42501'; end if;
  if item.completed then return item.summary; end if;
  select count(*),coalesce(sum(jsonb_array_length(rows)),0) into chunk_total,accepted from public.bibi_chunks where upload_id=p_id;
  if chunk_total<>item.chunk_count or accepted<>(item.meta->>'added')::int then raise exception 'Upload is incomplete' using errcode='40001'; end if;
  incremental:=to_jsonb(ctl) ? 'history_revision';
  if incremental then
    with inserted as (
      insert into public.bibi_reviews(key_hash,review_key,data,upload_id,change_revision)
      select distinct on (entry->>0) encode(sha256(convert_to(entry->>0,'UTF8')),'hex'),entry->>0,
        (entry->1)-'baseline_member',p_id,ctl.revision+1
        from public.bibi_chunks c cross join lateral jsonb_array_elements(c.rows) with ordinality as entries(entry,position)
        where c.upload_id=p_id order by entry->>0,c.chunk_index,position
      on conflict(key_hash) do nothing returning data
    ) select count(*),count(*) filter(where (data->>'t')::bigint>ctl.base_end),min((data->>'t')::bigint),max((data->>'t')::bigint)
      into added,after_count,lo,hi from inserted;
  else
    with inserted as (
      insert into public.bibi_reviews(key_hash,review_key,data,upload_id)
      select distinct on (entry->>0) encode(sha256(convert_to(entry->>0,'UTF8')),'hex'),entry->>0,
        (entry->1)-'baseline_member',p_id
        from public.bibi_chunks c cross join lateral jsonb_array_elements(c.rows) with ordinality as entries(entry,position)
        where c.upload_id=p_id order by entry->>0,c.chunk_index,position
      on conflict(key_hash) do nothing returning data
    ) select count(*),count(*) filter(where (data->>'t')::bigint>ctl.base_end),min((data->>'t')::bigint),max((data->>'t')::bigint)
      into added,after_count,lo,hi from inserted;
  end if;
  bound_revision:=case when added>0 then ctl.revision+1 end;
  result:=jsonb_build_object('name',item.meta->>'name','rows',(item.meta->>'rows')::int,'added',added,
    'dup',coalesce((item.meta->>'dup')::int,0)+accepted-added,'bad',coalesce((item.meta->>'bad')::int,0),
    'hidden',coalesce((item.meta->>'hidden')::int,0),'after',after_count,
    'first',case when lo is null then null else to_char(to_timestamp(lo/1000.0) at time zone 'UTC','YYYY-MM-DD') end,
    'last',case when hi is null then null else to_char(to_timestamp(hi/1000.0) at time zone 'UTC','YYYY-MM-DD') end,
    'upload_id',item.id,'upload_at',item.created_at,'analysis_revision',bound_revision);
  update public.bibi_uploads set completed=true,summary=result,analysis_revision=bound_revision where id=p_id;
  delete from public.bibi_chunks where upload_id=p_id;
  if incremental then
    update public.bibi_control set revision=coalesce(bound_revision,ctl.revision),
      history_revision=history_revision+1,review_count=review_count+added where singleton;
  else
    update public.bibi_control set revision=coalesce(bound_revision,ctl.revision),review_count=review_count+added where singleton;
  end if;
  return result;
end;
$$;

create or replace function public.bibi_ai_rows(p_token text,p_run_id uuid,p_cursor text default '') returns jsonb
language plpgsql security definer set search_path='' as $$
declare rev bigint; snapshot jsonb; augmented jsonb;
begin
  perform public.bibi_authorize(p_token);
  if not exists(select 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now()) then
    raise exception 'Lease lost' using errcode='40001';
  end if;
  select revision into rev from public.bibi_ai_runs where id=p_run_id and state='running';
  if rev is null then raise exception 'Run missing' using errcode='40001'; end if;
  snapshot:=public.bibi_page(p_token,p_cursor,rev,500);
  select coalesce(jsonb_agg(jsonb_build_array(entry->>0,(entry->1)||jsonb_build_object(
      'upload_id',u.id,'upload_at',u.created_at)) order by position),'[]'::jsonb)
    into augmented
    from jsonb_array_elements(snapshot->'rows') with ordinality as entries(entry,position)
    left join public.bibi_reviews v on v.key_hash=encode(sha256(convert_to(entry->>0,'UTF8')),'hex') and v.review_key=entry->>0
    left join public.bibi_uploads u on u.id=v.upload_id and u.completed;
  return jsonb_set(snapshot,'{rows}',augmented);
end;
$$;

create or replace function public.bibi_record_upload_publication() returns trigger
language plpgsql security invoker set search_path='' as $$
begin
  if new.processed_revision>old.processed_revision and new.last_success is not null and exists (
    select 1 from public.bibi_ai_runs r where r.id=new.live_run and r.revision=new.processed_revision
      and r.state='complete' and r.completed_at=new.last_success
  ) then
    -- Avoid taking the shared revision lock here. Claim acquires that lock before the AI lock.
    update public.bibi_uploads set analysis_published_at=new.last_success
      where completed and analysis_published_at is null and analysis_revision is not null
        and analysis_revision<=new.processed_revision;
  end if;
  return new;
end;
$$;
revoke all on function public.bibi_record_upload_publication() from public,anon,authenticated,service_role;
drop trigger if exists bibi_record_upload_publication on public.bibi_ai_control;
create trigger bibi_record_upload_publication after update of processed_revision on public.bibi_ai_control
  for each row execute function public.bibi_record_upload_publication();

create or replace function public.bibi_ai_status(p_token text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; r public.bibi_ai_runs; v bigint; n bigint; state_name text;
  waiting_revision bigint; legacy_wait boolean; upload_published jsonb;
begin
  perform public.bibi_authorize(p_token);
  select * into c from public.bibi_ai_control where singleton;
  select revision,review_count into v,n from public.bibi_control where singleton;
  select * into r from public.bibi_ai_runs where id=c.lease_run;
  legacy_wait:=coalesce(c.last_error ~ '^claude-wait-revision:[0-9]{1,16}$',false);
  waiting_revision:=case when legacy_wait then split_part(c.last_error,':',2)::bigint
    else (to_jsonb(c)->>'claude_waiting_revision')::bigint end;
  state_name:=case when not c.enabled then 'disconnected'
    when c.lease_run is not null and c.lease_until>now() then 'running'
    when c.last_error is not null and not legacy_wait then 'failed'
    when c.lease_run is null and c.processed_revision<v and waiting_revision=v then 'waiting_claude'
    when c.processed_revision<v then 'waiting' else 'complete' end;
  select coalesce(jsonb_object_agg(id::text,analysis_published_at),'{}'::jsonb) into upload_published
    from (select id,analysis_published_at from public.bibi_uploads
      where completed and analysis_published_at is not null order by analysis_published_at desc,id desc limit 250) recent;
  return jsonb_build_object('enabled',c.enabled,'state',state_name,
    'phase',r.phase,'done',coalesce(r.done,0),'total',coalesce(r.total,0),'detail',coalesce(r.detail,''),
    'pending',greatest(0,n-c.processed_count),'revision',v,'processed_revision',c.processed_revision,
    'live_run',c.live_run,'last_success',c.last_success,'error',case when not legacy_wait then c.last_error end,
    'lease_until',c.lease_until,'worker',c.worker_name,
    'running_revision',case when state_name='running' then r.revision end,
    'claude_waiting_revision',case when waiting_revision>c.processed_revision and waiting_revision<=v then waiting_revision end,
    'upload_published',upload_published);
end;
$$;

commit;
