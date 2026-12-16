-- Keep reads bounded by the months and scope selected in the browser.
begin;
lock table bibi_kw.uploads in share row exclusive mode;
create table bibi_kw.canonical_upload (
  rid text primary key,key_hash text not null,pid text not null,day date not null,rating smallint not null,
  name text not null,category text not null,tags smallint[] not null,display_tags smallint[] not null,extra boolean not null
);
create index canonical_recent_idx on bibi_kw.canonical_upload(day desc,rid desc) where cardinality(tags)>0;
create index canonical_member_idx on bibi_kw.canonical_upload using gin(tags) where cardinality(tags)>0;
create table bibi_kw.rank_monthly (
  pid text not null,category text not null,month date not null,num smallint not null,
  historical integer not null default 0,uploaded integer not null default 0,extra integer not null default 0,
  primary key(pid,category,month,num)
);

create function bibi_kw.display_map() returns smallint[] language sql stable set search_path='' as $$
  select array(select m.num from generate_series(1,(select max(num) from bibi_kw.groups)) i
    left join bibi_kw.display_members m on m.source_num=i order by i);
$$;
-- An empty product key selects all products; an empty category key selects all categories.
-- Counts for both source modes use the same canonical uploaded review.
create function bibi_kw.adjust_upload_counts() returns trigger language plpgsql security definer set search_path='' as $$
declare sign integer:=case when tg_op='DELETE' then -1 else 1 end;
begin
  with docs as (select date_trunc('month',u.day)::date mo,u.pid,u.category,t.num,u.extra from changed_uploads u
    cross join lateral unnest(u.display_tags) t(num))
  insert into bibi_kw.rank_monthly as dest(pid,category,month,num,uploaded,extra)
    select coalesce(pid,''),coalesce(category,''),mo,num,sign*count(*)::integer,sign*(count(*) filter(where extra))::integer
    from docs group by grouping sets((mo,num,pid,category),(mo,num,category),(mo,num))
    order by 1,2,3,4 on conflict(pid,category,month,num) do update
      set uploaded=dest.uploaded+excluded.uploaded,extra=dest.extra+excluded.extra;
  return null;
end;
$$;
create trigger bibi_keyword_upload_counts_added after insert on bibi_kw.canonical_upload referencing new table as changed_uploads
  for each statement execute function bibi_kw.adjust_upload_counts();
create trigger bibi_keyword_upload_counts_removed after delete on bibi_kw.canonical_upload referencing old table as changed_uploads
  for each statement execute function bibi_kw.adjust_upload_counts();

create function bibi_kw.rebuild_rank_counts() returns void language plpgsql set search_path='' as $$
declare mapping smallint[]:=bibi_kw.display_map();
begin
  truncate bibi_kw.canonical_upload,bibi_kw.rank_monthly;
  with members as materialized (select num from bibi_kw.display_groups where cardinality(members)=1),
  base as (select m.month,m.pid,m.num,m.n from bibi_kw.monthly m join members using(num)
    union all select month,pid,num,n from bibi_kw.family_monthly),
  docs as (select b.month,b.pid,p.category,b.num,b.n from base b join bibi_kw.catalogue p on p.pid=b.pid)
  insert into bibi_kw.rank_monthly(pid,category,month,num,historical)
    select coalesce(pid,''),coalesce(category,''),month,num,sum(n)::integer from docs
      group by grouping sets((month,num,pid,category),(month,num,category),(month,num));
  insert into bibi_kw.canonical_upload(rid,key_hash,pid,day,rating,name,category,tags,display_tags,extra)
    select u.rid,u.key_hash,u.pid,u.day,u.rating,u.name,u.category,u.tags,
      array(select distinct mapping[tag] from unnest(u.tags) tag order by 1),
      not exists(select from bibi_kw.history h where h.rid=u.rid)
    from (select distinct on (rid) * from bibi_kw.uploads order by rid,key_hash) u;
end;
$$;
create function bibi_kw.sync_canonical(ids text[]) returns void language plpgsql set search_path='' as $$
declare mapping smallint[]; published boolean;
begin
  if coalesce(cardinality(ids),0)=0 then return; end if;
  select ready into published from bibi_kw.release where singleton for no key update;
  if not coalesce(published,false) then return; end if;
  mapping:=bibi_kw.display_map();
  delete from bibi_kw.canonical_upload where rid=any(ids);
  insert into bibi_kw.canonical_upload(rid,key_hash,pid,day,rating,name,category,tags,display_tags,extra)
    select u.rid,u.key_hash,u.pid,u.day,u.rating,u.name,u.category,u.tags,
      array(select distinct mapping[tag] from unnest(u.tags) tag order by 1),
      not exists(select from bibi_kw.history h where h.rid=u.rid)
    from (select distinct on (rid) * from bibi_kw.uploads where rid=any(ids) order by rid,key_hash) u;
end;
$$;
create function bibi_kw.canonical_change() returns trigger language plpgsql security definer set search_path='' as $$
begin
  if tg_op='UPDATE' then
    perform bibi_kw.sync_canonical(array(select rid from changed_upload_ids union select rid from previous_upload_ids));
  else
    perform bibi_kw.sync_canonical(array(select distinct rid from changed_upload_ids));
  end if;
  return null;
end;
$$;
create trigger bibi_keyword_canonical_insert after insert on bibi_kw.uploads referencing new table as changed_upload_ids
  for each statement execute function bibi_kw.canonical_change();
create trigger bibi_keyword_canonical_delete after delete on bibi_kw.uploads referencing old table as changed_upload_ids
  for each statement execute function bibi_kw.canonical_change();
create trigger bibi_keyword_canonical_update after update on bibi_kw.uploads
  referencing new table as changed_upload_ids old table as previous_upload_ids for each statement execute function bibi_kw.canonical_change();

-- The earlier family trigger populates the unique historical family counts first (Postgres fires by name).
create function bibi_kw.rank_on_publish() returns trigger language plpgsql security definer set search_path='' as $$
begin perform bibi_kw.rebuild_rank_counts(); return new; end;
$$;
create trigger bibi_keyword_rank_ready after update of ready on bibi_kw.release for each row
  when(new.ready and not old.ready) execute function bibi_kw.rank_on_publish();
do $$ begin if exists(select from bibi_kw.release where ready) then perform bibi_kw.rebuild_rank_counts(); end if; end $$;
analyze bibi_kw.canonical_upload;
analyze bibi_kw.rank_monthly;

create or replace function bibi_kw.totals(lo date,hi date,category_filter text,product_filter text,source_filter text)
returns table(num smallint,n bigint) language sql stable set search_path='' as $$
  select m.num,sum(case source_filter when 'upload' then m.uploaded else m.historical+m.extra end)::bigint n
  from bibi_kw.rank_monthly m where m.pid=coalesce(product_filter,'') and m.month>=lo and m.month<hi and
    (m.category=coalesce(category_filter,'') or (product_filter is not null and category_filter is null))
  group by m.num having sum(case source_filter when 'upload' then m.uploaded else m.historical+m.extra end)>0;
$$;

create or replace function public.bibi_keyword_reviews(p_token text,p_from text,p_to text,p_category text,p_product text,
  p_source text,p_revision text,p_side text,p_group text,p_cursor text,p_limit integer)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare snapshot text; selected bibi_kw.display_groups; lo date; hi date; last_day date; last_id text;
  items jsonb; next_key text; total bigint;
begin
  snapshot:=bibi_kw.snapshot(p_token,p_from,p_to,p_source,p_revision);
  if p_limit is null or p_limit not between 1 and 50 or (p_cursor is not null and
     (length(p_cursor) not between 12 and 512 or substr(p_cursor,11,1)<>'|' or p_revision is null)) then
     raise exception 'Invalid keyword review page' using errcode='22023'; end if;
  select d.* into selected from bibi_kw.groups g join bibi_kw.display_members m on m.source_num=g.num
    join bibi_kw.display_groups d on d.num=m.num where g.side=p_side and g.id=p_group;
  if not found then raise exception 'Unknown keyword' using errcode='22023'; end if;
  if p_cursor is not null then
    begin last_day:=left(p_cursor,10)::date; exception when invalid_datetime_format or datetime_field_overflow then
      raise exception 'Invalid keyword cursor' using errcode='22023'; end;
    last_id:=substr(p_cursor,12);
  end if;
  lo:=(p_from||'-01')::date; hi:=((p_to||'-01')::date+interval '1 month')::date;
  select coalesce(sum(t.n),0) into total from bibi_kw.totals(lo,hi,p_category,p_product,p_source) t where t.num=selected.num;
  with candidates as (
    (select h.rid,h.pid,p.name,h.day,h.rating,h.body from bibi_kw.history h join bibi_kw.catalogue p using(pid)
      where p_source='all' and cardinality(h.tags)>0 and h.tags && selected.members and h.day>=lo and h.day<hi
      and (p_category is null or p.category=p_category) and (p_product is null or h.pid=p_product)
      and (last_day is null or (h.day,h.rid)<(last_day,last_id))
      order by h.day desc,h.rid desc limit p_limit+1)
    union all
    (select u.rid,u.pid,u.name,u.day,u.rating,bibi_kw.body(r.data) from bibi_kw.canonical_upload u join public.bibi_reviews r on r.key_hash=u.key_hash
      where cardinality(u.tags)>0 and u.tags && selected.members and u.day>=lo and u.day<hi
      and (p_source='upload' or u.extra) and (p_category is null or u.category=p_category)
      and (p_product is null or u.pid=p_product)
      and (last_day is null or (u.day,u.rid)<(last_day,last_id))
      order by u.day desc,u.rid desc limit p_limit+1)
  ), limited as (select * from candidates order by day desc,rid desc limit p_limit+1),
  page as (select *,row_number() over(order by day desc,rid desc) pos from limited)
  select coalesce(jsonb_agg(jsonb_build_object('id',rid,'product_id',pid,'product_name',name,'date',day,
      'rating',rating,'text',body,'matches',bibi_kw.highlight(body,selected.pattern)) order by pos)
      filter(where pos<=p_limit),'[]'::jsonb),
    case when count(*)>p_limit then max(day::text||'|'||rid) filter(where pos=p_limit) end
    into items,next_key from page;
  return jsonb_build_object('revision',snapshot,'rows',items,'total',total,'next_cursor',next_key);
end;
$$;
revoke all on bibi_kw.canonical_upload,bibi_kw.rank_monthly from public,anon,authenticated,service_role;
revoke all on function bibi_kw.display_map(),bibi_kw.rebuild_rank_counts(),bibi_kw.sync_canonical(text[]),
  bibi_kw.adjust_upload_counts(),bibi_kw.canonical_change(),bibi_kw.rank_on_publish()
  from public,anon,authenticated,service_role;
commit;
