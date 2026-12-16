-- Shared revision is the durable backlog. No worker is enabled until PC enrollment.
create table public.bibi_ai_control (
  singleton boolean primary key default true check(singleton),
  enabled boolean not null default false,
  live_run uuid, processed_revision bigint not null default -1,
  processed_count bigint not null default 0,
  lease_run uuid, lease_until timestamptz, worker_name text,
  last_success timestamptz, last_error text
);
insert into public.bibi_ai_control(singleton) values(true);
create table public.bibi_ai_runs (
  id uuid primary key, revision bigint not null, review_count bigint not null,
  base_end bigint not null, state text not null default 'running',
  phase text not null default 'prepare', done integer not null default 0,
  total integer not null default 0, detail text not null default '',
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  completed_at timestamptz, meta jsonb
);
create table public.bibi_ai_chunks (
  run_id uuid not null references public.bibi_ai_runs(id) on delete cascade,
  path text not null, part integer not null, total integer not null,
  sha256 text not null, body text not null, verified boolean not null default false, primary key(run_id,path,part)
);
create table public.bibi_ai_assets (
  run_id uuid not null references public.bibi_ai_runs(id) on delete cascade,
  path text not null, sha256 text not null, body_gzip bytea not null,
  primary key(run_id,path)
);
create index bibi_ai_runs_completed_idx on public.bibi_ai_runs(completed_at);
alter table public.bibi_ai_control enable row level security;
alter table public.bibi_ai_runs enable row level security;
alter table public.bibi_ai_chunks enable row level security;
alter table public.bibi_ai_assets enable row level security;
revoke all on public.bibi_ai_control,public.bibi_ai_runs,public.bibi_ai_chunks,public.bibi_ai_assets from public,anon,authenticated;

create function public.bibi_ai_status(p_token text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; r public.bibi_ai_runs; v bigint; n bigint;
begin
  perform public.bibi_authorize(p_token);
  select * into c from public.bibi_ai_control where singleton;
  select revision,review_count into v,n from public.bibi_control where singleton;
  select * into r from public.bibi_ai_runs where id=c.lease_run;
  return jsonb_build_object('enabled',c.enabled,'state',
    case when not c.enabled then 'disconnected'
      when c.lease_run is not null and c.lease_until>now() then 'running'
      when c.last_error is not null then 'failed'
      when c.processed_revision<v then 'waiting' else 'complete' end,
    'phase',r.phase,'done',coalesce(r.done,0),'total',coalesce(r.total,0),'detail',coalesce(r.detail,''),
    'pending',greatest(0,n-c.processed_count),'revision',v,'processed_revision',c.processed_revision,
    'live_run',c.live_run,'last_success',c.last_success,'error',c.last_error,
    'lease_until',c.lease_until,'worker',c.worker_name);
end;
$$;

create function public.bibi_ai_claim(p_token text,p_worker text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; b public.bibi_control; run uuid;
begin
  perform public.bibi_authorize(p_token);
  if p_worker is null or length(p_worker) not between 1 and 80 then raise exception 'Invalid worker'; end if;
  select * into b from public.bibi_control where singleton for share;
  select * into c from public.bibi_ai_control where singleton for update;
  if not c.enabled then return jsonb_build_object('idle',true,'reason','disabled'); end if;
  if c.lease_run is not null and c.lease_until>now() then return jsonb_build_object('idle',true,'reason','busy'); end if;
  if c.processed_revision>=b.revision then return jsonb_build_object('idle',true,'reason','unchanged'); end if;
  if c.lease_run is not null then update public.bibi_ai_runs set state='interrupted',updated_at=now() where id=c.lease_run and state='running'; end if;
  run:=gen_random_uuid();
  insert into public.bibi_ai_runs(id,revision,review_count,base_end) values(run,b.revision,b.review_count,b.base_end);
  update public.bibi_ai_control set lease_run=run,lease_until=now()+interval '10 minutes',worker_name=p_worker,last_error=null where singleton;
  return jsonb_build_object('run_id',run,'revision',b.revision,'review_count',b.review_count,'base_end',b.base_end);
end;
$$;

create function public.bibi_ai_heartbeat(p_token text,p_run_id uuid,p_phase text,p_done integer,p_total integer,p_detail text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  perform 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now() for update;
  if not found then raise exception 'Lease lost' using errcode='40001'; end if;
  if p_phase is null or p_phase not in ('prepare','download','analyse','maps','keywords','export','publish')
    or p_done is null or p_total is null or p_done<0 or p_total<p_done or p_total>1000000 or length(coalesce(p_detail,''))>200 then raise exception 'Invalid progress'; end if;
  update public.bibi_ai_runs set phase=p_phase,done=p_done,total=p_total,detail=coalesce(p_detail,''),updated_at=now() where id=p_run_id and state='running';
  update public.bibi_ai_control set lease_until=now()+interval '10 minutes' where singleton;
  return jsonb_build_object('ok',true);
end;
$$;

create function public.bibi_ai_rows(p_token text,p_run_id uuid,p_cursor text default '') returns jsonb
language plpgsql security definer set search_path='' as $$
declare rev bigint;
begin
  perform public.bibi_authorize(p_token);
  if not exists(select 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now()) then raise exception 'Lease lost' using errcode='40001'; end if;
  select revision into rev from public.bibi_ai_runs where id=p_run_id and state='running';
  if rev is null then raise exception 'Run missing' using errcode='40001'; end if;
  return public.bibi_page(p_token,p_cursor,rev,500);
end;
$$;

create function public.bibi_ai_asset_put(p_token text,p_run_id uuid,p_path text,p_index integer,p_total integer,p_sha256 text,p_body text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare old public.bibi_ai_chunks;
begin
  perform public.bibi_authorize(p_token);
  perform 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now() for update;
  if not found then raise exception 'Lease lost' using errcode='40001'; end if;
  if p_path is null or p_path !~ '^/((mdl|asp)\.json|(m|mk|fl)/s[0-9]{2,4}\.json)$'
    or p_total is null or p_total not between 1 and 128 or p_index is null or p_index<0 or p_index>=p_total
    or p_sha256 is null or p_sha256 !~ '^[a-f0-9]{64}$' or p_body is null or length(p_body) not between 1 and 250000
    or length(p_body)%4<>0 or p_body !~ '^[A-Za-z0-9+/]*={0,2}$' then raise exception 'Invalid asset chunk'; end if;
  select * into old from public.bibi_ai_chunks where run_id=p_run_id and path=p_path and part=p_index;
  if found and (old.total<>p_total or old.sha256<>p_sha256 or old.body<>p_body) then raise exception 'Chunk conflict' using errcode='40001'; end if;
  insert into public.bibi_ai_chunks(run_id,path,part,total,sha256,body) values(p_run_id,p_path,p_index,p_total,p_sha256,p_body) on conflict do nothing;
  update public.bibi_ai_control set lease_until=now()+interval '10 minutes' where singleton;
  return jsonb_build_object('ok',true);
end;
$$;

create function public.bibi_ai_staged_get(p_token text,p_run_id uuid,p_path text,p_total integer,p_sha256 text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare n integer; mn integer; mx integer; bytes bytea;
begin
  perform public.bibi_authorize(p_token);
  if not exists(select 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now()) then raise exception 'Lease lost' using errcode='40001'; end if;
  select count(*),min(part),max(part),decode(string_agg(body,'' order by part),'base64') into n,mn,mx,bytes
    from public.bibi_ai_chunks where run_id=p_run_id and path=p_path and total=p_total and sha256=p_sha256;
  if n<>p_total or mn<>0 or mx<>p_total-1 or encode(sha256(bytes),'hex')<>p_sha256 then raise exception 'Incomplete asset' using errcode='40001'; end if;
  return jsonb_build_object('body',encode(bytes,'base64'));
end;
$$;
create function public.bibi_ai_validate_asset(p_token text,p_run_id uuid,p_path text,p_total integer,p_sha256 text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  perform 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now() for update;
  if not found then raise exception 'Lease lost' using errcode='40001'; end if;
  perform public.bibi_ai_staged_get(p_token,p_run_id,p_path,p_total,p_sha256);
  update public.bibi_ai_chunks set verified=true where run_id=p_run_id and path=p_path and total=p_total and sha256=p_sha256;
  return jsonb_build_object('ok',true);
end;
$$;

create function public.bibi_ai_run_status(p_token text,p_run_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  return jsonb_build_object('complete',exists(select 1 from public.bibi_ai_runs where id=p_run_id and state='complete'),
    'live_run',(select live_run from public.bibi_ai_control where singleton));
end;
$$;
create function public.bibi_ai_publish(p_token text,p_run_id uuid,p_manifest jsonb,p_meta jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; r public.bibi_ai_runs; a jsonb; asset_bytes bytea; n integer; mx integer; mn integer; declared integer; sha text;
begin
  perform public.bibi_authorize(p_token);
  select * into c from public.bibi_ai_control where singleton for update;
  select * into r from public.bibi_ai_runs where id=p_run_id for update;
  if r.state='complete' then return jsonb_build_object('published',true,'idempotent',true,'live_run',c.live_run); end if;
  if not c.enabled or c.lease_run is distinct from p_run_id or c.lease_until<=now() or r.id is null or r.state<>'running' then raise exception 'Lease lost' using errcode='40001'; end if;
  if r.revision<c.processed_revision then raise exception 'Stale run' using errcode='40001'; end if;
  if jsonb_typeof(p_manifest) is distinct from 'array' or jsonb_array_length(p_manifest) not between 2 and 1024 then raise exception 'Invalid manifest'; end if;
  if not exists(select 1 from jsonb_array_elements(p_manifest) m where m->>'path'='/mdl.json')
    or not exists(select 1 from jsonb_array_elements(p_manifest) m where m->>'path'='/asp.json')
    or (select count(distinct m->>'path') from jsonb_array_elements(p_manifest) m)<>jsonb_array_length(p_manifest) then raise exception 'Incomplete manifest'; end if;
  if jsonb_typeof(p_meta) is distinct from 'object' or p_meta->>'until' is null or (p_meta->>'until') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
    or coalesce(p_meta->>'checkpoint_id','') !~ '^[a-f0-9]{64}$' or coalesce(p_meta->>'source_commit','') !~ '^[a-f0-9]{40}$'
    or (p_meta->>'review_count')::bigint is distinct from r.review_count or coalesce((p_meta->>'products')::integer,0)<1 then raise exception 'Invalid provenance'; end if;
  for a in select value from jsonb_array_elements(p_manifest) loop
    declared:=(a->>'total')::integer; sha:=a->>'sha256';
    if a->>'path' is null or (a->>'path') !~ '^/((mdl|asp)\.json|(m|mk|fl)/s[0-9]{2,4}\.json)$' or declared not between 1 and 128 or sha !~ '^[a-f0-9]{64}$' then raise exception 'Invalid manifest asset'; end if;
    select count(*),min(part),max(part),decode(string_agg(body,'' order by part),'base64') into n,mn,mx,asset_bytes
      from public.bibi_ai_chunks where run_id=p_run_id and path=a->>'path' and total=declared and sha256=sha and verified;
    if n<>declared or mn<>0 or mx<>declared-1 or encode(sha256(asset_bytes),'hex')<>sha or substring(asset_bytes from 1 for 2)<>decode('1f8b','hex') then raise exception 'Incomplete or corrupt asset'; end if;
    insert into public.bibi_ai_assets(run_id,path,sha256,body_gzip) values(p_run_id,a->>'path',sha,asset_bytes);
  end loop;
  update public.bibi_ai_runs set state='complete',phase='publish',meta=p_meta,completed_at=now(),updated_at=now() where id=p_run_id;
  update public.bibi_ai_control set live_run=p_run_id,processed_revision=r.revision,processed_count=r.review_count,
    lease_run=null,lease_until=null,last_success=now(),last_error=null where singleton;
  delete from public.bibi_ai_chunks where run_id=p_run_id;
  -- Retain the current and previous snapshot; older tabs receive an explicit refresh error.
  delete from public.bibi_ai_runs where id<>p_run_id and completed_at is not null and id not in
    (select id from public.bibi_ai_runs where completed_at is not null order by completed_at desc limit 2);
  delete from public.bibi_ai_runs where state in ('failed','interrupted') and created_at<now()-interval '7 days';
  return jsonb_build_object('published',true,'live_run',p_run_id);
end;
$$;

create function public.bibi_ai_fail(p_token text,p_run_id uuid,p_error text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  perform 1 from public.bibi_ai_control where singleton and lease_run=p_run_id for update;
  if not found then raise exception 'Lease lost' using errcode='40001'; end if;
  update public.bibi_ai_runs set state='failed',updated_at=now() where id=p_run_id and state='running';
  update public.bibi_ai_control set lease_run=null,lease_until=null,last_error=left(coalesce(p_error,'분석 실패'),200) where singleton;
  return jsonb_build_object('ok',true);
end;
$$;

create function public.bibi_ai_asset_get(p_token text,p_path text,p_run_id uuid default null) returns jsonb
language plpgsql security definer set search_path='' as $$
declare chosen uuid; result jsonb;
begin
  perform public.bibi_authorize(p_token);
  select coalesce(p_run_id,live_run) into chosen from public.bibi_ai_control where singleton;
  if chosen is null then return null; end if;
  if not exists(select 1 from public.bibi_ai_runs where id=chosen and state='complete') then raise exception 'Snapshot expired' using errcode='40001'; end if;
  select jsonb_build_object('body',encode(body_gzip,'base64'),'sha256',sha256,'run_id',run_id) into result
    from public.bibi_ai_assets where run_id=chosen and path=p_path;
  return coalesce(result,'{"missing":true}'::jsonb);
end;
$$;

-- Metadata enrichment never changes review content, identity, score, date or count.
create function public.bibi_ai_enrich(p_token text,p_rows jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare item jsonb; r jsonb; changed integer:=0; n integer; key text;
begin
  perform public.bibi_authorize(p_token);
  if jsonb_typeof(p_rows) is distinct from 'array' or jsonb_array_length(p_rows)>500 then raise exception 'Invalid metadata rows'; end if;
  perform 1 from public.bibi_control where singleton for update;
  for item in select value from jsonb_array_elements(p_rows) loop
    key:=item->>'key'; r:=item->'data';
    if key is null or length(key)>200000 or coalesce(r->>'review_id','')='' or length(r->>'review_id')>300
      or length(coalesce(r->>'related_review_id',''))>300 or length(coalesce(r->>'raw_txt',''))>200000 then raise exception 'Invalid review metadata'; end if;
    update public.bibi_reviews set data=data||jsonb_build_object('review_id',r->>'review_id','related_review_id',coalesce(r->>'related_review_id',''),'raw_txt',r->>'raw_txt')
      where key_hash=encode(sha256(convert_to(key,'UTF8')),'hex') and review_key=key and data->>'pid'=r->>'pid'
      and data->>'txt'=r->>'txt'
      and (data->>'t')::bigint=(r->>'t')::bigint and (data->>'r')::integer=(r->>'r')::integer
      and (data->>'review_id' is distinct from r->>'review_id' or data->>'related_review_id' is distinct from coalesce(r->>'related_review_id','') or data->>'raw_txt' is distinct from r->>'raw_txt');
    get diagnostics n=row_count; changed:=changed+n;
  end loop;
  if changed>0 then update public.bibi_control set revision=revision+1 where singleton; end if;
  return jsonb_build_object('updated',changed);
end;
$$;

revoke all on function public.bibi_ai_status(text),public.bibi_ai_claim(text,text),public.bibi_ai_heartbeat(text,uuid,text,integer,integer,text),public.bibi_ai_rows(text,uuid,text),public.bibi_ai_asset_put(text,uuid,text,integer,integer,text,text),public.bibi_ai_publish(text,uuid,jsonb,jsonb),public.bibi_ai_fail(text,uuid,text),public.bibi_ai_asset_get(text,text,uuid),public.bibi_ai_enrich(text,jsonb) from public;
grant execute on function public.bibi_ai_status(text),public.bibi_ai_claim(text,text),public.bibi_ai_heartbeat(text,uuid,text,integer,integer,text),public.bibi_ai_rows(text,uuid,text),public.bibi_ai_asset_put(text,uuid,text,integer,integer,text,text),public.bibi_ai_publish(text,uuid,jsonb,jsonb),public.bibi_ai_fail(text,uuid,text),public.bibi_ai_asset_get(text,text,uuid),public.bibi_ai_enrich(text,jsonb) to anon,authenticated,service_role;
revoke all on function public.bibi_ai_staged_get(text,uuid,text,integer,text),public.bibi_ai_validate_asset(text,uuid,text,integer,text) from public;
grant execute on function public.bibi_ai_staged_get(text,uuid,text,integer,text),public.bibi_ai_validate_asset(text,uuid,text,integer,text) to anon,authenticated,service_role;
revoke all on function public.bibi_ai_run_status(text,uuid) from public;
grant execute on function public.bibi_ai_run_status(text,uuid) to anon,authenticated,service_role;
