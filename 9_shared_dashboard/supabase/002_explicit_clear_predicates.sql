-- PostgREST's safe-update guard requires explicit predicates even inside RPCs.
-- These primary-key predicates express the already authorized clear operation.
create or replace function public.bibi_clear(p_token text,p_actor text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare rev bigint;
begin
  perform public.bibi_authorize(p_token);
  if length(p_actor) not between 1 and 200 then raise exception 'Invalid visitor'; end if;
  perform 1 from public.bibi_control where singleton for update;
  delete from public.bibi_reviews where key_hash is not null;
  delete from public.bibi_uploads where id is not null;
  update public.bibi_control set revision=revision+1,generation=generation+1,review_count=0 where singleton returning revision into rev;
  return jsonb_build_object('revision',rev);
end;
$$;
