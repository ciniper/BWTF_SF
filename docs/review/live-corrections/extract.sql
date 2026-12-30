-- Export the two result sets as daily.csv and transitions.csv.
-- Only Dec 28 and earlier summaries are used to evaluate starts.
select day, count(*) as stations,
  coalesce(string_agg(station_id, ' ' order by station_id) filter (where cso or status_max='cso'), '') as flagged,
  coalesce(string_agg(station_id, ' ' order by station_id) filter (where status_last='cso'), '') as final,
  bool_or(coalesce(raw_last->>'cso'='BAY#211_SL' and station_id='4613',false))::int as dogpatch
from public.feed_station_days
where day between '2026-09-27' and '2026-12-29' and station_id between '4601' and '4620'
group by day order by day;

select to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as utc,
       t->>'station_id' as station_id, case when t->>'to'='cso' then 'on' else 'off' end as change
from public.alert_log cross join lateral jsonb_array_elements(results->'transitions') t
where not simulated and source in ('watcher','pg_shadow','pg_live')
  and created_at >= '2026-09-27 00:00-07' and created_at < '2026-12-29 22:06-08'
  and ((event_type='cso' and t->>'to'='cso' and t->>'from' is distinct from 'cso')
       or (t->>'from'='cso' and t->>'to' <> 'cso'))
  and not coalesce((t->>'simulated')::boolean,false)
order by created_at,station_id;
