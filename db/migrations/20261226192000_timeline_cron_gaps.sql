-- Optional service-only reader for databases running the original watcher.
-- Return only bounded gaps between successful ticks, never job text, user or logs.
-- No matching job/history means unknown coverage, not a continuous outage.
create function public.bwtf_timeline_cron_gaps(p_start timestamptz, p_end timestamptz)
returns jsonb language sql stable security definer set search_path = ''
as $$
  with ticks as (
    select distinct date_trunc('minute', r.start_time) as t
    from cron.job_run_details r join cron.job j using (jobid)
    where j.jobname = 'bwtf-shadow-tick' and r.status = 'succeeded'
      and p_end > p_start and p_end - p_start <= interval '367 days'
      and r.start_time >= p_start - interval '1 day'
      and r.start_time < p_end + interval '1 day'
  ), pairs as (
    select t, lag(t) over(order by t) + interval '1 minute' as missed from ticks
  )
  select case when count(*) < 2 then null else coalesce(
    jsonb_agg(jsonb_build_object('start', greatest(missed,p_start), 'end', least(t,p_end)) order by t)
      filter (where missed < t and missed < p_end and t > p_start), '[]'::jsonb) end
  from pairs
$$;
revoke all on function public.bwtf_timeline_cron_gaps(timestamptz,timestamptz) from public, anon, authenticated;
grant execute on function public.bwtf_timeline_cron_gaps(timestamptz,timestamptz) to service_role;
