-- Extend the existing immutable review evidence. Previous approvals and replay IDs stay as written.
begin;

create or replace function public.bibi_review_submit(p_token text,p_id uuid,p_actor text,p_review_key text,p_decision text,p_evidence jsonb) returns jsonb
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
    if jsonb_typeof(reason) is distinct from 'object' or reason-array['aspect','quote','subreason']<>'{}'::jsonb or
       jsonb_typeof(reason->'aspect') is distinct from 'string' or jsonb_typeof(reason->'quote') is distinct from 'string' or
       reason->>'aspect' not in ('taste','freshness','quality','delivery','packaging','price','quantity','texture',
       'cooking_convenience','cooking_result','ingredient_composition','description_match','overall_satisfaction') or
       (reason ? 'subreason' and (reason->>'aspect'<>'quantity' or
         jsonb_typeof(reason->'subreason') is distinct from 'string' or reason->>'subreason' not in ('size','weight','count'))) then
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

commit;
