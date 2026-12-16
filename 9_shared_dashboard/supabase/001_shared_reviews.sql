create table public.bibi_control (
  singleton boolean primary key default true check (singleton),
  token_hash text,
  revision bigint not null default 0,
  generation bigint not null default 0,
  review_count bigint not null default 0,
  base_end bigint not null default 1791849600000
);
insert into public.bibi_control(singleton) values (true);
create table public.bibi_uploads (
  id uuid primary key,
  actor text not null,
  generation bigint not null,
  meta jsonb not null,
  chunk_count integer not null check (chunk_count between 0 and 20000),
  completed boolean not null default false,
  summary jsonb,
  created_at timestamptz not null default now()
);
create table public.bibi_chunks (
  upload_id uuid not null references public.bibi_uploads(id) on delete cascade,
  chunk_index integer not null,
  rows jsonb not null,
  primary key (upload_id,chunk_index)
);
create table public.bibi_reviews (
  key_hash text primary key,
  review_key text not null,
  data jsonb not null,
  created_at timestamptz not null default now()
);
create index bibi_uploads_created_idx on public.bibi_uploads(created_at);
alter table public.bibi_control enable row level security;
alter table public.bibi_uploads enable row level security;
alter table public.bibi_chunks enable row level security;
alter table public.bibi_reviews enable row level security;
revoke all on public.bibi_control,public.bibi_uploads,public.bibi_chunks,public.bibi_reviews from anon,authenticated;

create function public.bibi_authorize(p_token text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if p_token is null or length(p_token)<>64 or not exists (
    select 1 from public.bibi_control where singleton and token_hash=encode(sha256(convert_to(p_token,'UTF8')),'hex')
  ) then raise exception 'Unauthorized database access' using errcode='42501'; end if;
end;
$$;
revoke all on function public.bibi_authorize(text) from public,anon,authenticated;

create function public.bibi_status(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare result jsonb;
begin
  perform public.bibi_authorize(p_token);
  select jsonb_build_object('revision',revision,'count',review_count) into result from public.bibi_control where singleton;
  return result;
end;
$$;

create function public.bibi_start(p_token text,p_id uuid,p_actor text,p_meta jsonb,p_chunks integer) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare gen bigint; item public.bibi_uploads;
begin
  perform public.bibi_authorize(p_token);
  if length(p_actor) not between 1 and 200 or length(p_meta->>'name') not between 1 and 300 or
    (p_meta->>'rows')::int not between 0 and 1000000 or (p_meta->>'added')::int not between 0 and 1000000 or
    p_chunks not between 0 and 20000 then raise exception 'Invalid upload'; end if;
  select generation into gen from public.bibi_control where singleton for share;
  delete from public.bibi_uploads where not completed and created_at<now()-interval '1 day';
  insert into public.bibi_uploads(id,actor,generation,meta,chunk_count) values(p_id,p_actor,gen,p_meta,p_chunks) on conflict do nothing;
  select * into item from public.bibi_uploads where id=p_id;
  if item.actor<>p_actor or item.meta<>p_meta or item.chunk_count<>p_chunks then raise exception 'Upload ID conflict' using errcode='40001'; end if;
  return jsonb_build_object('id',p_id,'completed',item.completed);
end;
$$;

create function public.bibi_chunk(p_token text,p_id uuid,p_actor text,p_index integer,p_rows jsonb) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare item public.bibi_uploads; gen bigint; entry jsonb; r jsonb; existing jsonb;
begin
  perform public.bibi_authorize(p_token);
  select generation into gen from public.bibi_control where singleton for share;
  select * into item from public.bibi_uploads where id=p_id for update;
  if not found or item.generation<>gen then raise exception 'Upload expired; start again' using errcode='40001'; end if;
  if item.actor<>p_actor then raise exception 'Upload belongs to another visitor' using errcode='42501'; end if;
  if item.completed then return jsonb_build_object('completed',true); end if;
  if p_index<0 or p_index>=item.chunk_count or jsonb_typeof(p_rows)<>'array' or jsonb_array_length(p_rows)>500 then raise exception 'Invalid upload chunk'; end if;
  for entry in select value from jsonb_array_elements(p_rows) loop
    r:=entry->1;
    if jsonb_typeof(entry)<>'array' or jsonb_array_length(entry)<>2 or jsonb_typeof(entry->0)<>'string' or length(entry->>0)>200000 or
      jsonb_typeof(r)<>'object' or jsonb_typeof(r->'pid')<>'string' or length(r->>'pid') not between 1 and 300 or
      jsonb_typeof(r->'name')<>'string' or length(r->>'name')>2000 or jsonb_typeof(r->'txt')<>'string' or length(r->>'txt')>200000 or
      (r->>'r')::int not between 1 and 5 or (r->>'t')::bigint not between 946684800000 and 4102444800000 or
      (r->>'m1')::int not in (0,1) or (r->>'photo')::int not in (0,1) or (r->>'rel')::int not in (0,1)
      then raise exception 'Invalid review data'; end if;
  end loop;
  select rows into existing from public.bibi_chunks where upload_id=p_id and chunk_index=p_index;
  if found and existing<>p_rows then raise exception 'Chunk content changed' using errcode='40001'; end if;
  insert into public.bibi_chunks(upload_id,chunk_index,rows) values(p_id,p_index,p_rows) on conflict do nothing;
  return jsonb_build_object('saved',jsonb_array_length(p_rows));
end;
$$;

create function public.bibi_finish(p_token text,p_id uuid,p_actor text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare item public.bibi_uploads; ctl public.bibi_control; chunk_total integer; accepted integer; added integer; after_count integer; lo bigint; hi bigint; result jsonb;
begin
  perform public.bibi_authorize(p_token);
  select * into ctl from public.bibi_control where singleton for update;
  select * into item from public.bibi_uploads where id=p_id for update;
  if not found or item.generation<>ctl.generation then raise exception 'Upload expired; start again' using errcode='40001'; end if;
  if item.actor<>p_actor then raise exception 'Upload belongs to another visitor' using errcode='42501'; end if;
  if item.completed then return item.summary; end if;
  select count(*),coalesce(sum(jsonb_array_length(rows)),0) into chunk_total,accepted from public.bibi_chunks where upload_id=p_id;
  if chunk_total<>item.chunk_count or accepted<>(item.meta->>'added')::int then raise exception 'Upload is incomplete' using errcode='40001'; end if;
  with inserted as (
    insert into public.bibi_reviews(key_hash,review_key,data)
    select distinct on (entry->>0) encode(sha256(convert_to(entry->>0,'UTF8')),'hex'),entry->>0,entry->1
      from public.bibi_chunks c cross join lateral jsonb_array_elements(c.rows) entry
      where c.upload_id=p_id order by entry->>0
    on conflict(key_hash) do nothing returning data
  ) select count(*),count(*) filter(where (data->>'t')::bigint>ctl.base_end),min((data->>'t')::bigint),max((data->>'t')::bigint)
    into added,after_count,lo,hi from inserted;
  result:=jsonb_build_object('name',item.meta->>'name','rows',(item.meta->>'rows')::int,'added',added,
    'dup',coalesce((item.meta->>'dup')::int,0)+accepted-added,'bad',coalesce((item.meta->>'bad')::int,0),
    'hidden',coalesce((item.meta->>'hidden')::int,0),'after',after_count,
    'first',case when lo is null then null else to_char(to_timestamp(lo/1000.0) at time zone 'UTC','YYYY-MM-DD') end,
    'last',case when hi is null then null else to_char(to_timestamp(hi/1000.0) at time zone 'UTC','YYYY-MM-DD') end);
  update public.bibi_uploads set completed=true,summary=result where id=p_id;
  delete from public.bibi_chunks where upload_id=p_id;
  update public.bibi_control set revision=revision+1,review_count=review_count+added where singleton;
  return result;
end;
$$;

create function public.bibi_page(p_token text,p_cursor text default '',p_revision bigint default null,p_limit integer default 500) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare rev bigint; items jsonb; files jsonb; next_cursor text; n integer;
begin
  perform public.bibi_authorize(p_token);
  select revision into rev from public.bibi_control where singleton for share;
  if p_revision is not null and p_revision<>rev then raise exception 'Data changed; reload' using errcode='40001'; end if;
  if p_limit not between 1 and 500 then raise exception 'Invalid page size'; end if;
  select coalesce(jsonb_agg(jsonb_build_array(review_key,data) order by key_hash),'[]'::jsonb),max(key_hash),count(*) into items,next_cursor,n
    from (select key_hash,review_key,data from public.bibi_reviews where key_hash>p_cursor order by key_hash limit p_limit) page;
  if p_cursor='' then select coalesce(jsonb_agg(summary order by created_at,id),'[]'::jsonb) into files from public.bibi_uploads where completed; else files:='[]'::jsonb; end if;
  return jsonb_build_object('revision',rev,'rows',items,'files',files,'next_cursor',case when n=p_limit then next_cursor else null end);
end;
$$;

create function public.bibi_clear(p_token text,p_actor text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare rev bigint;
begin
  perform public.bibi_authorize(p_token);
  if length(p_actor) not between 1 and 200 then raise exception 'Invalid visitor'; end if;
  perform 1 from public.bibi_control where singleton for update;
  delete from public.bibi_reviews;
  delete from public.bibi_uploads;
  update public.bibi_control set revision=revision+1,generation=generation+1,review_count=0 where singleton returning revision into rev;
  return jsonb_build_object('revision',rev);
end;
$$;

revoke all on function public.bibi_status(text),public.bibi_start(text,uuid,text,jsonb,integer),public.bibi_chunk(text,uuid,text,integer,jsonb),public.bibi_finish(text,uuid,text),public.bibi_page(text,text,bigint,integer),public.bibi_clear(text,text) from public;
grant execute on function public.bibi_status(text),public.bibi_start(text,uuid,text,jsonb,integer),public.bibi_chunk(text,uuid,text,integer,jsonb),public.bibi_finish(text,uuid,text),public.bibi_page(text,text,bigint,integer),public.bibi_clear(text,text) to anon,authenticated,service_role;
