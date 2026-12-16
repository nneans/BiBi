-- Run only against a disposable local database with migrations 001–004 applied.
begin;
do $test$
declare
  token text:=repeat('t',64);
  live uuid:=gen_random_uuid();
  paused uuid;
  resumed uuid;
  status jsonb;
begin
  update public.bibi_control set token_hash=encode(sha256(convert_to(token,'UTF8')),'hex'),
    revision=11,review_count=20 where singleton;
  insert into public.bibi_ai_runs(id,revision,review_count,base_end,state,completed_at)
    values(live,10,18,0,'complete',now());
  insert into public.bibi_ai_assets(run_id,path,sha256,body_gzip)
    values(live,'/mdl.json',repeat('a',64),decode('1f8b','hex'));
  update public.bibi_ai_control set enabled=true,live_run=live,processed_revision=10,
    processed_count=18,last_success=now() where singleton;

  paused:=(public.bibi_ai_claim(token,'fixture')->>'run_id')::uuid;
  if not has_function_privilege('anon','public.bibi_ai_pause_claude(text,uuid)','execute')
     or has_function_privilege('authenticated','public.bibi_ai_pause_claude(text,uuid)','execute') then
    raise exception 'Unexpected pause RPC grants';
  end if;
  begin
    perform public.bibi_ai_pause_claude(repeat('x',64),paused);
    raise exception 'Accepted unauthorized pause';
  exception when insufficient_privilege then null; end;
  begin
    perform public.bibi_ai_pause_claude(token,live);
    raise exception 'Accepted another run as active';
  exception when serialization_failure then null; end;

  if public.bibi_ai_pause_claude(token,paused) is distinct from '{"ok":true,"revision":11}'::jsonb then
    raise exception 'Pause did not acknowledge its revision';
  end if;
  status:=public.bibi_ai_status(token);
  if status->>'state' is distinct from 'waiting_claude'
     or (status->>'live_run')::uuid is distinct from live
     or (status->>'processed_revision')::bigint is distinct from 10
     or (status->>'pending')::bigint is distinct from 2
     or status->>'last_success' is null or status->>'error' is not null
     or status->>'lease_until' is not null then
    raise exception 'Pause changed the last publish or left a lease/error';
  end if;
  if public.bibi_ai_asset_get(token,'/mdl.json',null)->>'sha256' is distinct from repeat('a',64) then
    raise exception 'Pause lost access to the live asset';
  end if;

  resumed:=(public.bibi_ai_claim(token,'resume')->>'run_id')::uuid;
  if resumed is null or resumed=paused then raise exception 'Paused revision could not be reclaimed'; end if;
  perform public.bibi_ai_pause_claude(token,paused);
  if public.bibi_ai_claim(token,'race')->>'reason' is distinct from 'busy' then
    raise exception 'Retry of old pause released the current lease';
  end if;
  perform public.bibi_ai_fail(token,resumed,'synthetic failure');
  if public.bibi_ai_status(token)->>'state' is distinct from 'failed' then
    raise exception 'Actual worker failure was hidden';
  end if;

  resumed:=(public.bibi_ai_claim(token,'expired')->>'run_id')::uuid;
  update public.bibi_ai_control set lease_until=now()-interval '1 minute' where singleton;
  begin
    perform public.bibi_ai_pause_claude(token,resumed);
    raise exception 'Expired owner paused the current revision';
  exception when serialization_failure then null; end;
  resumed:=(public.bibi_ai_claim(token,'recover')->>'run_id')::uuid;
  perform public.bibi_ai_pause_claude(token,resumed);
  update public.bibi_control set revision=12 where singleton;
  if public.bibi_ai_status(token)->>'state' is distinct from 'waiting' then
    raise exception 'Old pause spilled into a new upload revision';
  end if;
end $test$;
rollback;
