-- Rating-independent review-level tags. Legacy score panels remain available during rollout.
begin;
create schema bibi_star;
revoke all on schema bibi_star from public,anon,authenticated,service_role;
create table bibi_star.release (
  singleton boolean primary key check(singleton),digest text not null,expected integer not null,ready boolean not null default false
);
create table bibi_star.groups (
  num smallint primary key check(num>0),id text not null unique,label text not null,pattern text not null,hints text[] not null
);
create table bibi_star.chunks (
  ordinal integer primary key,n integer not null check(n between 1 and 3000),
  digest text not null check(digest ~ '^[0-9a-f]{64}$'),done boolean not null default false
);
-- Only store a historical body here when the original keyword index did not retain it.
create table bibi_star.docs (
  uploaded boolean not null,rid text not null,pid text not null,category text not null,day date not null,
  rating smallint not null check(rating between 1 and 5),tags smallint[] not null,
  supplement text,key_hash text,extra boolean not null,
  primary key(uploaded,rid),check(uploaded=(key_hash is not null)),
  check(supplement is null or (not uploaded and cardinality(tags)>0))
);
create index star_tags_idx on bibi_star.docs using gin(tags) where cardinality(tags)>0;
create index star_recent_idx on bibi_star.docs(day desc,rid desc) where cardinality(tags)>0;
create index star_score_recent_idx on bibi_star.docs(rating,day desc,rid desc) where cardinality(tags)>0;
create table bibi_star.monthly (
  pid text not null,category text not null,month date not null,rating smallint not null,num smallint not null,
  combined integer not null,uploaded integer not null,primary key(pid,category,month,rating,num)
);
create table bibi_star.staged (
  upload_id uuid not null references public.bibi_uploads(id) on delete cascade,
  key_hash text not null,source_hash text not null,tags smallint[] not null,primary key(upload_id,key_hash)
);

-- Sentinel zero counts every review in scope, including reviews which have no recognized keyword.
create function bibi_star.adjust_monthly() returns trigger language plpgsql security definer set search_path='' as $$
declare direction integer:=case tg_op when 'DELETE' then -1 else 1 end;
begin
  with mentions as (
    select date_trunc('month',d.day)::date mo,d.pid,d.category,d.rating,d.uploaded,d.extra,g.num
    from changed_docs d cross join lateral unnest(array_prepend(0::smallint,d.tags)) g(num)
  )
  insert into bibi_star.monthly as dest(pid,category,month,rating,num,combined,uploaded)
    select coalesce(pid,''),coalesce(category,''),mo,rating,num,
      direction*(count(*) filter(where not uploaded or extra))::integer,direction*(count(*) filter(where uploaded))::integer
    from mentions group by grouping sets((mo,rating,num,pid,category),(mo,rating,num,category),(mo,rating,num))
    order by 1,2,3,4,5 on conflict(pid,category,month,rating,num) do update
      set combined=dest.combined+excluded.combined,uploaded=dest.uploaded+excluded.uploaded;
  return null;
end;
$$;
create trigger star_monthly_added after insert on bibi_star.docs referencing new table as changed_docs
  for each statement execute function bibi_star.adjust_monthly();
create trigger star_monthly_removed after delete on bibi_star.docs referencing old table as changed_docs
  for each statement execute function bibi_star.adjust_monthly();

create function public.bibi_star_keyword_begin_import(p_token text,p_release text,p_base text,p_count integer,
  p_groups jsonb,p_chunks jsonb) returns boolean language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  perform 1 from bibi_kw.release where ready and digest=p_base and expected=p_count for no key update;
  if not found or p_release is null or p_release !~ '^[0-9a-f]{64}$'
    or jsonb_typeof(p_groups) is distinct from 'array' or jsonb_typeof(p_chunks) is distinct from 'array'
    or jsonb_array_length(p_groups) not between 1 and 2048 or jsonb_array_length(p_chunks) not between 1 and 10000
    then raise exception 'Invalid or unrelated review index' using errcode='22023'; end if;
  insert into bibi_star.release(singleton,digest,expected) values(true,p_release,p_count) on conflict do nothing;
  if not found then
    if not exists(select from bibi_star.release where digest=p_release) then
      raise exception 'A different index was registered' using errcode='22023'; end if;
    return true;
  end if;
  insert into bibi_star.groups select (g->>'number')::smallint,g->>'id',g->>'label',g->>'pattern',
    array(select '%'||replace(replace(replace(h,chr(92),chr(92)||chr(92)),'%',chr(92)||'%'),'_',chr(92)||'_')||'%'
      from jsonb_array_elements_text(g->'hints') h) from jsonb_array_elements(p_groups) g;
  insert into bibi_star.chunks(ordinal,n,digest) select (c->>0)::integer,(c->>1)::integer,c->>2 from jsonb_array_elements(p_chunks) c;
  if (select sum(n) from bibi_star.chunks)<>p_count
    or exists(select from bibi_star.groups where length(pattern) not between 1 and 32000 or length(id) not between 1 and 100
      or length(label) not between 1 and 200 or cardinality(hints) not between 1 and 512)
    then raise exception 'Invalid keyword manifest' using errcode='22023'; end if;
  perform regexp_like('' collate "C",pattern,'in') from bibi_star.groups;
  return true;
end;
$$;

create function public.bibi_star_keyword_put_import(p_token text,p_release text,p_chunk integer,p_rows text)
returns boolean language plpgsql security definer set search_path='' as $$
declare batch bibi_star.chunks; inserted integer; rows_json jsonb; valid_tags smallint[];
begin
  perform public.bibi_authorize(p_token);
  if p_rows is null or octet_length(p_rows)>2000000 or not exists(select from bibi_star.release where digest=p_release)
    then raise exception 'Invalid keyword batch' using errcode='22023'; end if;
  select * into batch from bibi_star.chunks where ordinal=p_chunk for update;
  if not found or batch.digest<>encode(sha256(convert_to(p_rows,'UTF8')),'hex')
    then raise exception 'Invalid batch checksum' using errcode='22023'; end if;
  if batch.done then return true; end if;
  rows_json:=p_rows::jsonb;
  if jsonb_typeof(rows_json) is distinct from 'array' or jsonb_array_length(rows_json)<>batch.n
    then raise exception 'Invalid batch length' using errcode='22023'; end if;
  select array_agg(num) into valid_tags from bibi_star.groups;
  with incoming as (
    select e->>0 rid,array(select distinct n::smallint from jsonb_array_elements_text(e->1) n order by 1) tags,
      e->>2 supplement from jsonb_array_elements(rows_json) e where jsonb_typeof(e->1)='array'
  )
  insert into bibi_star.docs(uploaded,rid,pid,category,day,rating,tags,supplement,extra)
    select false,h.rid,h.pid,c.category,h.day,h.rating,i.tags,i.supplement,false from incoming i
    join bibi_kw.history h using(rid) join bibi_kw.catalogue c using(pid)
    where valid_tags @> i.tags and (cardinality(i.tags)=0 or coalesce(h.body,i.supplement) is not null)
      and (i.supplement is null or h.body is null);
  get diagnostics inserted=row_count;
  if inserted<>batch.n then raise exception 'Incomplete historical batch' using errcode='22023'; end if;
  update bibi_star.chunks set done=true where ordinal=p_chunk;
  return true;
end;
$$;

create function bibi_star.tags(v jsonb) returns smallint[] language sql stable set search_path='' as $$
  select array(select num from bibi_star.groups
    where case when body like any(hints) then regexp_like(body collate "C",pattern,'in') else false end order by num)
    from (select normalize(bibi_kw.body(v)) body) input;
$$;
-- Index incoming chunks in bounded batches so committing a large Excel file reuses the work.
create function bibi_star.stage_chunk() returns trigger language plpgsql security definer set search_path='' as $$
begin
  if not exists(select from bibi_star.release) then return new; end if;
  with inputs as (select encode(sha256(convert_to(e->>0,'UTF8')),'hex') k,e->1 v from jsonb_array_elements(new.rows) e),
  pending as (select distinct on (k) k,v from inputs where not exists(select from public.bibi_reviews r where r.key_hash=k) order by k)
  insert into bibi_star.staged select new.upload_id,k,md5(v::text),bibi_star.tags(v) from pending on conflict do nothing;
  return new;
end;
$$;
create trigger star_keyword_stage after insert on public.bibi_chunks for each row execute function bibi_star.stage_chunk();
create function bibi_star.clear_stage() returns trigger language plpgsql security definer set search_path='' as $$
begin delete from bibi_star.staged where upload_id=new.id; return new; end;
$$;
create trigger star_keyword_stage_cleanup after update of completed on public.bibi_uploads
  for each row when(new.completed and not old.completed) execute function bibi_star.clear_stage();

create function bibi_star.add_uploads(ids text[]) returns void language sql set search_path='' as $$
  insert into bibi_star.docs(uploaded,rid,pid,category,day,rating,tags,key_hash,extra)
  select true,u.rid,u.pid,u.category,u.day,u.rating,coalesce(s.tags,bibi_star.tags(r.data)),u.key_hash,u.extra
    from bibi_kw.canonical_upload u join public.bibi_reviews r on r.key_hash=u.key_hash
    left join bibi_star.staged s on s.upload_id=r.upload_id and s.key_hash=r.key_hash and s.source_hash=md5((r.data-'baseline_member')::text)
    where u.rid=any(ids) and not exists(select from bibi_star.docs d where d.uploaded and d.rid=u.rid)
    on conflict(uploaded,rid) do nothing;
$$;
create function bibi_star.upload_change() returns trigger language plpgsql security definer set search_path='' as $$
begin
  if not exists(select from bibi_star.release) then return null; end if;
  if tg_op='INSERT' then
    perform bibi_star.add_uploads(array(select rid from changed_canonical));
  else
    delete from bibi_star.docs d using changed_canonical c where d.uploaded and d.rid=c.rid;
  end if;
  return null;
end;
$$;
create trigger star_canonical_add after insert on bibi_kw.canonical_upload referencing new table as changed_canonical
  for each statement execute function bibi_star.upload_change();
create trigger star_canonical_remove after delete on bibi_kw.canonical_upload referencing old table as changed_canonical
  for each statement execute function bibi_star.upload_change();

create function public.bibi_star_keyword_backfill(p_token text,p_release text,p_after text,p_limit integer)
returns jsonb language plpgsql security definer set search_path='' as $$
declare ids text[]; n integer;
begin
  perform public.bibi_authorize(p_token);
  if p_limit is null or p_limit not between 1 and 500 or p_after is null or length(p_after)>512
    or not exists(select from bibi_star.release where digest=p_release) then raise exception 'Invalid backfill' using errcode='22023'; end if;
  perform 1 from bibi_kw.release where singleton for no key update;
  ids:=array(select rid from bibi_kw.canonical_upload where rid>p_after order by rid limit p_limit);
  perform bibi_star.add_uploads(ids);
  n:=cardinality(ids);
  return jsonb_build_object('processed',n,'next_cursor',case when n=p_limit then ids[n] end);
end;
$$;
create function public.bibi_star_keyword_publish_import(p_token text,p_release text)
returns boolean language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  perform 1 from bibi_kw.release where singleton for no key update;
  if not exists(select from bibi_star.release where digest=p_release) or exists(select from bibi_star.chunks where not done)
    or exists(select from bibi_kw.canonical_upload u where not exists(select from bibi_star.docs d where d.uploaded and d.rid=u.rid))
    then raise exception 'Incomplete keyword index' using errcode='22023'; end if;
  update bibi_star.release set ready=true where digest=p_release and not ready;
  return true;
end;
$$;

create function bibi_star.snapshot(p_token text,p_from text,p_to text,p_source text,p_rating integer,p_revision text)
returns text language plpgsql stable set search_path='' as $$
declare stamp text;
begin
  perform public.bibi_authorize(p_token);
  if p_from is null or p_from !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$'
    or p_to is null or p_to !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$' or p_from>p_to
    or p_rating not between 1 and 5 or p_source is null or p_source not in ('all','upload')
    then raise exception 'Invalid keyword scope' using errcode='22023'; end if;
  select s.digest||':'||c.generation||':'||c.revision into stamp from bibi_star.release s cross join public.bibi_control c
    where s.ready and c.singleton;
  if stamp is null then raise exception 'Keyword index not ready' using errcode='PT503'; end if;
  if p_revision is not null and p_revision<>stamp then raise exception 'Review index changed' using errcode='40001'; end if;
  return stamp;
end;
$$;
create function bibi_star.totals(lo date,hi date,category_filter text,product_filter text,source_filter text,score integer)
returns table(num smallint,n bigint) language sql stable set search_path='' as $$
  select m.num,sum(case source_filter when 'upload' then m.uploaded else m.combined end)::bigint
  from bibi_star.monthly m where m.pid=coalesce(product_filter,'') and m.month>=lo and m.month<hi
    and (score is null or m.rating=score) and (m.category=coalesce(category_filter,'') or (product_filter is not null and category_filter is null))
  group by m.num having sum(case source_filter when 'upload' then m.uploaded else m.combined end)>0;
$$;
create function public.bibi_star_keyword_rank(p_token text,p_from text,p_to text,p_category text,p_product text,p_source text,p_revision text,p_rating integer)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare revision text; result jsonb;
begin
  revision:=bibi_star.snapshot(p_token,p_from,p_to,p_source,p_rating,p_revision);
  select jsonb_build_object('revision',revision,'review_count',coalesce(max(t.n) filter(where t.num=0),0),
    'rows',coalesce(jsonb_agg(jsonb_build_object('id',g.id,'label',g.label,'reviews',t.n) order by t.n desc,g.id)
      filter(where g.num is not null),'[]'::jsonb)) into result
    from bibi_star.totals((p_from||'-01')::date,((p_to||'-01')::date+interval '1 month')::date,p_category,p_product,p_source,p_rating) t
      left join bibi_star.groups g using(num);
  return result;
end;
$$;
create function public.bibi_star_keyword_reviews(p_token text,p_from text,p_to text,p_category text,p_product text,
  p_source text,p_revision text,p_rating integer,p_group text,p_cursor text,p_limit integer)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare revision text; selected bibi_star.groups; lo date; hi date; last_day date; last_rid text; result jsonb; following text; total bigint;
begin
  revision:=bibi_star.snapshot(p_token,p_from,p_to,p_source,p_rating,p_revision);
  select * into selected from bibi_star.groups where id=p_group;
  if not found or p_limit is null or p_limit not between 1 and 50 then raise exception 'Invalid keyword page' using errcode='22023'; end if;
  if p_cursor is not null then
    if p_revision is null or length(p_cursor) not between 12 and 512 or substr(p_cursor,11,1)<>'|' then
      raise exception 'Invalid keyword cursor' using errcode='22023'; end if;
    begin last_day:=left(p_cursor,10)::date; exception when invalid_datetime_format or datetime_field_overflow then
      raise exception 'Invalid keyword cursor' using errcode='22023'; end;
    last_rid:=substr(p_cursor,12);
  end if;
  lo:=(p_from||'-01')::date; hi:=((p_to||'-01')::date+interval '1 month')::date;
  select coalesce(sum(t.n),0) into total from bibi_star.totals(lo,hi,p_category,p_product,p_source,p_rating) t where t.num=selected.num;
  -- Limit and sort on the small indexed rows before accessing original review text.
  with candidates as materialized (
    select d.* from bibi_star.docs d where cardinality(d.tags)>0 and d.tags @> array[selected.num]
      and ((p_source='upload' and d.uploaded) or (p_source='all' and (not d.uploaded or d.extra)))
      and d.day>=lo and d.day<hi and (p_rating is null or d.rating=p_rating)
      and (p_category is null or d.category=p_category) and (p_product is null or d.pid=p_product)
      and (last_day is null or (d.day,d.rid)<(last_day,last_rid))
    order by d.day desc,d.rid desc limit p_limit+1
  ), page as (
    select c.*,row_number() over(order by c.day desc,c.rid desc) pos from candidates c
  ), bodies as (
    select p.*,coalesce(k.name,r.data->>'name','') product_name,
      case when p.uploaded then bibi_kw.body(r.data) else coalesce(p.supplement,h.body) end body
    from page p left join bibi_kw.catalogue k on k.pid=p.pid
      left join bibi_kw.history h on not p.uploaded and p.supplement is null and h.rid=p.rid
      left join public.bibi_reviews r on p.uploaded and r.key_hash=p.key_hash
  )
  select coalesce(jsonb_agg(jsonb_build_object('id',rid,'product_id',pid,'product_name',product_name,
      'date',day,'rating',rating,'text',body,'matches',bibi_kw.highlight(body,selected.pattern)) order by pos)
      filter(where pos<=p_limit),'[]'::jsonb),
    case when count(*)>p_limit then max(day::text||'|'||rid) filter(where pos=p_limit) end
    into result,following from bodies;
  return jsonb_build_object('revision',revision,'total',total,'rows',result,'next_cursor',following);
end;
$$;

revoke all on all tables in schema bibi_star from public,anon,authenticated,service_role;
revoke all on all functions in schema bibi_star from public,anon,authenticated,service_role;
revoke all on function public.bibi_star_keyword_begin_import(text,text,text,integer,jsonb,jsonb),
  public.bibi_star_keyword_put_import(text,text,integer,text),public.bibi_star_keyword_backfill(text,text,text,integer),
  public.bibi_star_keyword_publish_import(text,text),public.bibi_star_keyword_rank(text,text,text,text,text,text,text,integer),
  public.bibi_star_keyword_reviews(text,text,text,text,text,text,text,integer,text,text,integer) from public,anon,authenticated,service_role;
grant execute on function public.bibi_star_keyword_begin_import(text,text,text,integer,jsonb,jsonb),
  public.bibi_star_keyword_put_import(text,text,integer,text),public.bibi_star_keyword_backfill(text,text,text,integer),
  public.bibi_star_keyword_publish_import(text,text),public.bibi_star_keyword_rank(text,text,text,text,text,text,text,integer),
  public.bibi_star_keyword_reviews(text,text,text,text,text,text,text,integer,text,text,integer) to anon;
commit;
