-- Family membership is metadata. The original per-review group IDs remain available for exact drilldown.
begin;
create table bibi_kw.aliases (
  side text not null, source_id text not null, display_id text not null, label text not null,
  primary key(side,source_id)
);
insert into bibi_kw.aliases(side,source_id,display_id,label) values
  ('p','term-37ccd7d822c8','term-37ccd7d822c8','할인·세일'),
  ('p','term-73f9d1d67199','term-37ccd7d822c8','할인·세일'),
  ('p','term-2fbccbed35f7','term-2fbccbed35f7','안주·술안주'),
  ('p','term-c94a98f8ed0b','term-2fbccbed35f7','안주·술안주');
create view bibi_kw.display_members as
  select g.num as source_num,coalesce(c.num,g.num) as num,
    case when c.num is not null then a.label else g.label end as label
  from bibi_kw.groups g left join bibi_kw.aliases a on (a.side,a.source_id)=(g.side,g.id)
    left join bibi_kw.groups c on (c.side,c.id)=(a.side,a.display_id);
create view bibi_kw.display_groups as
  select c.num,c.side,c.id,m.label,array_agg(g.num order by g.num) members,
    string_agg('(?:'||g.pattern||')','|' order by g.num) pattern
  from bibi_kw.display_members m join bibi_kw.groups g on g.num=m.source_num
    join bibi_kw.groups c on c.num=m.num group by c.num,c.side,c.id,m.label;
create table bibi_kw.family_monthly (
  month date not null,pid text not null,num smallint not null,n integer not null,
  primary key(month,pid,num)
);
create function bibi_kw.build_family_counts() returns void language plpgsql set search_path='' as $$
begin
  delete from bibi_kw.family_monthly;
  insert into bibi_kw.family_monthly
    select date_trunc('month',h.day)::date,h.pid,g.num,count(*)::integer
      from bibi_kw.display_groups g join bibi_kw.history h on cardinality(h.tags)>0 and h.tags && g.members
      where cardinality(g.members)>1 group by 1,2,3;
end;
$$;
create function bibi_kw.families_on_publish() returns trigger language plpgsql security definer set search_path='' as $$
begin perform bibi_kw.build_family_counts(); return new; end;
$$;
create trigger bibi_keyword_families_ready after update of ready on bibi_kw.release for each row
  when(new.ready and not old.ready) execute function bibi_kw.families_on_publish();
do $$ begin if exists(select from bibi_kw.release where ready) then perform bibi_kw.build_family_counts(); end if; end $$;

create or replace function bibi_kw.totals(lo date,hi date,category_filter text,product_filter text,source_filter text)
returns table(num smallint,n bigint) language sql stable set search_path='' as $$
  with display as materialized (select * from bibi_kw.display_groups),
  historical as (
    select m.month,m.pid,m.num,m.n from bibi_kw.monthly m join display d on d.num=m.num and cardinality(d.members)=1
    union all select month,pid,num,n from bibi_kw.family_monthly
  ), counts as (
    select m.num k,sum(m.n)::bigint c from historical m join bibi_kw.catalogue p using(pid)
      where source_filter='all' and m.month>=lo and m.month<hi and (category_filter is null or p.category=category_filter)
      and (product_filter is null or p.pid=product_filter) group by m.num
    union all
    select map.num,count(distinct u.rid) from bibi_kw.upload_scope(lo,hi,category_filter,product_filter,source_filter) u
      cross join lateral unnest(u.tags) t join bibi_kw.display_members map on map.source_num=t group by map.num
  ) select k,sum(c)::bigint from counts group by k;
$$;

create or replace function bibi_kw.snapshot(p_token text,p_from text,p_to text,p_source text,p_revision text)
returns text language plpgsql stable set search_path='' as $$
declare snapshot text;
begin
  perform public.bibi_authorize(p_token);
  if p_from is null or p_to is null or p_from !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$' or
     p_to !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$' or p_from>p_to or
     p_source is null or p_source not in ('all','upload') then raise exception 'Invalid scope' using errcode='22023'; end if;
  select r.digest||':'||b.generation||':'||b.revision||':family1' into snapshot from bibi_kw.release r
    cross join public.bibi_control b where r.ready and b.singleton;
  if snapshot is null then raise exception 'Keyword index not ready' using errcode='PT503'; end if;
  if p_revision is not null and snapshot<>p_revision then raise exception 'Review index changed' using errcode='40001'; end if;
  return snapshot;
end;
$$;

create or replace function public.bibi_keyword_rank(p_token text,p_from text,p_to text,p_category text,p_product text,p_source text,p_revision text)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare result jsonb; snapshot text;
begin
  snapshot:=bibi_kw.snapshot(p_token,p_from,p_to,p_source,p_revision);
  select jsonb_build_object('revision',snapshot,
    'p',coalesce(jsonb_agg(item order by n desc,id) filter(where side='p'),'[]'::jsonb),
    'n',coalesce(jsonb_agg(item order by n desc,id) filter(where side='n'),'[]'::jsonb)) into result
    from (select g.side,g.id,t.n,jsonb_build_object('id',g.id,'label',g.label,'reviews',t.n) item
      from bibi_kw.totals((p_from||'-01')::date,((p_to||'-01')::date+interval '1 month')::date,p_category,p_product,p_source) t
      join bibi_kw.display_groups g using(num)) ranks;
  return result;
end;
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
    (select u.rid,u.pid,u.name,u.day,u.rating,bibi_kw.body(r.data) from bibi_kw.upload_scope(lo,hi,p_category,p_product,p_source) u
      join public.bibi_reviews r on r.key_hash=u.key_hash where u.tags && selected.members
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

revoke all on bibi_kw.aliases,bibi_kw.display_members,bibi_kw.display_groups,bibi_kw.family_monthly from public,anon,authenticated,service_role;
revoke all on function bibi_kw.build_family_counts(),bibi_kw.families_on_publish() from public,anon,authenticated,service_role;
commit;
