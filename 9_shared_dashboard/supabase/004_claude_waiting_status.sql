begin;

alter table public.bibi_ai_control
  add column if not exists claude_waiting_revision bigint;

create or replace function public.bibi_ai_pause_claude(p_token text,p_run_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; r public.bibi_ai_runs;
begin
  perform public.bibi_authorize(p_token);
  select * into c from public.bibi_ai_control where singleton for update;
  select * into r from public.bibi_ai_runs where id=p_run_id for update;
  if r.state='interrupted' and r.phase='waiting_claude' then
    return jsonb_build_object('ok',true,'revision',r.revision);
  end if;
  if r.id is null or r.state<>'running' or not c.enabled or c.lease_run is distinct from p_run_id
     or c.lease_until is null or c.lease_until<=now() then
    raise exception 'Lease lost' using errcode='40001';
  end if;
  -- Interrupted runs already follow the existing seven-day cleanup policy.
  update public.bibi_ai_runs set state='interrupted',phase='waiting_claude',detail='',updated_at=now()
    where id=p_run_id;
  update public.bibi_ai_control set lease_run=null,lease_until=null,last_error=null,
    claude_waiting_revision=r.revision where singleton;
  return jsonb_build_object('ok',true,'revision',r.revision);
end;
$$;

create or replace function public.bibi_ai_status(p_token text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; r public.bibi_ai_runs; v bigint; n bigint; state_name text;
begin
  perform public.bibi_authorize(p_token);
  select * into c from public.bibi_ai_control where singleton;
  select revision,review_count into v,n from public.bibi_control where singleton;
  select * into r from public.bibi_ai_runs where id=c.lease_run;
  state_name:=case when not c.enabled then 'disconnected'
    when c.lease_run is not null and c.lease_until>now() then 'running'
    when c.last_error is not null then 'failed'
    when c.lease_run is null and c.processed_revision<v and c.claude_waiting_revision=v then 'waiting_claude'
    when c.processed_revision<v then 'waiting' else 'complete' end;
  return jsonb_build_object('enabled',c.enabled,'state',state_name,
    'phase',r.phase,'done',coalesce(r.done,0),'total',coalesce(r.total,0),'detail',coalesce(r.detail,''),
    'pending',greatest(0,n-c.processed_count),'revision',v,'processed_revision',c.processed_revision,
    'live_run',c.live_run,'last_success',c.last_success,'error',c.last_error,
    'lease_until',c.lease_until,'worker',c.worker_name);
end;
$$;

revoke all on function public.bibi_ai_pause_claude(text,uuid) from public,anon,authenticated,service_role;
grant execute on function public.bibi_ai_pause_claude(text,uuid) to anon;

commit;
