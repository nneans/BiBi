begin;

-- Only the database administrator can declare a release. A host may populate
-- a declared file only with the exact bytes whose digest was approved.
create table public.bibi_company_assets (
  package_sha text not null check (package_sha ~ '^[a-f0-9]{64}$'),
  asset_path text not null check (asset_path ~ '^/[a-zA-Z0-9/_.-]+$' and length(asset_path) <= 300),
  gzip_sha text not null check (gzip_sha ~ '^[a-f0-9]{64}$'),
  gzip_bytes integer not null check (gzip_bytes between 1 and 26214400),
  payload bytea,
  primary key (package_sha, asset_path)
);
alter table public.bibi_company_assets enable row level security;
revoke all on public.bibi_company_assets from public, anon, authenticated, service_role;

create function public.bibi_company_put_asset(p_token text,p_release text,p_path text,p_gzip_base64 text)
returns boolean language plpgsql security definer set search_path='' as $$
declare item record; uploaded bytea;
begin
  if p_token is null or length(p_token) <> 64 or not exists(
    select 1 from public.bibi_control where singleton
      and company_host_token_hash=encode(sha256(convert_to(p_token,'UTF8')),'hex')
  ) then raise exception 'Access denied' using errcode='42501'; end if;
  select gzip_sha,gzip_bytes into item from public.bibi_company_assets
    where package_sha=p_release and asset_path=p_path;
  if not found then raise exception 'Undeclared asset' using errcode='PT404'; end if;
  if p_gzip_base64 is null or length(p_gzip_base64) <> 4*((item.gzip_bytes+2)/3) then
    raise exception 'Invalid asset size' using errcode='22023';
  end if;
  uploaded:=decode(p_gzip_base64,'base64');
  if octet_length(uploaded) <> item.gzip_bytes or encode(sha256(uploaded),'hex') <> item.gzip_sha then
    raise exception 'Invalid asset digest' using errcode='22023';
  end if;
  update public.bibi_company_assets set payload=uploaded
    where package_sha=p_release and asset_path=p_path and payload is null;
  return true;
end;
$$;

create function public.bibi_company_asset(p_token text,p_release text,p_path text)
returns bytea language plpgsql stable security definer set search_path='' as $$
declare result bytea;
begin
  perform public.bibi_authorize(p_token);
  select payload into result from public.bibi_company_assets where package_sha=p_release and asset_path=p_path;
  if result is null then raise exception 'Asset unavailable' using errcode='PT404'; end if;
  return result;
end;
$$;

revoke all on function public.bibi_company_put_asset(text,text,text,text),public.bibi_company_asset(text,text,text)
  from public,anon,authenticated,service_role;
grant execute on function public.bibi_company_put_asset(text,text,text,text),public.bibi_company_asset(text,text,text)
  to anon;
commit;
