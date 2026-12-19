# Supabase architecture audit and cleanup plan

**18 December 2026 · Design review · No implementation or rollout**

Keep all 20 production tables for now. The clearest redundancy is repeated work.
Several consumers fetch the same beach feed, while unrelated maintenance depends on
a successful forecast. The most urgent recovery issue is that the recorded migration
history cannot reliably build the application from scratch.

**Review decisions**

1. Preserve independent evidence, including the 30-minute color collector's reads,
   runs and current pointers. Keep daily summaries and fixed forecast checkpoints.
2. **Decided, implementation pending.** Retire the Python alert daemon and keep
   PostgreSQL as the sole automated subscriber alert sender.
3. **Decided, implementation pending.** Only explicitly selected recipients may
   receive TEST alerts. An empty selection means preview only.
4. Agree on a reproducible, disabled-by-default database bootstrap before changing
   schedules or retiring compatibility code.
5. Set freshness limits for each feed consumer and retention periods for operational
   and personal data. Proposed values below are for review.

## Evidence and boundaries

The read-only audit compared public catalogs, grants, dependencies, function body
hashes, cron metadata, bounded aggregates and repository callers. Counts are a
snapshot around 19:50–19:55 UTC, not a live dashboard. No subscriber rows, message
bodies, runtime secrets or integration URLs are included.

| Reference | What it establishes |
|---|---|
| [main at b3ff4c7](https://github.com/ciniper/BWTF_SF/tree/b3ff4c7/db/migrations) | Production code reference, 30 historical SQL files |
| [Baseline at 48b5908](https://github.com/ciniper/BWTF_SF/tree/48b5908/db/baseline) | Manual staging bootstrap through the Aquatic Park/Dogpatch correction |
| [Draft #30](https://github.com/ciniper/BWTF_SF/pull/30) · [4fd1d88](https://github.com/ciniper/BWTF_SF/tree/4fd1d88) | Independent color observations and forecast-derived fallback |
| [Draft #42](https://github.com/ciniper/BWTF_SF/pull/42) · [1a2886c](https://github.com/ciniper/BWTF_SF/tree/1a2886c) | Model registry, alternative refreshes and official checkpoint compatibility |

| Catalog | Production bwtf-sf | Staging forecast-staging-42 |
|---|---:|---:|
| Public tables / views | 20 / 2 | 24 / 3 |
| Functions including overloads / non-internal triggers | 27 / 3 | 32 / 5 |
| Indexes / invalid indexes | 36 / 0 | 45 / 0 |
| Active cron jobs / recorded migrations | 4 / 9 | 3 / 5 |
| RLS-enabled tables / policies | 20 / 0 | 24 / 0 |
| Security-definer functions | 17 | 18 |
| Edge Functions / storage buckets | 0 / 0 | 0 / 0 |

All 27 production function bodies matched definitions found in main and the
baseline. All 32 staging bodies matched the baseline plus the two draft branches.
Body matches alone do not verify signatures, grants, deployed application code or
external configuration. Staging contains both drafts and cannot demonstrate either
change in isolation. Its watcher is off and getCSV disabled. Production has both
enabled, with the watcher in live mode.

## Current data flow

```mermaid
flowchart TD
    B[SFPUC getBeaches] --> W[Postgres minute watcher]
    B --> P[Python pages and monitoring]
    B --> F[Forecast engine]
    B --> C[Independent color collector · staging]
    C --> R[Reads, runs and current pointers]
    W --> D[Raw daily summaries and sample dates]
    W --> E[Effective status and escalation detection]
    E --> Q[Suppression and 15-minute queue]
    Q --> A[Dispatch and delivery log]
    A --> H[HTTP result checks]
    E -->|Transitions| F
    T[Scheduled refresh] --> F
    L[DataSF lab results] --> F
    L --> P
    F --> S[Successful official snapshot store]
    S --> K[Change history and checkpoints]
    S --> M[Sample mirror]
    S --> V[Brevo event polling]
    G[SFPUC getCSV] --> O[Validated runtime and revision history]
    O --> P
    I[SFPUC email import] --> J[Messages, ingestion runs and inbox]
```

### Source of truth by question

| Question | Evidence to use | Important limit |
|---|---|---|
| What did SFPUC display? | Original getBeaches fields, #30 reads for sampled instants | A 30-minute sample cannot exclude a brief change between observations |
| What was the worst or latest condition that day? | feed_station_days | Daily flags and maxima lose transition order |
| When did the map first show a sample date? | feed_sample_dates | Preserve approximate backfills as approximate |
| What should trigger a notification? | Effective CSO mapping, classifier and watcher state | Simulation state must stay separate from historical evidence |
| When did a lab result first appear or change? | getCSV observations and refresh-derived DataSF first-seen times | First observation is distinct from lab publication time |
| Which published result should a page use? | DataSF by station, collection date and analyte, with fresh provisional getCSV data for gaps | Keep Surfrider/BWTF independent testing identifiable |
| What did the city communicate? | Original SFPUC messages and revisions | Visibility settings govern presentation |
| What forecast was served or graded? | Current cache for serving, official checkpoints for fixed-time grading | Change history excludes some inputs and alternative runs |
| What happened to an alert? | Event log, per-message HTTP outcome, then provider events | HTTP acceptance alone cannot establish delivery |

## Production object inventory and dependencies

### Watcher, subscribers and delivery

| Table | Writer and purpose | Dependency or decision |
|---|---|---|
| subscribers | Signup, management and unsubscribe flows | Eligibility and preferences, retain uniqueness guarantees |
| watcher_config | Operational configuration | Watcher, refresh and dispatch settings need restricted access |
| watcher_runtime | Minute watcher request and harvest state | Health checks and forecast freshness |
| watcher_state_shadow | Current effective station status and simulation markers | Live transition detector and forecast reader |
| simulated_cso | Test overrides | Consulted during processing even when empty |
| alert_status_day | Last Pacific day per station and status | Suppresses repeat alerts independently of feed summaries |
| alert_pending | Pending batch per subscriber | Foreign key to subscribers, recheck before dispatch |
| alert_log | Escalation, downgrade and batch events | Event audit and delivery linking |
| alert_deliveries | Individual rendered messages and outcomes | Foreign key to alert_log, archive and provider reconciliation |
| watcher_errors | Operational failures | Error writer prunes entries older than 90 days when invoked |

**The shadow watcher sends real alerts.** The job, function and state table kept
their rollout names. Document the live meaning before considering a rename.
The three enabled triggers run `set_updated_at` on subscribers and watcher state,
and `bwtf_link_deliveries` on alert_log. Keep all three.

[Watcher SQL](../db/migrations/013_forecast_cadence_and_error_log.sql) retrieves
and harvests the feed asynchronously. It processes transitions, records daily
history and can request an extra forecast refresh on a transition. The last
observed watcher tick and daily write were at 19:52 UTC for a 20-station day.

[Frequency rules](../db/migrations/20261118051745_alerts_frequency.sql) merge
eligible escalations per subscriber, keep the worst state per station and retain
the initial 15-minute deadline. Simulated delivery follows a separate immediate
path. Preserve daily suppression, downgrade logging and eligibility checks.
No overdue batches, unchecked deliveries or unlinked deliveries appeared in the
snapshot. This establishes queue state only.

[Delivery checks](../db/migrations/015_alert_deliveries.sql) harvest HTTP results.
[Provider polling](../features/alerts/deliveries.py) reconciles later Brevo events.
Keep both. Review whether recipient details must remain in event JSON once linked
message records exist.

### Feed and sample history

| Table | Evidence at audit | Role |
|---|---|---|
| feed_station_days | 1,660 rows since September 27 | Per-station/day flags, maximum, latest status and raw last observation, tick count |
| feed_sample_dates | 361 rows, 34 approximate | First observed date appearance and initial colors |
| samples | 20,662 backfills and 1,019 refresh rows | DataSF mirror with first-seen time per raw value |
| sfpuc_getcsv_runtime | Last success 19:49 UTC, zero consecutive failures | Latest validated result set and request coordination |
| sfpuc_getcsv_observations | 890 baseline, 600 appeared, 7 changed | Timing and revision evidence for sample gap analysis |

The [daily writer](../db/migrations/018_feed_sample_dates.sql) preserves even
brief flags in daily aggregates. Today, CSO history and forecast rules read this
history. A green → red → green day can end green while retaining a red maximum.
Neither that summary nor its per-station raw fields guarantee a complete atomic
feed observation.

The [sample mirror](../shared/samples_mirror.py) keys on station, date, analyte
and raw value. **97 station/date/analyte groups had multiple values.** Investigate
corrections before deduplicating. The `samples_lag` view reads refresh rows only.
Direct use outside repository readers is uncertain. Preserve its semantics.

[Early laboratory results](../shared/sfpuc_live.py) use a 30-second local cache,
require enabled collection and a last good read within six minutes, and defer to
DataSF on a match. Keep the timing history when provisional display expires.
Centralize identifier matching, precedence, provenance and freshness across pages.
The [recording importer](../scripts/import_getcsv_recordings.py) is another writer.

### Forecasts and city email

| Table | Evidence and responsibility |
|---|---|
| forecast_predictions | Current official cache and refresh coordination, 19:35 UTC at audit |
| forecast_changes | 671 material changes since September 27, with repeated confirmations |
| forecast_checkpoints | 191 earliest observations in fixed Pacific slots |
| sfpuc_email_messages | Original messages, deduplication keys, revision and visibility metadata |
| sfpuc_email_ingest_runs | 28 import runs, latest December 16, including ignored and duplicate counts |

[Forecast storage](../features/forecast/page.py) fingerprints rounded probabilities,
rules, rain and beach status/CSO flags. Timestamps and model identity are excluded.
A change record cannot prove every raw map field was unchanged. Preserve the
earliest checkpoint in each slot starting 00:05, 06:05, 12:05 and 18:05 Pacific.
[Prospective grading](../features/forecast/src/models/grade_prospective.py) reads
slot zero. [Migration 024](../db/migrations/024_retire_forecast_history.sql)
moved first snapshots and retired forecast_history. Historical export paths with
that name still have a purpose.

The [email store](../features/sfpuc_updates/store.py) uses the invoker view
`sfpuc_email_inbox` and capture/visibility RPCs. An [import script](../scripts/import_sfpuc_email.py)
exists. External scheduling remains unverified. Preserve revision and conflict
handling even if raw payload retention changes.

## Staging changes to preserve during design

### #30 · Independent 30-minute color observations

The [collector migration](https://github.com/ciniper/BWTF_SF/blob/4fd1d88/db/migrations/20261119080653_feed_color_transitions.sql)
creates a disabled job initially. Staging had it enabled. Each minute the tick
can harvest a response or recover a pending request. Attempts are spaced at
least 30 minutes apart. Do not replace the tick with a half-hour cron expression
without redesigning response handling.

| Table | Responsibility | Staging observation |
|---|---|---|
| feed_color_reads | Timestamped normalized station evidence | 9 reads |
| feed_color_runs | Consecutive identical states per station, including missing and resumed states | 20 runs, 180 confirmations |
| feed_color_state | Current run pointer per station, foreign key to runs | 20 pointers |
| feed_color_runtime | Request, processing and failure state | Zero consecutive failures |

Keep all four. Runs compress repeated states for the writer and pointers avoid
rebuilding history every tick. A gap exceeding 45 minutes breaks continuity.
The [timeline reader](https://github.com/ciniper/BWTF_SF/blob/4fd1d88/features/cso_history/color_history.py)
currently builds spans from reads and consults forecast_changes for earlier
coverage or when reads are unavailable. Label fallback evidence and gaps.
No direct timeline dependency on stored runs was identified. The writer uses them.

At 48 successful reads per day, allow for 17,520 reads and about 350,400 station
confirmations per 365 days at 20 stations. Confirmations do not each create a run.
Validate deterministic reconstruction, missing and returning stations, gaps,
date-only changes, duplicate responses, stale responses, DST and source cutover.

### #42 · Forecast registry and compatibility

The [registry migration](https://github.com/ciniper/BWTF_SF/blob/1a2886c/db/migrations/20261216000000_live_model_registry.sql)
extends forecast_predictions to multiple models. ID 1 remains official.
The physical checkpoint table becomes `forecast_model_checkpoints` with a
date/slot/model key and historical promotion marker. The invoker view
`forecast_checkpoints` selects the earliest qualifying official snapshot per slot.
Preserve this interface for grading. Staging had two enabled models, seven view
rows and six alternative checkpoints.

Two forecast_predictions triggers retire a previous registry entry on model
identity change and checkpoint alternative snapshot updates. Alternatives should
produce no official change log, sample mirror, delivery polling or alerts.

**Test before rollout.** Capture an alternative, promote it in the same slot and
capture another snapshot. The conflict rule retains the earliest per-model row.
Check that the official view still gives the correct as-served evidence, including
when no earlier official snapshot exists. This is an untested edge case.
Also test disabled models, identity mismatches, concurrent refresh claims and
official-only reads across promotion boundaries.

## Function map

Names below include every public function observed. Grouping reflects callers,
not permission to invoke them.

| Responsibility | Production functions |
|---|---|
| Orchestration | bwtf_shadow_tick, bwtf_process_payload, bwtf_log_error |
| Interpretation | bwtf_classify, bwtf_effective_cso, bwtf_feed_sample_date |
| Decisions and batching | bwtf_log_escalations, bwtf_log_downgrades, bwtf_queue_alerts, bwtf_flush_alerts, bwtf_still_in_effect |
| Dispatch | bwtf_dispatch_live, bwtf_sms_gateway, bwtf_render_alert (four and five arguments) |
| Delivery | bwtf_link_deliveries, bwtf_check_deliveries |
| History | bwtf_record_feed_day, bwtf_record_forecast, bwtf_record_forecast_change |
| Forecast scheduling | bwtf_forecast_refresh, bwtf_keepalive |
| Laboratory observations | bwtf_getcsv_tick, bwtf_record_getcsv |
| City email | sfpuc_capture_email_batch, sfpuc_set_email_visibility |
| Modification timestamps | set_updated_at |

Staging adds `bwtf_feed_color_tick`, `bwtf_record_feed_colors`,
`bwtf_retire_previous_model`, `bwtf_checkpoint_alternative` and
`bwtf_refresh_alternatives`. It replaces the body of `bwtf_record_forecast`
while preserving the RPC signature.

## Where processing overlaps

### Repeated getBeaches calls · high confidence, high change risk

The [Python client](../shared/sfpuc_api.py) performs an upstream request per
fetch_stations invocation. Callers include [comparison](../features/comparison/comparison.py)
and the Today board, [alerts and raw inspection](../features/alerts/page.py),
[monitoring](../features/alerts/monitoring.py), [CSO history](../features/cso_history/page.py),
the [forecast engine](../features/forecast/live_dashboard.py) and the opt-in
Python watcher. Alternative engine refreshes can multiply traffic. The SQL watcher
already polls every minute. Scheduled opportunities are roughly 1,440 watcher
polls and 48 official refreshes daily plus transitions, visits and any enabled
alternatives. Actual HTTP volume was not measured.

**Proposal.** Publish a complete validated observation with acquisition time,
roster, source and freshness from the existing watcher. Preserve the last good
observation on failure. Agree on maximum age, stale presentation and fallback
per reader. Compare against independent reads before moving one consumer at a
time. Keep alert detection independent of application cache availability.
Retain explicit upstream diagnostics and #30's separate observation stream.
Do not substitute simulation-aware watcher state or per-station daily rows.

### Classification · intentional differences, high change risk

The [classifier](../db/migrations/20261121171413_sfpuc_posted_precedence.sql)
prioritizes a CSO, then red sample color, then a nonempty posting with red or
green posting color unless sample color is Y. W can fall through to posted.
Python retains richer display states before reducing severity.

[Effective CSO attribution](../db/migrations/20261125075243_aquatic_dogpatch_cso.sql)
moves the specific 4613 / BAY#211_SL carrier flag to Dogpatch 4620 when applicable.
The daily writer uses raw fields. The alert processor uses effective attribution
and handles simulations. Preserve these distinctions in a common fixture suite
for SQL and [Python mapping](../shared/cso_mapping.py). Cover W, Y, red, nulls,
an existing destination flag, malformed input, downgrade, recovery and simulation.

### Forecast side effects · high confidence, medium to high change risk

A successful official cache write gates checkpointing, change history, DataSF
mirroring and Brevo event polling. Model or weather failure can delay the last
two. Give delivery reconciliation an independently monitored, idempotent retry
path. Reuse fetched samples where possible and define a separate catch-up path
for missed mirror windows. Validate with simulated forecast failure, duplicate
events, worker overlap and mocked providers. Never use an alert send as a probe.

## Operations and retention

| Job | Environment | Schedule | Successes in prior 24 hours |
|---|---|---|---:|
| bwtf-shadow-tick | Production | Every minute | 1,440 |
| bwtf-check-deliveries | Production | Every minute | 1,440 |
| bwtf-getcsv-tick | Production | Every minute, requests about every two minutes | 1,440 |
| bwtf-forecast-refresh | Production / staging | :05 and :35 | 48 / 24 |
| bwtf-forecast-alternatives | Staging | :10 and :40 | 24 |
| bwtf-feed-color-collector | Staging | Every minute, 30-minute attempt interval | 268 |

Staging counts cover partial activity windows. Production had six watcher errors
in seven days (two fetch, four harvest) despite successful scheduled invocations
in the shorter window. Handled failures can leave a successful cron status.
Track last validated feed, missing stations, consecutive failures, checkpoint gaps,
forecast age, outstanding batches, HTTP checks and provider reconciliation age.

### Storage and retention proposals

Production cron.job_run_details occupied **55 MB** with history back to August 16.
At current cadence, 4,368 daily executions generate about 1.59 million annual
records. Compare this with samples (~6 MB), forecast_changes (~3.4 MB),
alert_deliveries (~1.5 MB), checkpoints (~1 MB), station days (744 KB),
email messages (488 KB), getCSV observations (344 KB), alert_log (264 KB)
and watcher_errors (80 KB). Sizes include associated indexes.

- Review successful cron retention of 14–30 days and failed runs of 60–90 days.
  Confirm platform maintenance, incident reporting needs and ownership first.
  Estimate eligible rows and preserve diagnostics before approving any deletion.
- Keep the existing watcher error window. Monitor pruning during quiet periods.
- Preserve long-term observations, corrections and grading evidence. Reassess
  snapshot duplication against measured growth before normalizing payloads.
- Decide separate windows for event metadata, delivery bodies, provider IDs,
  unsubscribe links, recipient details and raw incoming mail. Verify archives,
  access requirements and recovery before implementing any expiration.

### Indexes

No obvious identical duplicates or invalid application indexes surfaced.
Production statistics reported a July 24 reset. Individual observation periods
can be shorter. Watcher state, station days, sample dates and simulation primary
keys each exceeded one million scans. The unchecked-delivery index exceeded
116,000. Keep uniqueness and foreign-key support even with low read counts.

Review `sfpuc_getcsv_observations_observed_idx` (0 scans),
`feed_sample_dates_first_seen_idx` (1) and `samples_source_idx` (31) over
a representative reporting cycle. Staging's run-time index has little history.
Keep the registry uniqueness constraint. Compare plans on representative
synthetic date windows, due batches and checkpoint reads before changing indexes.

## Permissions and RLS

No application table/view grants to PUBLIC, anon or authenticated were observed.
Zero policies is consistent with the current server-mediated access pattern.
It does not establish authorization at application routes.

- Service role has broad rights including DELETE, TRIGGER and TRUNCATE on 16
  production tables. Map actual read/write/RPC needs first. Newer ingestion
  tables already have narrower grants. Test both permitted and denied operations
  with synthetic identities before tightening access.
- No observed security-definer function allowed anon or authenticated execution.
  Those roles can execute invoker helpers bwtf_classify, bwtf_sms_gateway and
  set_updated_at. Verify whether those grants are needed.
- Privileged routines have configured search paths, commonly public. Prefer
  qualified names and a restricted search path when revising them. Check schema
  creation rights, overloads, owners and default privileges after recreation.
- samples_lag uses default view behavior. Review invoker semantics before any
  broader grant. The email inbox and staging checkpoint views already use invoker
  behavior. No public application tables appeared in publication metadata.

See Supabase guidance on [views and RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
and [function privileges](https://supabase.com/docs/guides/database/functions).

## Reproducibility and migration history

Production's nine ledger entries cover getCSV observations, collector, headers
and null placeholders, alert frequency, posting precedence, email capture and
visibility, and the CSO attribution correction. Versions and filenames differ.
The ledger starts after the original watcher setup. The baseline branch documents
a replay failure where collector scheduling preceded required infrastructure.

Staging records initial observations, the pre-registry baseline, a separate
feed_sample_dates RLS correction, the registry and then color transitions.
The staging baseline generator includes the RLS setting missing from historical
migration 018. The baseline is a one-time manual bootstrap, outside the migration
directory. It does not repair automatic provisioning or include #42.

The #30 migration filename sorts before some changes already in production and
before #42, although staging recorded #42 first. Resolve migration identity and
ordering explicitly before either rollout. Never replay the historical chain
over the consolidated snapshot or edit the live ledger to force agreement.

**Acceptance for a future baseline**

1. Start from an empty disposable PostgreSQL 17 environment with Supabase roles,
   pg_cron and pg_net support. Block outbound communications and use synthetic data.
2. Construct the baseline once with disabled jobs, blank integration settings,
   no subscribers, watcher off and collection disabled. Verify no queued requests.
3. Compare signatures, bodies, owners, columns, constraints, indexes, views,
   triggers, grants, RLS, runtime seeds and expected migration versions.
4. Test #30 alone, #42 alone and their agreed combined order. Account for schedule
   creation in migrations before running them. Check permission and reader parity.
5. Rebuild from scratch a second time. Compare resulting catalogs and document
   rollback and recovery separately from any proposed production transition.

## Decision 1 · Retire the Python alert daemon

**Accepted for future implementation.** Remove the opt-in background poller,
its automatic send and observe modes, and the obsolete watcher_state access.
Recover the PostgreSQL watcher on failure instead of starting a second sender.
This document changes no running service.

The production audit found eight pg_live simulated events in the preceding
90 days and no watcher, thread_shadow or manual events. These are log entries,
not delivery counts or proof that no external process exists. The Python thread
is already disabled on Vercel. Retiring it removes opt-in local automatic
dispatch and observation, including for file-backed simulations.

Before removing startup wiring, inventory external users and document recovery.
Preserve the dashboard, simulation storage and overlays, both CSO and posting
tests, targeted PostgreSQL TEST delivery, historical email simulator and rendering.
Move classify() before removing its module. CSO history and #30 depend on it,
and an import failure can silently return an empty station roster. Migrate
/api/watcher from process-local get_last_run() to safe PostgreSQL health
metadata and verify existing consumers. Test real transitions during a simulation,
clearing, recipient filtering and a single sender using synthetic data and mocked
transports.

## Decision 2 · Simulation recipient safety

**Accepted for future implementation · Option A.** No recipients selected means
preview only. Operators must select each intended recipient individually. There
is no broadcast option. This applies to both posting and CSO simulations across
automatic, manual and standalone delivery paths. Real alerts remain independent.

**Current behavior until implementation.** The [dashboard](../features/alerts/page.py) currently
treats no checked recipients as every eligible subscriber at the selected sites.
PostgreSQL filters targeted tests by subscriber. The separate manual CSO endpoint
and [standalone script](../run_subscription_alerts.py) use a
[station-based dispatcher](../features/alerts/cso_alerts.py) without the saved
recipient restriction. The script also treats station IDs as CSOs regardless of
simulation kind. Removing the daemon does not change these independent paths.
The audit identified a possible unintended send, not evidence of one.

**Acceptance criteria.** An empty selection must produce zero outbound TEST
messages on every channel, including on later watcher ticks. Missing or invalid
targeting must never broaden the audience. Keep manual and standalone senders
from sending simulated events unless they enforce the same restrictions. Validate
with overlapping subscriptions, unselected stations, mixed real and test events,
both simulation kinds and email/SMS combinations before any rollout.

## Retirement decisions

| Candidate | Evidence and confidence | Gate before retirement |
|---|---|---|
| bwtf_keepalive | High. Migration 013 removed the hourly schedule. No active job or identified internal caller | Check external schedulers, operational scripts and invocation telemetry |
| Python daemon and watcher_state access | High for obsolete database path. [Migration 012](../db/migrations/012_history_tables.sql) dropped the table | Decision 1 accepted. Isolate helpers and verify recovery and single-sender behavior |
| Four-argument bwtf_render_alert | Medium. Delegates to the five-argument form used by [Python](../features/alerts/render.py) | Inspect old clients and RPC signatures, preserve rendering fallback and parity |
| Older CSO history fallback, phase setup and comparison scripts | Uncertain. Useful for incomplete environments or diagnostics | Inventory manual use and archive recovery instructions first |
| Old watcher_state and forecast_history tables | Already absent in both environments | No deletion needed. Preserve valid historical references and exports |

[WSGI startup](../app/wsgi.py) still calls [start_watcher](../features/alerts/watcher.py).
Vercel disables the thread and elsewhere it requires opt-in. Its configured
Supabase path references the removed table. CSO history and alerts still use
classification and status helpers from the module. Avoid deleting the whole
module or recreating watcher_state just to make the old sender start.

## Prioritized cleanup plan

These are reviewable work areas. Each future change needs its own scoped diff,
validation and recovery plan. No merge, deployment, job activation or data
removal follows from accepting this document.

| Priority | Work and owner by subsystem | Risk | Evidence required to proceed |
|---|---|---|---|
| 1 | Alert operations · document the live sender, inventory external callers, investigate fetch/harvest errors and document PostgreSQL recovery | High if sender behavior changes | One sender, synthetic transition and recovery tests, no outbound requests |
| 1 | Database provisioning · establish the canonical baseline and migration order | High | Repeatable clean builds and catalog comparison above |
| 1 | Application access · inventory service-role grants and sensitive retention | High | Caller-by-caller authorization tests and reviewed retention scope |
| 2 | Forecast and delivery · decouple reconciliation and sample recovery | Medium–high | Forced forecast failure with mocked providers, no duplicate events |
| 2 | Feed consumers · pilot a shared validated observation | High | Compare freshness, missing stations, failures and classifications, retain a reader rollback path |
| 2 | Database operations · bound cron history | Medium | Approved windows, diagnostics preserved and staged volume check |
| 3 | Maintenance · retire confirmed dead paths and review indexes | Low to high by object | External-use review, representative plans and reversible changes |

**Open questions.** Who owns external import schedules and watcher recovery?
What age is acceptable for each live reader? Which recipient and email fields
must remain recoverable, and for how long? What should grading show on same-slot
promotion? Resolve these before implementing the relevant change.

**Limits.** The audit did not execute application RPCs, test provider delivery,
replay migrations, measure upstream traffic, inspect secrets or prove the absence
of external clients. Staging observations describe a short operating window.
All proposed validation remains future work.
