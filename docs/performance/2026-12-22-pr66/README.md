# Today latency baseline · December 22, 2026

[PR #66](https://github.com/ciniper/BWTF_SF/pull/66) reads beach statuses from the watcher with a live fallback. These measurements precede any rollout of that change to production. Start with [the latency summary](latency-summary.csv) for the client tests and [the production baseline](production-baseline.csv) for the week.

## What visitors waited for

All times are milliseconds. Time to first byte (TTFB) includes the client connection in these tests. Total time ends when curl receives the response. Browser rendering and interaction time were outside the measurement.

| December 22 measurement | Production | Preview | Sample per environment |
| --- | ---: | ---: | --- |
| Initial Today TTFB | 1,038 hot | 3,233 cold | 1 |
| Subsequent Today TTFB, median | 1,062.5 | 790 | 10 hot |
| Today TTFB after inactivity | 1,053 hot | 3,269 cold | 1 |
| Subsequent Today TTFB, median | 1,070 | 710 | 5 hot |
| Lab API total time, median | 540 | 519 | 8 hot |

All 17 pairs agreed on all 20 station statuses. The preview also returned a cold TTFB of 3,129 ms in a separate single request. The two paired first requests compared **cold preview with hot production**. The data cannot establish how PR #66 performs on a cold production instance.

| Environment | Git commit | Vercel deployment | Tested host |
| --- | --- | --- | --- |
| Production | `b3ff4c7705d8c9c3aa1a6bfc958f60c84db39afb` | `dpl_5xTTGdss2qCJtHyW4kQqp1UzCJTK` | `bwtf-9kvxc56zs-chazington.vercel.app` |
| Preview | `5b0ef68aa18c61e46df423c3a903211698e07a36` | `dpl_4G69LYr2SaGEKo7wdydHF4LnrteP` | `bwtf-dq78sixzm-chazington.vercel.app` |

## How to read the summaries

The client made 35 Today requests with compression enabled, a unique query parameter and a fresh curl process for each request. The initial run alternated which deployment went first. The paired idle run started both requests together after about 3 minutes 17 seconds of preview inactivity and 3 minutes 48 seconds of production inactivity. After the lab requests, the client sent five more pairs. All page and lab responses were HTTP 200 and cache misses at the edge in `sfo1`, with function execution in `iad1`.

Vercel invocation metrics grouped by start type in ten-second intervals and Python startup logs identified the cold requests. Runtime dependency installation took 1.05–1.19 seconds within the measured cold starts.

The 16 lab requests covered four stations twice per deployment. Sloat, Aquatic Park and Mission Creek showed results from the Supabase getCSV snapshot. Fort Funston showed DataSF results. Every request still queried DataSF. The source-specific groups in the summary partition the `all` row. Station differences limit comparisons by source.

The separate archive `today-latency-2026-12-22-pr66.zip` contains the individual measurements, station comparisons, supporting logs and traffic counts.

## Production before rollout

Vercel recorded **15 cold starts among 4,266 front-page invocations (0.35%)** during December 16–22 UTC. Median function TTFB was 954 ms hot and 4,710 ms cold. The corresponding 95th percentiles were 1,137 and 5,495 ms. The small cold sample makes its percentile sensitive to individual requests. Compare these Vercel metrics only with the same metric after rollout.

- [Production baseline](production-baseline.csv) includes the combined week and both individual deployments. Use either the `all` rows or the deployment rows to avoid double counting. The week includes automatic refreshes, test traffic and possible bots.
- Of 2,016 five-minute windows, 60 had front-page requests immediately after an empty window. All front-page invocations in those 60 windows were hot. Other routes can still keep the shared Flask function active. These are invocation counts, so the results cannot identify unique visitors or their first visits.

## Repeat after deployment

1. Record the deployed commit, deployment ID and activation time. Verify 20 actual statuses, the last successful check time and any unavailable responses or timeouts.
2. After 24 hours and again after seven full days, query Vercel Observability for `chazington/bwtf-sf`. Filter production to `/`, `/today` and `/index.html`. Group by `function_start_type` and use the new deployment ID to isolate the release.
3. Use `vercel.function_invocation.count` for counts and `vercel.function_invocation.ttfb_ms` for p50 and p95. Compute the cold share from counts. Record any changes in automatic refresh cadence. Compare with the previous production deployment above.
4. Repeat the client tests separately, keeping region and start type visible. Save a new dated folder so this baseline remains intact.
