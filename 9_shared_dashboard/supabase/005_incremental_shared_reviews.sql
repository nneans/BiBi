-- Keep review revisions separate from upload history so duplicate-only files
-- remain visible without invalidating analytics or reloading review rows.
begin;

alter table public.bibi_control add column history_revision bigint not null default 0;
alter table public.bibi_reviews add column change_revision bigint not null default 0;
create index bibi_reviews_change_revision_idx on public.bibi_reviews(change_revision, key_hash);

create or replace function public.bibi_status(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare result jsonb;
begin
  perform public.bibi_authorize(p_token);
  select jsonb_build_object('revision', revision, 'history_revision', history_revision,
    'generation', generation, 'count', review_count, 'delta_version', 1) into result
    from public.bibi_control where singleton;
  return result;
end;
$$;

create or replace function public.bibi_finish(p_token text,p_id uuid,p_actor text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare item public.bibi_uploads; ctl public.bibi_control; chunk_total integer; accepted integer;
  added integer; after_count integer; lo bigint; hi bigint; result jsonb;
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
    insert into public.bibi_reviews(key_hash,review_key,data,change_revision)
    select distinct on (entry->>0) encode(sha256(convert_to(entry->>0,'UTF8')),'hex'),entry->>0,
      (entry->1)-'baseline_member',ctl.revision+1
      from public.bibi_chunks c cross join lateral jsonb_array_elements(c.rows) with ordinality as entries(entry, position)
      where c.upload_id=p_id order by entry->>0,c.chunk_index,position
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
  update public.bibi_control set
    revision=revision+case when added>0 then 1 else 0 end,
    history_revision=history_revision+1,review_count=review_count+added where singleton;
  return result;
end;
$$;

create or replace function public.bibi_page(p_token text,p_cursor text default '',p_revision bigint default null,p_limit integer default 500) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare ctl public.bibi_control; items jsonb; files jsonb; next_cursor text; n integer;
begin
  perform public.bibi_authorize(p_token);
  select * into ctl from public.bibi_control where singleton for share;
  if p_revision is not null and p_revision<>ctl.revision then raise exception 'Data changed; reload' using errcode='40001'; end if;
  if p_limit not between 1 and 500 then raise exception 'Invalid page size'; end if;
  select coalesce(jsonb_agg(jsonb_build_array(review_key,data) order by key_hash),'[]'::jsonb),max(key_hash),count(*) into items,next_cursor,n
    from (select key_hash,review_key,data from public.bibi_reviews where key_hash>p_cursor order by key_hash limit p_limit) page;
  if p_cursor='' then select coalesce(jsonb_agg(summary order by created_at,id),'[]'::jsonb) into files from public.bibi_uploads where completed; else files:='[]'::jsonb; end if;
  return jsonb_build_object('revision',ctl.revision,'history_revision',ctl.history_revision,'generation',ctl.generation,
    'count',ctl.review_count,'delta_version',1,'rows',items,'files',files,'next_cursor',case when n=p_limit then next_cursor else null end);
end;
$$;

create function public.bibi_changes(p_token text,p_since bigint,p_history_since bigint,p_generation bigint,
  p_cursor text default '',p_revision bigint default null,p_history_revision bigint default null,p_limit integer default 500) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare ctl public.bibi_control; stamp jsonb; items jsonb; files jsonb; next_cursor text; n integer;
  cursor_revision bigint; cursor_key text;
begin
  perform public.bibi_authorize(p_token);
  if p_since is null or p_since<0 or p_history_since is null or p_history_since<0 or p_generation is null or p_generation<0
    or p_limit is null or p_limit not between 1 and 500 or p_cursor is null
    or (p_revision is null)<>(p_history_revision is null)
    or (p_cursor<>'' and (p_revision is null or p_cursor !~ '^[0-9]{1,16}:[a-f0-9]{64}$'))
    then raise exception 'Invalid change page'; end if;
  select * into ctl from public.bibi_control where singleton for share;
  stamp:=jsonb_build_object('revision',ctl.revision,'history_revision',ctl.history_revision,
    'generation',ctl.generation,'count',ctl.review_count,'delta_version',1);
  if p_generation<>ctl.generation or p_since>ctl.revision or p_history_since>ctl.history_revision then
    return stamp||jsonb_build_object('reset',true);
  end if;
  if p_revision is not null and (p_revision<>ctl.revision or p_history_revision<>ctl.history_revision) then
    raise exception 'Data changed; restart change pages' using errcode='40001';
  end if;
  cursor_revision:=case when p_cursor='' then p_since else split_part(p_cursor,':',1)::bigint end;
  cursor_key:=case when p_cursor='' then '' else split_part(p_cursor,':',2) end;
  if p_cursor<>'' and (cursor_revision<=p_since or cursor_revision>ctl.revision) then raise exception 'Invalid change cursor'; end if;
  with numbered as (
    select page.*,row_number() over (order by change_revision,key_hash) as position
    from (select change_revision,key_hash,review_key,data from public.bibi_reviews
      where change_revision>p_since and change_revision<=ctl.revision
        and (change_revision,key_hash)>(cursor_revision,cursor_key)
      order by change_revision,key_hash limit p_limit+1) page
  ) select coalesce(jsonb_agg(jsonb_build_array(review_key,data) order by change_revision,key_hash)
        filter (where position<=p_limit),'[]'::jsonb),count(*),
        max(change_revision::text||':'||key_hash) filter (where position=p_limit)
    into items,n,next_cursor from numbered;
  if p_cursor='' and p_history_since<>ctl.history_revision then
    select coalesce(jsonb_agg(summary order by created_at,id),'[]'::jsonb) into files from public.bibi_uploads where completed;
  end if;
  return stamp||jsonb_build_object('rows',items,'files',files,'next_cursor',case when n>p_limit then next_cursor else null end);
end;
$$;

create or replace function public.bibi_ai_enrich(p_token text,p_rows jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare item jsonb; r jsonb; changed integer:=0; n integer; key text; next_revision bigint;
begin
  perform public.bibi_authorize(p_token);
  if jsonb_typeof(p_rows) is distinct from 'array' or jsonb_array_length(p_rows)>500 then raise exception 'Invalid metadata rows'; end if;
  select revision+1 into next_revision from public.bibi_control where singleton for update;
  for item in select value from jsonb_array_elements(p_rows) loop
    key:=item->>'key'; r:=item->'data';
    if key is null or length(key)>200000 or coalesce(r->>'review_id','')='' or length(r->>'review_id')>300
      or length(coalesce(r->>'related_review_id',''))>300 or length(coalesce(r->>'raw_txt',''))>200000 then raise exception 'Invalid review metadata'; end if;
    update public.bibi_reviews set data=data||jsonb_build_object('review_id',r->>'review_id','related_review_id',coalesce(r->>'related_review_id',''),'raw_txt',r->>'raw_txt'),
      change_revision=next_revision
      where key_hash=encode(sha256(convert_to(key,'UTF8')),'hex') and review_key=key and data->>'pid'=r->>'pid'
      and data->>'txt'=r->>'txt'
      and (data->>'t')::bigint=(r->>'t')::bigint and (data->>'r')::integer=(r->>'r')::integer
      and (data->>'review_id' is distinct from r->>'review_id' or data->>'related_review_id' is distinct from coalesce(r->>'related_review_id','') or data->>'raw_txt' is distinct from r->>'raw_txt');
    get diagnostics n=row_count; changed:=changed+n;
  end loop;
  if changed>0 then update public.bibi_control set revision=next_revision where singleton; end if;
  return jsonb_build_object('updated',changed);
end;
$$;

create or replace function public.bibi_clear(p_token text,p_actor text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare rev bigint;
begin
  perform public.bibi_authorize(p_token);
  if length(p_actor) not between 1 and 200 then raise exception 'Invalid visitor'; end if;
  perform 1 from public.bibi_control where singleton for update;
  delete from public.bibi_reviews where key_hash is not null;
  delete from public.bibi_uploads where id is not null;
  update public.bibi_control set revision=revision+1,history_revision=history_revision+1,generation=generation+1,review_count=0
    where singleton returning revision into rev;
  return jsonb_build_object('revision',rev);
end;
$$;

revoke all on function public.bibi_changes(text,bigint,bigint,bigint,text,bigint,bigint,integer) from public,anon,authenticated;
grant execute on function public.bibi_changes(text,bigint,bigint,bigint,text,bigint,bigint,integer) to anon,authenticated,service_role;

commit;
