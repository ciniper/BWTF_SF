# Open-Meteo usage and 429 investigation

## Calls from the web app

| Caller | Weather request | Frequency |
| --- | --- | --- |
| Official refresh in [page.py](../features/forecast/page.py) and [live_dashboard.py](../features/forecast/live_dashboard.py) | Forecast API, ICON, one SF point, four hourly variables, seven past and six forecast days | Scheduled at :05 and :35. Feed updates, direct refresh requests and recovery from missing or stale data can also trigger it. |
| [Alternative refresh](../features/forecast/alternative_forecast.py) | Same request with the registered weather model, ECMWF and GFS by default | One authorized request per enabled alternative at :05 and :35. No provider call on dropdown selection. |
| Historical mode in [live_dashboard.py](../features/forecast/live_dashboard.py) | Archive API if the requested window ends more than five days ago, otherwise the forecast API with ICON | One per valid historical lookup. No application cache on this path. |
| [Learn conditions](../features/learn/collect.py) | Forecast and Marine APIs in parallel, one site, default models | Two calls per valid conditions lookup. No application cache on this path. |

The normal schedule starts 48 calls per model per day. The three-model configuration starts 144 per day. The original two-model staging test started 96 per day alongside 48 in production. These are HTTP requests before retries, other traffic or provider weighting. The official and alternative live paths can each retry once. They skip waits above six seconds or beyond the remaining time budget. Ordinary reads of a fresh snapshot, polling, checkpoint grading, and the SFPUC color collector do not fetch Open-Meteo data.

## Other callers

- [forecast_models.py](../features/forecast/src/collectors/forecast_models.py) uses the GFS, ECMWF and DWD ICON endpoints, including via the standalone [forecast CLI](../features/forecast/src/api/predict.py).
- [historical.py](../features/forecast/src/collectors/historical.py) downloads archive weather for research.
- [openmeteo_previous_runs.py](../features/forecast/src/collectors/openmeteo_previous_runs.py) downloads Previous Runs and Historical Forecast data in batches. Stage scoring reads local data.

No app route or checked-in scheduler was found running these batch downloads. External jobs and other clients sharing an outbound address are outside this audit.

## Matched refreshes, December 18–23, 2026

Vercel logs from 07:49:38 UTC December 18 through 16:53 UTC December 23 show 35 staging refreshes with a first-attempt 429 (14 ICON, 21 ECMWF). One ICON retry also returned 429. All 36 attempts ran in iad1. The 14 corresponding production ICON requests ran in sfo1 and reached the checkpoint step, which follows successful snapshot storage. No production 429 surfaced in the reviewed logs. Production lacked the preview's per-attempt logging. HTTP 200 by itself can also mean the old snapshot was served.

This evidence favors investigating regional egress before changing the refresh schedule. [Vercel outbound addresses](https://vercel.com/docs/networking/static-ips) can vary, and [Open-Meteo's free concurrency queue](https://github.com/open-meteo/open-meteo/issues/1650) is per IP. The region does not identify the outbound IP, and the old logs cannot distinguish concurrency from a time-window quota.

## San Francisco staging trial

Between December 23 at 9:53 AM and December 25 at 8:10 AM Pacific, all 260
logged forecast weather requests in the San Francisco previews succeeded on
the first attempt. This includes verification requests. The trial started
with ICON and ECMWF, then added GFS, synchronized all three schedules and
finally switched to the build with Live Corrections V3. The latest build
contributed 63 of the requests (one verification cycle and 20 scheduled cycles).
All 23 expected checkpoints were present at that check.

The region change is a plausible explanation for the improvement. The trial
did not identify the outbound IP or control for provider load. Verify the
runtime region in Vercel logs when comparing deployments. The preview used
a deployment-only `sfo1` override.

## How to compare future runs

1. Filter Vercel logs for `open_meteo` and `status=429`. Group by deployment, region, source, model and limit. The categories are concurrent, minute, hour, day and unknown. `retry_after_s` is the provider's normalized delay (or absent or invalid). `retry_in_s` is the live client's chosen wait. Unknown reasons stay redacted.
2. Count first attempts separately from retries. For live refreshes, match by request ID to the final result and check snapshot generation times. Learn and historical diagnostics report 429s only.
3. Compare the same staging build and schedule in iad1 and sfo1 in separate windows, with only one active staging scheduler. Keep production unchanged. Compare ICON against corresponding production slots and ECMWF against its prior staging runs. Track stale intervals as well as counts. An improvement would support a regional explanation without proving a single IP caused it.
