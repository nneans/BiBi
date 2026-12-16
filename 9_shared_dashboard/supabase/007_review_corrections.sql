-- Corrections are server-authorized decisions on exact shared source reviews.
begin;

create table public.bibi_review_corrections (
  id uuid primary key,
  generation bigint not null,
  key_hash text not null,
  review_key text not null,
  review_id text not null,
  product_id text not null,
  source_text_sha256 text not null,
  decision text not null check (decision in ('correct','dismiss')),
  evidence jsonb not null
);
create index bibi_review_corrections_source_idx
  on public.bibi_review_corrections(generation,product_id,review_id,source_text_sha256);

create table public.bibi_review_correction_events (
  correction_id uuid not null references public.bibi_review_corrections(id),
  status text not null check (status in ('pending','confirmed','rejected','applied')),
  actor text not null,
  revision bigint,
  run_id uuid,
  created_at timestamptz not null default now(),
  primary key (correction_id,status),
  check ((status in ('confirmed','applied')) = (revision is not null)),
  check ((status='applied') = (run_id is not null))
);
create index bibi_review_correction_events_status_idx on public.bibi_review_correction_events(status,correction_id);
create index bibi_review_correction_events_created_idx on public.bibi_review_correction_events(created_at);

create table public.bibi_ai_review_correction_snapshots (
  run_id uuid primary key references public.bibi_ai_runs(id) on delete cascade,
  corrections jsonb not null,
  corrections_sha256 text not null
);

alter table public.bibi_review_corrections enable row level security;
alter table public.bibi_review_correction_events enable row level security;
alter table public.bibi_ai_review_correction_snapshots enable row level security;
revoke all on public.bibi_review_corrections,public.bibi_review_correction_events,
  public.bibi_ai_review_correction_snapshots from public,anon,authenticated,service_role;

create function public.bibi_review_id(p_key text,p_data jsonb) returns text
language sql immutable set search_path='' as $$
  select btrim(coalesce(nullif(p_data->>'review_id',''),case when left(p_key,1)='#' then substr(p_key,2) end),E' \t\n\r');
$$;
-- A legacy backup key and a direct #id key may resolve to the same review ID.
-- The analysis PC uses the first shared row by key hash for an exact ID match.
create index bibi_reviews_correction_id_idx on public.bibi_reviews(public.bibi_review_id(review_key,data),key_hash);

create function public.bibi_review_source(p_key text,p_data jsonb)
returns table(review_id text,product_id text,source_text text)
language sql immutable set search_path='' as $$
  with identity as (
    select public.bibi_review_id(p_key,p_data) as rid,
      p_data->>'pid' as pid,
      case when p_data ? 'raw_txt' then p_data->'raw_txt' else p_data->'txt' end as raw
  )
  select rid,pid,raw#>>'{}' from identity where rid<>'' and length(rid)<=300
    and (left(p_key,1)<>'#' or substr(p_key,2)=rid)
    and pid ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$'
    and jsonb_typeof(raw)='string' and length(raw#>>'{}')>0;
$$;

create function public.bibi_review_canonical_key(p_review_id text) returns text
language sql stable set search_path='' as $$
  select key_hash from public.bibi_reviews where public.bibi_review_id(review_key,data)=p_review_id order by key_hash limit 1;
$$;

create function public.bibi_review_item(p_id uuid) returns jsonb
language sql stable set search_path='' as $$
  select jsonb_build_object('id',c.id,'review_key',c.review_key,'review_id',c.review_id,'product_id',c.product_id,
    'decision',c.decision,'evidence',c.evidence,'status',coalesce(a.status,f.status,r.status,p.status),
    'created_at',p.created_at,'decided_at',coalesce(f.created_at,r.created_at),'applied_at',a.created_at,'revision',f.revision,
    'superseded',f.status is not null and a.status is null and exists (
      select 1 from public.bibi_review_corrections newer
      join public.bibi_review_correction_events decision on decision.correction_id=newer.id and decision.status='confirmed'
      where newer.generation=c.generation and newer.product_id=c.product_id and newer.review_id=c.review_id
        and newer.source_text_sha256=c.source_text_sha256 and decision.revision>f.revision
    ))
  from public.bibi_review_corrections c
  join public.bibi_review_correction_events p on p.correction_id=c.id and p.status='pending'
  left join public.bibi_review_correction_events f on f.correction_id=c.id and f.status='confirmed'
  left join public.bibi_review_correction_events r on r.correction_id=c.id and r.status='rejected'
  left join public.bibi_review_correction_events a on a.correction_id=c.id and a.status='applied'
  where c.id=p_id;
$$;

create function public.bibi_review_submit(p_token text,p_id uuid,p_actor text,p_review_key text,p_decision text,p_evidence jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare generation_id bigint; review_hash text; row_source record; prior public.bibi_review_corrections;
  quote_text text; reason jsonb; quote_start integer;
begin
  perform public.bibi_authorize(p_token);
  if p_id is null or p_actor is null or length(p_actor) not between 1 and 200 or
     p_review_key is null or length(p_review_key) not between 1 and 200000 or
     p_decision is null or p_decision not in ('dismiss','correct') or jsonb_typeof(p_evidence) is distinct from 'array' then
    raise exception 'Invalid review correction';
  end if;
  if jsonb_array_length(p_evidence)>25 or (jsonb_array_length(p_evidence)=0)<>(p_decision='dismiss') then
    raise exception 'Invalid review correction evidence';
  end if;
  select generation into generation_id from public.bibi_control where singleton for share;
  select * into prior from public.bibi_review_corrections where id=p_id;
  if found then
    if (prior.review_key,prior.decision,prior.evidence) is distinct from (p_review_key,p_decision,p_evidence) or
       not exists(select 1 from public.bibi_review_correction_events where correction_id=p_id and status='pending' and actor=p_actor) then
      raise exception 'Correction replay conflict' using errcode='40001';
    end if;
    return public.bibi_review_item(p_id);
  end if;
  review_hash:=encode(sha256(convert_to(p_review_key,'UTF8')),'hex');
  select s.* into row_source from public.bibi_reviews r cross join lateral public.bibi_review_source(r.review_key,r.data) s
    where r.key_hash=review_hash and r.review_key=p_review_key;
  if not found or public.bibi_review_canonical_key(row_source.review_id) is distinct from review_hash then
    raise exception 'Canonical shared review not found';
  end if;
  for reason in select value from jsonb_array_elements(p_evidence) loop
    if jsonb_typeof(reason) is distinct from 'object' or reason-array['aspect','quote']<>'{}'::jsonb or
       jsonb_typeof(reason->'aspect') is distinct from 'string' or jsonb_typeof(reason->'quote') is distinct from 'string' or
       reason->>'aspect' not in ('taste','freshness','quality','delivery','packaging','price','quantity','texture',
       'cooking_convenience','cooking_result','ingredient_composition','description_match','overall_satisfaction') then
      raise exception 'Invalid review correction evidence';
    end if;
    quote_text:=reason->>'quote';
    quote_start:=strpos(row_source.source_text,quote_text);
    if length(quote_text)>500 or quote_text !~ '[^[:space:]]' or quote_start=0 or
       strpos(substr(row_source.source_text,quote_start+1),quote_text)>0 then
      raise exception 'Review evidence must match the source exactly once';
    end if;
  end loop;
  if (select count(distinct value) from jsonb_array_elements(p_evidence))<>jsonb_array_length(p_evidence) then
    raise exception 'Repeated review evidence';
  end if;
  insert into public.bibi_review_corrections(id,generation,key_hash,review_key,review_id,product_id,source_text_sha256,decision,evidence)
    values(p_id,generation_id,review_hash,p_review_key,row_source.review_id,row_source.product_id,
      encode(sha256(convert_to(row_source.source_text,'UTF8')),'hex'),p_decision,p_evidence) on conflict (id) do nothing;
  if found then
    insert into public.bibi_review_correction_events(correction_id,status,actor) values(p_id,'pending',p_actor);
  else
    select * into prior from public.bibi_review_corrections where id=p_id;
    if (prior.review_key,prior.decision,prior.evidence) is distinct from (p_review_key,p_decision,p_evidence) or
       not exists(select 1 from public.bibi_review_correction_events where correction_id=p_id and status='pending' and actor=p_actor) then
      raise exception 'Correction replay conflict' using errcode='40001';
    end if;
  end if;
  return public.bibi_review_item(p_id);
end;
$$;

create function public.bibi_review_decide(p_token text,p_id uuid,p_actor text,p_approved boolean) returns jsonb
language plpgsql security definer set search_path='' as $$
declare ctl public.bibi_control; proposal public.bibi_review_corrections; prior_status text; approved_revision bigint;
begin
  perform public.bibi_authorize(p_token);
  if p_id is null or p_actor is null or length(p_actor) not between 1 and 200 or p_approved is null then
    raise exception 'Invalid review decision';
  end if;
  select * into ctl from public.bibi_control where singleton for update;
  select * into proposal from public.bibi_review_corrections where id=p_id;
  if not found then raise exception 'Review correction not found'; end if;
  select status into prior_status from public.bibi_review_correction_events
    where correction_id=p_id and status in ('confirmed','rejected');
  if found then
    if (prior_status='confirmed')<>p_approved then raise exception 'Correction decision conflict' using errcode='40001'; end if;
    return public.bibi_review_item(p_id);
  end if;
  if p_approved then
    if proposal.generation<>ctl.generation or public.bibi_review_canonical_key(proposal.review_id) is distinct from proposal.key_hash or not exists (
      select 1 from public.bibi_reviews r cross join lateral public.bibi_review_source(r.review_key,r.data) s
      where r.key_hash=proposal.key_hash and r.review_key=proposal.review_key and s.review_id=proposal.review_id and
        s.product_id=proposal.product_id and encode(sha256(convert_to(s.source_text,'UTF8')),'hex')=proposal.source_text_sha256
    ) then raise exception 'Canonical shared review changed' using errcode='40001'; end if;
    update public.bibi_control set revision=revision+1 where singleton returning revision into approved_revision;
  end if;
  insert into public.bibi_review_correction_events(correction_id,status,actor,revision)
    values(p_id,case when p_approved then 'confirmed' else 'rejected' end,p_actor,approved_revision);
  return public.bibi_review_item(p_id);
end;
$$;

create function public.bibi_review_list(p_token text,p_state text default 'pending',p_cursor uuid default null,p_limit integer default 25) returns jsonb
language plpgsql security definer set search_path='' as $$
declare items jsonb; next_id text; weekly jsonb;
begin
  perform public.bibi_authorize(p_token);
  if p_state is null or p_state not in ('pending','confirmed','rejected','applied') or p_limit is null or p_limit not between 1 and 100 then
    raise exception 'Invalid review correction page';
  end if;
  with page as (
    select e.correction_id as id,row_number() over(order by e.correction_id) as position
    from public.bibi_review_correction_events e where status=p_state and (p_cursor is null or e.correction_id>p_cursor)
      and not exists(select 1 from public.bibi_review_correction_events later where later.correction_id=e.correction_id and
        ((p_state='pending' and later.status in ('confirmed','rejected')) or (p_state='confirmed' and later.status='applied')))
    order by e.correction_id limit p_limit+1
  ) select coalesce(jsonb_agg(public.bibi_review_item(id) order by id) filter(where position<=p_limit),'[]'::jsonb),
     case when count(*)>p_limit then max(id::text) filter(where position=p_limit) end into items,next_id from page;
  if p_cursor is null then
    with weeks as (
      select date_trunc('week',created_at at time zone 'Asia/Seoul') as monday,
        count(*) filter(where status='pending') as pending,
        count(*) filter(where status='confirmed') as confirmed,
        count(*) filter(where status='rejected') as rejected,
        count(*) filter(where status='applied') as applied
      from public.bibi_review_correction_events
      where created_at>=(date_trunc('week',now() at time zone 'Asia/Seoul')-interval '11 weeks') at time zone 'Asia/Seoul'
      group by 1
    ) select coalesce(jsonb_object_agg(to_char(monday,'YYYY-MM-DD'),to_jsonb(weeks)-'monday'),'{}'::jsonb) into weekly from weeks;
  end if;
  return jsonb_build_object('items',items,'next_cursor',next_id) ||
    case when p_cursor is null then jsonb_build_object('week_events',weekly) else '{}'::jsonb end;
end;
$$;

-- Capture exact decisions under the same control lock and existing claim rules.
create or replace function public.bibi_ai_claim(p_token text,p_worker text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c public.bibi_ai_control; b public.bibi_control; run uuid; frozen jsonb; digest text;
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
  with newest as (
    select distinct on (a.product_id,a.review_id) a.id,a.review_id,a.product_id,a.source_text_sha256,a.decision,a.evidence
    from public.bibi_review_correction_events e join public.bibi_review_corrections a on a.id=e.correction_id
    join public.bibi_reviews r on r.key_hash=a.key_hash and r.review_key=a.review_key
    cross join lateral public.bibi_review_source(r.review_key,r.data) s
    where e.status='confirmed' and e.revision<=b.revision and a.generation=b.generation and s.review_id=a.review_id
      and public.bibi_review_canonical_key(a.review_id)=a.key_hash
      and s.product_id=a.product_id and encode(sha256(convert_to(s.source_text,'UTF8')),'hex')=a.source_text_sha256
    order by a.product_id,a.review_id,e.revision desc
  ) select coalesce(jsonb_agg(to_jsonb(newest) order by id),'[]'::jsonb),
    encode(sha256(convert_to(coalesce(string_agg(id::text,E'\n' order by id),''),'UTF8')),'hex') into frozen,digest from newest;
  insert into public.bibi_ai_review_correction_snapshots(run_id,corrections,corrections_sha256) values(run,frozen,digest);
  update public.bibi_ai_control set lease_run=run,lease_until=now()+interval '10 minutes',worker_name=p_worker,last_error=null where singleton;
  return jsonb_build_object('run_id',run,'revision',b.revision,'review_count',b.review_count,'base_end',b.base_end,
    'review_corrections_count',jsonb_array_length(frozen),'review_corrections_sha256',digest);
end;
$$;

create function public.bibi_ai_corrections(p_token text,p_run_id uuid,p_cursor uuid default null,p_limit integer default 100) returns jsonb
language plpgsql security definer set search_path='' as $$
declare frozen public.bibi_ai_review_correction_snapshots; rev bigint; items jsonb; next_id text;
begin
  perform public.bibi_authorize(p_token);
  if p_limit is null or p_limit not between 1 and 100 then raise exception 'Invalid review correction page'; end if;
  if not exists(select 1 from public.bibi_ai_control where singleton and enabled and lease_run=p_run_id and lease_until>now()) then
    raise exception 'Lease lost' using errcode='40001';
  end if;
  select revision into rev from public.bibi_ai_runs where id=p_run_id and state='running';
  select * into frozen from public.bibi_ai_review_correction_snapshots where run_id=p_run_id;
  if rev is null or not found then raise exception 'Correction snapshot missing' using errcode='40001'; end if;
  with page as (
    select value,value->>'id' as id,row_number() over(order by value->>'id') as position
    from jsonb_array_elements(frozen.corrections) where p_cursor is null or value->>'id'>p_cursor::text
    order by id limit p_limit+1
  ) select coalesce(jsonb_agg(value order by id) filter(where position<=p_limit),'[]'::jsonb),
    case when count(*)>p_limit then max(id) filter(where position=p_limit) end into items,next_id from page;
  return jsonb_build_object('revision',rev,'count',jsonb_array_length(frozen.corrections),
    'corrections_sha256',frozen.corrections_sha256,'corrections',items,'next_cursor',next_id);
end;
$$;

create function public.bibi_record_applied_review_corrections() returns trigger
language plpgsql security definer set search_path='' as $$
declare frozen public.bibi_ai_review_correction_snapshots;
begin
  select * into frozen from public.bibi_ai_review_correction_snapshots where run_id=new.id;
  if not found or jsonb_array_length(frozen.corrections)=0 then return new; end if;
  if new.meta->>'review_corrections_sha256' is distinct from frozen.corrections_sha256 then
    raise exception 'Approved review corrections were not acknowledged' using errcode='40001';
  end if;
  insert into public.bibi_review_correction_events(correction_id,status,actor,revision,run_id)
    select (value->>'id')::uuid,'applied','analysis-worker',new.revision,new.id
    from jsonb_array_elements(frozen.corrections) on conflict (correction_id,status) do nothing;
  return new;
end;
$$;
create trigger bibi_ai_apply_review_corrections after update of state on public.bibi_ai_runs
  for each row when (new.state='complete' and old.state is distinct from new.state)
  execute function public.bibi_record_applied_review_corrections();

revoke all on function public.bibi_review_id(text,jsonb),public.bibi_review_source(text,jsonb),public.bibi_review_canonical_key(text),
  public.bibi_review_item(uuid),public.bibi_record_applied_review_corrections()
  from public,anon,authenticated,service_role;
revoke all on function public.bibi_review_submit(text,uuid,text,text,text,jsonb),public.bibi_review_decide(text,uuid,text,boolean),
  public.bibi_review_list(text,text,uuid,integer),public.bibi_ai_corrections(text,uuid,uuid,integer)
  from public,anon,authenticated,service_role;
grant execute on function public.bibi_review_submit(text,uuid,text,text,text,jsonb),public.bibi_review_decide(text,uuid,text,boolean),
  public.bibi_review_list(text,text,uuid,integer),public.bibi_ai_corrections(text,uuid,uuid,integer) to anon;

commit;
