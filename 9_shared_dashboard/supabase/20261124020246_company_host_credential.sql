-- Each host can be enrolled or revoked without changing the other host's key.
begin;
alter table public.bibi_control add column company_host_token_hash text
  check (company_host_token_hash ~ '^[a-f0-9]{64}$');

create or replace function public.bibi_authorize(p_token text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if p_token is null or length(p_token) <> 64 or not exists (
    select 1 from public.bibi_control where singleton
      and encode(sha256(convert_to(p_token, 'UTF8')), 'hex')
        in (token_hash, company_host_token_hash)
  ) then
    raise exception 'Unauthorized database access' using errcode='42501';
  end if;
end;
$$;
revoke all on function public.bibi_authorize(text) from public,anon,authenticated;
commit;
