-- Keep only the reviewed source needed to replay human training labels.
begin;

create table public.bibi_review_training_sources (
  correction_id uuid primary key references public.bibi_review_corrections(id),
  source_row jsonb not null check (jsonb_typeof(source_row)='object'),
  captured_at timestamptz not null default now(),
  backfilled boolean not null default false
);
alter table public.bibi_review_training_sources enable row level security;
revoke all on public.bibi_review_training_sources from public,anon,authenticated,service_role;

create function public.bibi_review_training_source(p_correction public.bibi_review_corrections) returns jsonb
language sql stable set search_path='' as $$
  select jsonb_strip_nulls(jsonb_build_object(
    'pid',s.product_id,'name',r.data->'name','r',r.data->'r','t',r.data->'t','m1',r.data->'m1',
    'rel',r.data->'rel','review_id',s.review_id,'related_review_id',r.data->'related_review_id','raw_txt',s.source_text
  ))
  from public.bibi_reviews r cross join lateral public.bibi_review_source(r.review_key,r.data) s
  where r.key_hash=p_correction.key_hash and r.review_key=p_correction.review_key
    and s.review_id=p_correction.review_id and s.product_id=p_correction.product_id
    and public.bibi_review_canonical_key(s.review_id)=r.key_hash
    and encode(sha256(convert_to(s.source_text,'UTF8')),'hex')=p_correction.source_text_sha256;
$$;

create function public.bibi_review_capture_training_source() returns trigger
language plpgsql security definer set search_path='' as $$
declare original jsonb;
begin
  select public.bibi_review_training_source(c) into original from public.bibi_review_corrections c where c.id=new.correction_id;
  if original is null then
    raise exception 'Confirmed training source did not match the reviewed source' using errcode='40001';
  end if;
  insert into public.bibi_review_training_sources(correction_id,source_row) values(new.correction_id,original)
    on conflict (correction_id) do nothing;
  return new;
end;
$$;

-- Serialize the trigger handover and backfill against approval and review mutations.
do $$ begin perform 1 from public.bibi_control where singleton for update; end $$;

create trigger bibi_review_capture_training_source after insert on public.bibi_review_correction_events
  for each row when (new.status='confirmed') execute function public.bibi_review_capture_training_source();

with exact_sources as materialized (
  select c.id,public.bibi_review_training_source(c) as source_row
  from public.bibi_review_corrections c
  join public.bibi_review_correction_events e on e.correction_id=c.id and e.status='confirmed'
  join public.bibi_control b on b.singleton and b.generation=c.generation
)
insert into public.bibi_review_training_sources(correction_id,source_row,backfilled)
  select id,source_row,true from exact_sources where source_row is not null
  on conflict (correction_id) do nothing;

create function public.bibi_ai_training_examples(p_token text,p_cursor uuid default null,p_revision bigint default null,
  p_generation bigint default null,p_processed_revision bigint default null,p_limit integer default 25) returns jsonb
language plpgsql security definer set search_path='' as $$
declare current_revision bigint; current_generation bigint; current_processed bigint; stamp jsonb;
  raw_rows jsonb; corrections jsonb; correction_count bigint; unresolved_count bigint; digest text; next_id text;
begin
  perform public.bibi_authorize(p_token);
  if p_limit is null or p_limit not between 1 and 100 or
     (p_cursor is null and (p_revision is not null or p_generation is not null or p_processed_revision is not null)) or
     (p_cursor is not null and (p_revision is null or p_revision<0 or p_generation is null or p_generation<0 or
       p_processed_revision is null or p_processed_revision < -1 or p_processed_revision>p_revision)) then
    raise exception 'Invalid training export page';
  end if;
  select revision,generation into current_revision,current_generation from public.bibi_control where singleton for share;
  -- Publishing can mark decisions applied without advancing the shared data revision.
  select processed_revision into current_processed from public.bibi_ai_control where singleton for share;
  if p_cursor is not null and (p_revision,p_generation,p_processed_revision) is distinct from
      (current_revision,current_generation,current_processed) then
    raise exception 'Training export snapshot changed; restart from the first page' using errcode='40001';
  end if;
  stamp:=jsonb_build_object('revision',current_revision,'generation',current_generation,'processed_revision',current_processed);

  with latest as (
    select distinct on (c.product_id,c.review_id) c.id,c.review_id,c.product_id,c.source_text_sha256,e.revision,e.created_at as confirmed_at
    from public.bibi_review_corrections c
    join public.bibi_review_correction_events e on e.correction_id=c.id and e.status='confirmed'
    where c.generation=current_generation and e.revision<=current_revision
    order by c.product_id,c.review_id,e.revision desc
  ), exportable as (
    -- Resolve the exact receipt after selecting the latest decision. An unavailable
    -- receipt stays unresolved instead of making a superseded decision current again.
    select l.* from latest l join public.bibi_review_training_sources s on s.correction_id=l.id
    where s.source_row->>'review_id'=l.review_id and s.source_row->>'pid'=l.product_id
      and encode(sha256(convert_to(s.source_row->>'raw_txt','UTF8')),'hex')=l.source_text_sha256
  ), page as (
    select e.*,row_number() over(order by e.id) as position
    from exportable e where p_cursor is null or e.id>p_cursor order by e.id limit p_limit+1
  ), payload as (
    select p.id,p.position,c.review_key,s.source_row,jsonb_build_object(
      'id',p.id,'review_id',p.review_id,'product_id',p.product_id,'source_text_sha256',p.source_text_sha256,
      'decision',c.decision,'evidence',c.evidence,'confirmed_at',p.confirmed_at,'applied_at',a.created_at,'revision',p.revision
    ) as decision
    from page p join public.bibi_review_corrections c on c.id=p.id
    join public.bibi_review_training_sources s on s.correction_id=p.id
    left join public.bibi_review_correction_events a on a.correction_id=p.id and a.status='applied'
  ) select coalesce(jsonb_agg(jsonb_build_array(review_key,source_row) order by id) filter(where position<=p_limit),'[]'::jsonb),
      coalesce(jsonb_agg(decision order by id) filter(where position<=p_limit),'[]'::jsonb),
      (select count(*) from exportable),(select count(*) from latest)-(select count(*) from exportable),
      (select encode(sha256(convert_to(coalesce(string_agg(id::text,E'\n' order by id),''),'UTF8')),'hex') from exportable),
      case when count(*)>p_limit then max(id::text) filter(where position=p_limit) end
    into raw_rows,corrections,correction_count,unresolved_count,digest,next_id from payload;

  return stamp||jsonb_build_object('schema',1,'snapshot',stamp,'count',correction_count,'unresolved_count',unresolved_count,
    'corrections_sha256',digest,'rows',raw_rows,'corrections',corrections,'next_cursor',next_id);
end;
$$;

revoke all on function public.bibi_review_training_source(public.bibi_review_corrections),public.bibi_review_capture_training_source()
  from public,anon,authenticated,service_role;
revoke all on function public.bibi_ai_training_examples(text,uuid,bigint,bigint,bigint,integer) from public,anon,authenticated,service_role;
-- The Worker calls PostgREST with its publishable key and a separate server-only DB token.
grant execute on function public.bibi_ai_training_examples(text,uuid,bigint,bigint,bigint,integer) to anon;

commit;
