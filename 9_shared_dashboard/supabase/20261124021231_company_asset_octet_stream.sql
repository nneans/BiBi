begin;
-- Modern PostgREST chooses raw binary output from the declared media type.
create domain public."application/octet-stream" as bytea;
drop function public.bibi_company_asset(text,text,text);
create function public.bibi_company_asset(p_token text,p_release text,p_path text)
returns public."application/octet-stream" language plpgsql stable security definer set search_path='' as $$
declare result bytea;
begin
  perform public.bibi_authorize(p_token);
  select payload into result from public.bibi_company_assets where package_sha=p_release and asset_path=p_path;
  if result is null then raise exception 'Asset unavailable' using errcode='PT404'; end if;
  return result;
end;
$$;
revoke all on function public.bibi_company_asset(text,text,text) from public,anon,authenticated,service_role;
grant execute on function public.bibi_company_asset(text,text,text) to anon;
notify pgrst,'reload schema';
commit;
