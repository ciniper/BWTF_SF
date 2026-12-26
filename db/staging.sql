-- Manual setup for an empty Supabase staging branch only. Never deploy as a migration.
-- Verify the project in the SQL editor first. Run as the cron owner before
-- the registry migration. For manual replay, run once between 005 and 013
-- so 013's ON CONFLICT DO NOTHING preserves the blank refresh URL. On a
-- schema-only clone run immediately. Already queued requests cannot be recalled.
--
-- Leave preview_origin NULL for isolation only. After the registry migration,
-- rerun immediately (the migration schedules a job) with NULL to pause or
-- with the verified HTTPS Vercel preview origin (no path or trailing slash).
-- Use only the branch's Supabase URL/key on that preview, FORECAST_CACHE_WRITE=1,
-- ALERT_WATCHER_INTERVAL=off, SFPUC_EMAIL_ENABLED=false and no delivery secrets.
-- The preview must accept pg_net requests. SQL cannot configure Vercel.

begin;
do $$
declare
  preview_origin constant text := null;
  job_id bigint;
begin
  if exists (select 1 from public.subscribers)
     or exists (select 1 from public.watcher_config
                where (key = 'mode' and value = 'live')
                   or (key = 'brevo_api_key' and value <> '')) then
    raise exception 'Expected a data-less staging branch without live delivery configuration';
  end if;
  if preview_origin is not null then
    if preview_origin !~ '^https://bwtf(-sf)?-(git-[a-z0-9-]+|[a-z0-9]{9})-chazington[.]vercel[.]app$'
       or preview_origin like '%-git-main-%' then
      raise exception 'Expected a BWTF Vercel preview origin or NULL';
    end if;
    if to_regprocedure('public.bwtf_refresh_alternatives()') is null
       or to_regprocedure('public.bwtf_forecast_refresh()') is null then
      raise exception 'Both forecast migrations must be installed before enabling refreshes';
    end if;
  end if;

  -- Only manage this application's jobs. Do not disturb other project tasks.
  for job_id in select jobid from cron.job where jobname in (
    'bwtf-shadow-tick', 'bwtf-check-deliveries', 'bwtf-getcsv-tick',
    'bwtf-keepalive', 'bwtf-forecast-refresh', 'bwtf-forecast-alternatives',
    'bwtf-forecast-gfs'  -- temporary standalone job from the three-model trial
  ) loop
    perform cron.unschedule(job_id);
  end loop;

  insert into public.watcher_config (key, value) values
    ('mode', 'off'), ('brevo_api_key', ''), ('alert_from_email', ''),
    ('healthchecks_ping_url', ''), ('keepalive_url', ''),
    ('site_url', coalesce(preview_origin, 'https://staging.invalid')),
    ('forecast_refresh_url', coalesce(preview_origin || '/forecast/api/refresh', ''))
  on conflict (key) do update set value = excluded.value, updated_at = now();

  -- A schema-only clone lacks the singleton inserted by 005. After the
  -- registry migration the row has required model metadata, so never replace it.
  if not exists (select 1 from public.forecast_predictions where id = 1) then
    insert into public.forecast_predictions (id) values (1);
  end if;

  if preview_origin is not null then
    perform cron.schedule('bwtf-forecast-refresh', '5,35 * * * *',
                          'select public.bwtf_forecast_refresh()');
    perform cron.schedule('bwtf-forecast-alternatives', '5,35 * * * *',
                          'select public.bwtf_refresh_alternatives()');
  end if;
end $$;
commit;
