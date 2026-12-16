-- Run in an isolated test database after both company-host migrations.
begin;
update public.bibi_control set token_hash=encode(sha256(convert_to(repeat('a',64),'UTF8')),'hex'),
  company_host_token_hash=encode(sha256(convert_to(repeat('b',64),'UTF8')),'hex') where singleton;
insert into public.bibi_company_assets(package_sha,asset_path,gzip_sha,gzip_bytes)
  values (repeat('d',64),'/test.json',encode(sha256(decode('0102','hex')),'hex'),2);
set local role anon;
do $$
begin
  begin
    perform payload from public.bibi_company_assets;
    raise exception 'Direct asset table read succeeded';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_company_asset('invalid',repeat('d',64),'/test.json');
    raise exception 'Invalid token accepted';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_company_put_asset(repeat('a',64),repeat('d',64),'/test.json','AQI=');
    raise exception 'Other host seeded an asset';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_company_put_asset(repeat('b',64),repeat('d',64),'/test.json','AQM=');
    raise exception 'Wrong payload accepted';
  exception when invalid_parameter_value then null; end;
  perform public.bibi_company_put_asset(repeat('b',64),repeat('d',64),'/test.json','AQI=');
  perform public.bibi_company_put_asset(repeat('b',64),repeat('d',64),'/test.json','AQI=');
  if public.bibi_company_asset(repeat('b',64),repeat('d',64),'/test.json') is distinct from decode('0102','hex') then
    raise exception 'Round trip changed asset bytes';
  end if;
  begin
    perform public.bibi_company_asset(repeat('b',64),repeat('d',64),'/missing');
    raise exception 'Missing file served';
  exception when sqlstate 'PT404' then null; end;
end;
$$;
rollback;
