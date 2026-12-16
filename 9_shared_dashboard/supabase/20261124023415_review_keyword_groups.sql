-- Original review text, manifest rules and membership are behind the existing dashboard session.
begin;
create schema bibi_kw;
revoke all on schema bibi_kw from public,anon,authenticated,service_role;
create table bibi_kw.release (
  singleton boolean primary key check(singleton),
  digest text not null check(digest ~ '^[0-9a-f]{64}$'),
  expected integer not null check(expected > 0),
  ready boolean not null default false
);
create table bibi_kw.catalogue (pid text primary key, name text not null, category text not null);
create table bibi_kw.groups (
  num smallint primary key check(num>0), side text not null check(side in ('p','n')), id text not null,
  label text not null, pattern text not null, hints text[] not null, unique(side,id)
);
create table bibi_kw.chunks (
  ordinal integer primary key, n integer not null check(n between 1 and 3000),
  digest text not null check(digest ~ '^[0-9a-f]{64}$'), done boolean not null default false
);
create table bibi_kw.history (
  rid text primary key, pid text not null references bibi_kw.catalogue, day date not null,
  rating smallint not null check(rating between 1 and 5), body text, tags smallint[] not null,
  check ((body is null)=(cardinality(tags)=0))
);
create index history_group_idx on bibi_kw.history using gin(tags) where cardinality(tags)>0;
create index history_recent_idx on bibi_kw.history(day desc,rid desc) where cardinality(tags)>0;
create table bibi_kw.monthly (
  month date not null, pid text not null, num smallint not null references bibi_kw.groups, n integer not null,
  primary key (month,pid,num)
);
create table bibi_kw.uploads (
  key_hash text primary key references public.bibi_reviews(key_hash) on delete cascade,
  rid text not null, pid text not null, day date not null, rating smallint not null,
  name text not null, category text not null, tags smallint[] not null
);
create index upload_identity_idx on bibi_kw.uploads(rid,key_hash);
create table bibi_kw.staged (
  upload_id uuid not null references public.bibi_uploads(id) on delete cascade,
  key_hash text not null, source_hash text not null, tags smallint[] not null,
  primary key(upload_id,key_hash)
);

create function public.bibi_keyword_begin_import(p_token text,p_release text,p_count integer,
  p_groups jsonb,p_products jsonb,p_chunks jsonb) returns boolean
language plpgsql security definer set search_path='' as $$
declare prior text;
begin
  perform public.bibi_authorize(p_token);
  if p_release !~ '^[0-9a-f]{64}$' or p_count not between 1 and 1000000
    or jsonb_typeof(p_groups) is distinct from 'array' or jsonb_typeof(p_products) is distinct from 'array'
    or jsonb_typeof(p_chunks) is distinct from 'array' or jsonb_array_length(p_groups) not between 1 and 2048
    or jsonb_array_length(p_products) not between 1 and 10000 or jsonb_array_length(p_chunks) not between 1 and 10000
    then raise exception 'Invalid manifest' using errcode='22023'; end if;
  insert into bibi_kw.release(singleton,digest,expected) values(true,p_release,p_count) on conflict do nothing;
  if not found then
    select digest into prior from bibi_kw.release where singleton;
    if prior<>p_release then raise exception 'Different keyword index registered' using errcode='22023'; end if;
    return true;
  end if;
  insert into bibi_kw.catalogue select v->>0,v->>1,v->>2 from jsonb_array_elements(p_products) v;
  insert into bibi_kw.chunks(ordinal,n,digest) select (v->>0)::int,(v->>1)::int,v->>2 from jsonb_array_elements(p_chunks) v;
  insert into bibi_kw.groups
    select (v->>'number')::smallint,v->>'side',v->>'id',v->>'label',v->>'pattern',
      array(select '%'||replace(replace(replace(h,chr(92),chr(92)||chr(92)),'%',chr(92)||'%'),'_',chr(92)||'_')||'%'
            from jsonb_array_elements_text(v->'hints') h)
    from jsonb_array_elements(p_groups) v;
  if (select sum(n) from bibi_kw.chunks)<>p_count or
    exists(select from bibi_kw.groups where length(pattern)>16000 or length(id)>100 or cardinality(hints)=0) then
    raise exception 'Invalid keyword index metadata' using errcode='22023';
  end if;
  -- Compile every expression under PostgreSQL before the first historical write.
  perform regexp_like('' collate "C",pattern,'in') from bibi_kw.groups;
  return true;
end;
$$;

create function public.bibi_keyword_put_import(p_token text,p_release text,p_chunk integer,p_rows text)
returns boolean language plpgsql security definer set search_path='' as $$
declare c bibi_kw.chunks; parsed jsonb; actual integer;
begin
  perform public.bibi_authorize(p_token);
  if p_rows is null or octet_length(p_rows)>2000000 or not exists(select from bibi_kw.release where digest=p_release) then
    raise exception 'Invalid keyword release' using errcode='22023'; end if;
  select * into c from bibi_kw.chunks where ordinal=p_chunk for update;
  if not found or c.digest<>encode(sha256(convert_to(p_rows,'UTF8')),'hex') then
    raise exception 'Invalid keyword batch checksum' using errcode='22023'; end if;
  if c.done then return true; end if;
  parsed:=p_rows::jsonb;
  if jsonb_typeof(parsed)<>'array' or jsonb_array_length(parsed)<>c.n then
    raise exception 'Invalid keyword batch length' using errcode='22023'; end if;
  with added as (
    insert into bibi_kw.history(rid,pid,day,rating,body,tags)
    select v->>0,v->>1,(v->>2)::date,(v->>3)::smallint,v->>4,
      array(select distinct value::smallint from jsonb_array_elements_text(v->5) order by 1)
      from jsonb_array_elements(parsed) v returning day,pid,tags
  ), counts as (
    select date_trunc('month',day)::date as m,pid,num,count(*)::int as n from added cross join unnest(tags) num
      group by 1,2,3
  )
  insert into bibi_kw.monthly as t select * from counts order by m,pid,num
    on conflict(month,pid,num) do update set n=t.n+excluded.n;
  update bibi_kw.chunks set done=true where ordinal=p_chunk;
  return true;
end;
$$;

create function bibi_kw.category(name text) returns text language sql immutable parallel safe set search_path='' as $$
  select case
    when name ~ '젓갈|새우젓|명란|창란|어란|낙지젓|오징어젓|조개젓|날치알' then '젓갈'
    when name ~ '불고기|대창|곱창|막창|삼겹|목살|한우|돼지|소고기|갈비|족발|편육|차돌|양지|우삼겹|오리' then '육류'
    when name ~ '치킨|닭|윙|너겟|가라아게|텐더|근위' then '치킨·닭'
    when name ~ '새우' then '새우'
    when name ~ '크래미|맛살|게살|크랩|게맛' then '게살·맛살'
    when name ~ '초밥|횟감|회 |연어회|물회|유부' then '횟감·초밥'
    when name ~ '반건조|마른|건조|쥐포|진미|황태채|노가리|건어|피데기|과메기|멸치' then '건어물'
    when name ~ '오징어|문어|쭈꾸미|주꾸미|낙지|전복|가리비|관자|조개|홍합|굴|해물|한치|소라|꼬막|바지락|키조개|해삼|멍게|게장|꽃게|대게|홍게|해산물|백합|우렁|골뱅이|미더덕' then '해물'
    when name ~ '고등어|연어|명태|동태|갈치|조기|굴비|꽁치|삼치|가자미|대구|생선|참치|장어|민어|우럭|광어|아귀|코다리|황태|북어|임연수|도미|방어|열기|볼락|홍어|가오리|청어|박대|서대|병어|아구|고니|곤이' then '생선'
    when name ~ '아보카도|망고|리치|과일|딸기|블루베리|파인애플|채소|야채|후르츠|람부탄|망고스틴|체리|용과|두리안|베리|키위|자몽|마늘|양파|대파|버섯|옥수수' then '과일·채소'
    when name ~ '김치전|부추전|동태전|동그랑땡|전병|부침|고추튀김|모듬전|녹두전|해물전' then '전·튀김'
    when name ~ '튀김|만두|치즈스틱|치즈볼|떡볶이|순대|감자|분식|짬뽕|돈까스|돈가스|핫도그|피자|볶음밥|면|우동|라면|냉면|국수|밀키트|어묵|오뎅|탕|찌개|국' then '간편식'
    else '기타' end;
$$;
create function bibi_kw.body(v jsonb) returns text language sql immutable parallel safe set search_path='' as $$
  select coalesce(v->>'raw_txt',v->>'txt','');
$$;
create function bibi_kw.tags(v jsonb) returns smallint[] language plpgsql stable set search_path='' as $$
declare b text; s text;
begin
  s:=case when v->>'r'='5' then 'p' when v->>'r' in ('1','2','3') then 'n' end;
  if s is null then return '{}'::smallint[]; end if;
  b:=normalize(bibi_kw.body(v));
  return array(select num from bibi_kw.groups
    where side=s and case when b like any(hints) then regexp_like(b collate "C",pattern,'in') else false end order by num);
end;
$$;

-- At most 500 reviews enter a normal upload chunk. Classify there and reuse the result at final commit.
create function bibi_kw.stage_chunk() returns trigger language plpgsql security definer set search_path='' as $$
begin
  if not exists(select from bibi_kw.release) then return new; end if;
  with pending as (
    select distinct on (k) k,v from (select encode(sha256(convert_to(e->>0,'UTF8')),'hex') k,e->1 v
      from jsonb_array_elements(new.rows) e) input
    where not exists(select from public.bibi_reviews r where r.key_hash=input.k)
    order by k
  )
  insert into bibi_kw.staged select new.upload_id,k,md5(v::text),bibi_kw.tags(v) from pending on conflict do nothing;
  return new;
end;
$$;
create trigger bibi_keyword_stage after insert on public.bibi_chunks for each row execute function bibi_kw.stage_chunk();

create function bibi_kw.record_rows() returns trigger language plpgsql security definer set search_path='' as $$
begin
  if not exists(select from bibi_kw.release) then return null; end if;
  insert into bibi_kw.uploads(key_hash,rid,pid,day,rating,name,category,tags)
    select r.key_hash,coalesce(nullif(public.bibi_review_id(r.review_key,r.data),''),'@'||r.key_hash),r.data->>'pid',
      (to_timestamp((r.data->>'t')::numeric/1000) at time zone 'UTC')::date,(r.data->>'r')::smallint,
      coalesce(p.name,r.data->>'name',''),coalesce(p.category,bibi_kw.category(r.data->>'name')),
      coalesce(s.tags,bibi_kw.tags(r.data))
    from inserted_keyword_reviews r left join bibi_kw.catalogue p on p.pid=r.data->>'pid'
      left join bibi_kw.staged s on s.upload_id=r.upload_id and s.key_hash=r.key_hash
        and s.source_hash=md5((r.data-'baseline_member')::text)
    on conflict(key_hash) do update set rid=excluded.rid,pid=excluded.pid,day=excluded.day,rating=excluded.rating,
      name=excluded.name,category=excluded.category,tags=excluded.tags;
  return null;
end;
$$;
create trigger bibi_keyword_insert after insert on public.bibi_reviews referencing new table as inserted_keyword_reviews
  for each statement execute function bibi_kw.record_rows();
create trigger bibi_keyword_update after update on public.bibi_reviews referencing new table as inserted_keyword_reviews
  for each statement execute function bibi_kw.record_rows();
create function bibi_kw.clear_staged() returns trigger language plpgsql security definer set search_path='' as $$
begin delete from bibi_kw.staged where upload_id=new.id; return new; end;
$$;
create trigger bibi_keyword_chunk_cleanup after update of completed on public.bibi_uploads
  for each row when (new.completed and not old.completed) execute function bibi_kw.clear_staged();

create function public.bibi_keyword_backfill(p_token text,p_release text,p_after text,p_limit integer)
returns jsonb language plpgsql security definer set search_path='' as $$
declare last_key text; page_count integer;
begin
  perform public.bibi_authorize(p_token);
  if p_limit is null or p_limit not between 1 and 500 or p_after is null or p_after !~ '^([a-f0-9]{64})?$' or
    not exists(select from bibi_kw.release where digest=p_release) then raise exception 'Invalid upload backfill' using errcode='22023'; end if;
  with page as materialized (select r.key_hash,r.review_key,r.data from public.bibi_reviews r where r.key_hash>p_after
      order by r.key_hash limit p_limit for key share),
  added as (insert into bibi_kw.uploads(key_hash,rid,pid,day,rating,name,category,tags)
    select r.key_hash,coalesce(nullif(public.bibi_review_id(r.review_key,r.data),''),'@'||r.key_hash),r.data->>'pid',
      (to_timestamp((r.data->>'t')::numeric/1000) at time zone 'UTC')::date,(r.data->>'r')::smallint,
      coalesce(p.name,r.data->>'name',''),coalesce(p.category,bibi_kw.category(r.data->>'name')),bibi_kw.tags(r.data)
    from page r left join bibi_kw.catalogue p on p.pid=r.data->>'pid'
    where not exists(select from bibi_kw.uploads u where u.key_hash=r.key_hash) on conflict do nothing)
  select count(*),max(key_hash) into page_count,last_key from page;
  return jsonb_build_object('processed',page_count,'next_cursor',case when page_count=p_limit then last_key end);
end;
$$;
create function public.bibi_keyword_publish_import(p_token text,p_release text) returns boolean
language plpgsql security definer set search_path='' as $$
begin
  perform public.bibi_authorize(p_token);
  if not exists(select from bibi_kw.release where digest=p_release) or exists(select from bibi_kw.chunks where not done)
    or exists(select from public.bibi_reviews r where not exists(select from bibi_kw.uploads u where u.key_hash=r.key_hash)) then
    raise exception 'Keyword index incomplete' using errcode='22023'; end if;
  update bibi_kw.release set ready=true where digest=p_release;
  return true;
end;
$$;

create function bibi_kw.snapshot(p_token text,p_from text,p_to text,p_source text,p_revision text)
returns text language plpgsql stable set search_path='' as $$
declare snapshot text;
begin
  perform public.bibi_authorize(p_token);
  if p_from is null or p_to is null or p_from !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$' or
     p_to !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])$' or p_from>p_to or
     p_source is null or p_source not in ('all','upload') then raise exception 'Invalid scope' using errcode='22023'; end if;
  select r.digest||':'||b.generation||':'||b.revision into snapshot from bibi_kw.release r
    cross join public.bibi_control b where r.ready and b.singleton;
  if snapshot is null then raise exception 'Keyword index not ready' using errcode='PT503'; end if;
  if p_revision is not null and snapshot<>p_revision then raise exception 'Review index changed' using errcode='40001'; end if;
  return snapshot;
end;
$$;

create function bibi_kw.upload_scope(lo date,hi date,category_filter text,product_filter text,source_filter text)
returns setof bibi_kw.uploads language sql stable set search_path='' as $$
  select u.* from (select distinct on (rid) a.* from bibi_kw.uploads a order by rid,key_hash) u
  where u.day>=lo and u.day<hi and (category_filter is null or u.category=category_filter)
    and (product_filter is null or u.pid=product_filter) and cardinality(u.tags)>0
    and (source_filter='upload' or not exists(select 1 from bibi_kw.history h where h.rid=u.rid));
$$;
create function bibi_kw.totals(lo date,hi date,category_filter text,product_filter text,source_filter text)
returns table(num smallint,n bigint) language sql stable set search_path='' as $$
  select k,sum(c)::bigint from (
    select m.num k,sum(m.n)::bigint c from bibi_kw.monthly m join bibi_kw.catalogue p using(pid)
    where source_filter='all' and m.month>=lo and m.month<hi and (category_filter is null or p.category=category_filter)
      and (product_filter is null or p.pid=product_filter) group by m.num
    union all
    select t,count(*) from bibi_kw.upload_scope(lo,hi,category_filter,product_filter,source_filter) u,
      lateral unnest(u.tags) t group by t
  ) sides group by k;
$$;
create function public.bibi_keyword_rank(p_token text,p_from text,p_to text,p_category text,p_product text,p_source text,p_revision text)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare result jsonb; snapshot text;
begin
  snapshot:=bibi_kw.snapshot(p_token,p_from,p_to,p_source,p_revision);
  select jsonb_build_object('revision',snapshot,
    'p',coalesce(jsonb_agg(item order by n desc,id) filter(where side='p'),'[]'::jsonb),
    'n',coalesce(jsonb_agg(item order by n desc,id) filter(where side='n'),'[]'::jsonb)) into result
    from (select g.side,g.id,t.n,jsonb_build_object('id',g.id,'label',g.label,'reviews',t.n) item
      from bibi_kw.totals((p_from||'-01')::date,((p_to||'-01')::date+interval '1 month')::date,p_category,p_product,p_source) t
      join bibi_kw.groups g using(num)) ranks;
  return result;
end;
$$;

-- The browser slices the untouched string in UTF-16 code units, including preceding emoji.
create function bibi_kw.utf16_length(t text) returns integer
language sql immutable strict parallel safe set search_path='' as $$
  select length(t)+length(regexp_replace(t collate "C",U&'[^\+010000-\+10FFFF]','','g'));
$$;
create function bibi_kw.highlight(t text,pattern text) returns jsonb
language plpgsql immutable strict set search_path='' as $$
declare a integer; b integer;
begin
  if not (t is normalized) then return '[]'::jsonb; end if;
  a:=regexp_instr(t collate "C",pattern,1,1,0,'in');
  if a=0 then return '[]'::jsonb; end if;
  b:=regexp_instr(t collate "C",pattern,1,1,1,'in');
  return jsonb_build_array(jsonb_build_object('start',bibi_kw.utf16_length(left(t,a-1)),
    'end',bibi_kw.utf16_length(left(t,b-1))));
end;
$$;
create function public.bibi_keyword_reviews(p_token text,p_from text,p_to text,p_category text,p_product text,
  p_source text,p_revision text,p_side text,p_group text,p_cursor text,p_limit integer)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare snapshot text; selected bibi_kw.groups; lo date; hi date; last_day date; last_id text;
  items jsonb; next_key text; total bigint;
begin
  snapshot:=bibi_kw.snapshot(p_token,p_from,p_to,p_source,p_revision);
  if p_limit is null or p_limit not between 1 and 50 or (p_cursor is not null and
     (length(p_cursor) not between 12 and 512 or substr(p_cursor,11,1)<>'|' or p_revision is null)) then
     raise exception 'Invalid keyword review page' using errcode='22023'; end if;
  select * into selected from bibi_kw.groups where side=p_side and id=p_group;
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
      where p_source='all' and cardinality(h.tags)>0 and h.tags @> array[selected.num] and h.day>=lo and h.day<hi
      and (p_category is null or p.category=p_category) and (p_product is null or h.pid=p_product)
      and (last_day is null or (h.day,h.rid)<(last_day,last_id))
      order by h.day desc,h.rid desc limit p_limit+1)
    union all
    (select u.rid,u.pid,u.name,u.day,u.rating,bibi_kw.body(r.data) from bibi_kw.upload_scope(lo,hi,p_category,p_product,p_source) u
      join public.bibi_reviews r on r.key_hash=u.key_hash where u.tags @> array[selected.num]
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
revoke all on all tables in schema bibi_kw from public,anon,authenticated,service_role;
revoke all on all functions in schema bibi_kw from public,anon,authenticated,service_role;
revoke all on function public.bibi_keyword_begin_import(text,text,integer,jsonb,jsonb,jsonb),
  public.bibi_keyword_put_import(text,text,integer,text),public.bibi_keyword_backfill(text,text,text,integer),
  public.bibi_keyword_publish_import(text,text),public.bibi_keyword_rank(text,text,text,text,text,text,text),
  public.bibi_keyword_reviews(text,text,text,text,text,text,text,text,text,text,integer) from public,anon,authenticated,service_role;
grant execute on function public.bibi_keyword_begin_import(text,text,integer,jsonb,jsonb,jsonb),
  public.bibi_keyword_put_import(text,text,integer,text),public.bibi_keyword_backfill(text,text,text,integer),
  public.bibi_keyword_publish_import(text,text),public.bibi_keyword_rank(text,text,text,text,text,text,text),
  public.bibi_keyword_reviews(text,text,text,text,text,text,text,text,text,text,integer) to anon;
commit;
