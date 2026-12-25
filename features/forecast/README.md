# SF Sewage Overflow Forecast

> **Reading guide (2026-11-29):** this document contains early research ideas and
> historical reports as well as implementation notes. It is not a description of
> every currently served model. For installation, use the [root README](../../README.md#installation).
> For [Live Corrections V3](LIVE_COMPOSITION_DESIGN.md), see `page.py`, `public_engine.py` and `live_policy.py`.
> For the underlying model, see `live_dashboard.py`.
> Model changes follow the frozen [stage protocol](STAGES_PROTOCOL.md).


Predicts the likelihood of Combined Sewer Overflow (CSO) events in San Francisco based on rainfall models — both historical correlation and real-time forecasts.

## The Problem

San Francisco has a **combined sewer system** — stormwater and sewage share the same pipes. During heavy rain, the system's 200 million gallons of underground storage can overflow, discharging partially treated wastewater into the ocean and bay. The city posts beaches *after* a discharge occurs, but by then people may have already been in the water.

**This project aims to predict CSO events *before* they happen**, giving surfers, swimmers, and beachgoers advance warning.

## Approach

### Phase 1: Historical Correlation Model
Build a dataset correlating **cumulative rainfall** with **known CSO discharge events** to establish thresholds:
- At what cumulative rainfall (over what time window) do discharges begin?
- How do antecedent conditions (prior rain, soil saturation) affect the threshold?
- Do different drainage basins (Westside, North Shore, Southeast) have different thresholds?

### Phase 2: Real-Time Forecasting
Use weather forecast models to predict CSO likelihood in the next 1-7 days:
- **1-2 days out**: GFS, ECMWF, ICON models should agree — high confidence
- **3-7 days out**: ECMWF most reliable — moderate confidence
- **7+ days**: Low confidence, general awareness only

### Phase 3: Hyperlocal Adjustments
Account for SF's microclimates and topography:
- Winds from the south → less impact (rain shadow)
- Winds from the west → more impact (orographic lifting over Twin Peaks, Mt. Davidson, Seacliff headlands)
- Even low hills significantly increase local rainfall beyond what models predict

## Domain Knowledge

*From Rubin Goldberg, former SFPUC engineer:*

### Key Rainfall Thresholds (Marina District reference)
| Metric | Level of Interest | Likely CSO |
|--------|------------------|------------|
| 3-hour total | ~0.5" with preceding rain | ⚠️ Interesting |
| Running 24-hour total | ~0.75" | ⚠️ Of interest |
| Running 24-hour total | >1.0" | 🚨 Definitely interesting |

### CSO Discharge Behavior (observed Feb 2025 storm)
- ~1.0" in NE city, ~1.3" in SE, ~1.5" in west
- Ocean Beach outfalls: **discharging** (Westside basin, lower threshold)
- Islais Creek & Mission Creek: **discharging** (Southeast basin)
- North Shore & Southeast main outfalls: **not discharging** (higher capacity)
- This suggests **different basins have different overflow thresholds**

### Weather Model Guidance
| Timeframe | Best Model | Reliability |
|-----------|-----------|-------------|
| 1-2 days | GFS, ECMWF, ICON (should agree) | High |
| 3-7 days | ECMWF | Moderate |
| 7+ days | Any | Low (guesswork) |

If models **disagree** at 1-2 days, that itself is a signal worth flagging.

## Data Sources

### Rainfall — Historical & Real-Time

| Source | Type | Access | Notes |
|--------|------|--------|-------|
| **SFPUC Rain Gauges** | 21 gauges citywide | Not publicly shared in useful format | Best data but hard to get |
| **Weather Underground PWS** | Personal weather stations | Web scrape / API | Can export as txt |
| **NOAA/NWS** | Professional stations | Free API (MesoWest) | SFOC1 station |
| **NOAA Tides & Currents** | Met observations | Free API | Includes precip |
| **Windy (ECMWF)** | Forecast model | Web scrape only (license blocks API) | 3-hr totals, 7-day forecast |
| **GFS** | Forecast model | Free API (NOAA) | Hourly, global |
| **ICON** | Forecast model | Free (DWD) | German model, good for Pacific storms |

#### Key Weather Stations (SF)
| Station | Location | ID |
|---------|----------|----|
| Marina Blvd & Fillmore | Marina District | KCASANFR2075 |
| 1762 North Point | Marina | KCASANFR1851 |
| Casa Sanchez | Mission/SOMA | KCASANFR2077 |
| Outer Sunset | Sunset District | KCASANFR1317 |
| Meadowlark | Windy PWS | f07ed4a1 |
| SFOC1 | SF (NWS/MesoWest) | SFOC1 |

### CSO Events — Historical

| Source | Type | Notes |
|--------|------|-------|
| **SFPUC Beach Map** | Real-time CSO status | `infrastructure.sfwater.org/lims.asmx/getBeaches` |
| **BWTF repo** | Real-time scraper | Can poll and log events |
| **Friends of Mission Creek** | CSO tracking | https://www.friendsofmissioncreek.org/cso |
| **SFPUC Annual Reports** | Historical discharge data | May need FOIA/public records request |
| **EPA ECHO** | NPDES permit violations | Discharge monitoring reports |

### Beach Postings — Historical (signs up / signs down)

| Source | Type | Notes |
|--------|------|-------|
| **CA State Water Board — BeachWatch** | Every SF beach advisory since 1999, per SFPUC station, with posting and reopening dates and cause | [data.ca.gov dataset](https://data.ca.gov/dataset/beach-water-quality-postings-and-closures); stored under `data/beachwatch/` by `src/collectors/beachwatch.py --refresh` (see its NOTES.md). DataSF and the live feed carry samples, not postings. |

## CSO Outfall Geography

### Drainage Basins & Outfalls
```
                    Golden Gate
                   ┌───────────┐
    North Shore ──►│ Aquatic Pk │  NSB outfalls
    Basin          │ Crissy Fld │  (higher capacity)
                   │ Crane Cove │
                   │ Mission Ck │
                   └───────────┘
                                        SF Bay
    ┌──────────┐                   ┌───────────┐
    │Ocean Bch │◄── Westside       │Islais Ck  │◄── Southeast
    │Fort Fun  │    Basin          │Candlestk  │    Basin
    │China Bch │    CSD-001-007    │           │    SEB outfalls
    │Baker Bch │    (lower thresh) │           │
    └──────────┘                   └───────────┘
      Pacific Ocean                   SF Bay (south)
```

**Key insight**: Westside basin (Ocean Beach) appears to have a **lower overflow threshold** than North Shore, likely due to pipe capacity and storage differences.

## Current package and local startup

Run from the **repository root**, using the environment installed by the
[root setup guide](../../README.md#installation):

```bash
python -m app.wsgi
```

Open `/forecast` on the local server. No collector, retraining job, database
migration, or separate prediction CLI is needed to start the served forecast.
The old `python -m src.api.predict` startup instruction described an earlier
standalone layout and is not the current app entry point.

```text
features/forecast/
  page.py              Flask feature handlers and forecast persistence policy
  live_dashboard.py    Live inputs and forecast composition
  src/collectors/      Research and data collection utilities
  src/models/          Training, scoring, and model comparison utilities
  data/                Committed data and model artifacts
  protocols/           Earlier frozen scoring protocols
  requirements-rain.txt  Optional rainfall research dependencies
```

## Swapping a part (weather model, weights, gauge, basins, live corrections)

See [SWAPS.md](SWAPS.md): build the new piece next to the served one, score it with the stages build, then promote.

## Reports (what to read)

Static pages under `reports/`, served by the app at `/reports/<name>.html`; `/reports/`
is the index (`export_reports_index.py` → `reports/index.html`), linked from the
forecast page and the Model check. Current, in reading order: the forecast, stage
by stage (`export_stages_report.py`); how the forecast works
(`export_how_it_works.py`); inside the overflow model (S2), one explorer per model
set (`export_model_explorer.py`); from an overflow to beach risk (S3–S4,
`export_stage2_explorer.py`). Archived pages are listed in the index's `ARCHIVED`
table, stamped with a banner and never regenerated. Every number on a page is
computed from the model files or the stage artifacts; the explorers end with a
self-check against scikit-learn / the stored scorecard.

```bash
venv/bin/python features/forecast/src/models/export_stages_report.py                   # the forecast, stage by stage
venv/bin/python features/forecast/src/models/export_how_it_works.py                    # how the forecast works
venv/bin/python features/forecast/src/models/export_model_explorer.py --offline        # today's set's S2 explorer
venv/bin/python features/forecast/src/models/export_model_explorer.py --offline --model icon-w38-nosplit-lt1-bflags   # a candidate's
venv/bin/python features/forecast/src/models/export_stage2_explorer.py                 # S3–S4, every model set
venv/bin/python features/forecast/src/models/export_reports_index.py                   # the index, and the archive banners
```

An S3–S4 variant (stored as a "stage 2 variant": the beach split and its lingering table) is fit and paired
with any overflow model as a candidate set:

```bash
venv/bin/python features/forecast/src/models/stage2_variants.py fit                 # fit a variant (the outfall split)
venv/bin/python features/forecast/src/models/stage2_variants.py save --stage1 icon-trees-nosplit-lt1-bflags --variant v2   # saved as icon-trees-osplit-lt2-bflags
```

Re-run after `train_v4.py` / `--rescore` / `leaderboard.py --save`.

Every set on disk, with its description, its five stages and its weights as plain numbers:
`data/models/catalog.json` (generated by `src/models/export_catalog.py`; SWAPS.md, "The model catalog").

Names: overflow models `gb_v1` (trees) and `logit_v1` (weights); stage 2
versions `v1` (basin composition) and `v2` (outfall split). A set is named by
its five stages' codes at the time it was made (`shared/lineup.py`,
STAGES_DESIGN.md Part B 36): the served set is `icon-t9wind3h-osplit-lt2more-bflags`.
Basin flags (V2) is the stored benchmark. Public forecasts stamp Live Corrections V3
(`live_v3`) separately from the model name. Names before
2026-10-07 (`logit_v1_s2v2`, `gb_v1`) are in `lineup.RENAMED`. The old release
label "v4" is retired (2026-09-26).

## Live model registry

The dropdown defaults to the model in `data/models/served.json`. In Supabase,
`forecast_predictions` holds one current snapshot, generation timestamp and
refresh lock per model. Row 1 remains the enabled official slot. Its generated
`promoted` flag is true, and no other row can have that flag. The official
writer checks the engine stamp and publishes the descriptor's name and lineup
with the snapshot. When a new model takes that slot, the previous model is
retained disabled. An existing candidate row for the new model is reused for
the retired model. Historical roles stay as recorded at issuance.

The page reads the enabled alternatives' IDs and lineups on page load. Selecting
one reads its stored snapshot. Both views check for updates every minute,
warn after 45 minutes and stop showing predictions at four hours. A missing
alternative never starts a computation. The promoted path keeps its existing
recovery behavior. Without the registry migration only the official model appears.

### Scheduling and failure isolation

The existing official job and feed-triggered refresh still run through
`/forecast/api/refresh`. Only these official publications write the change log,
mirror samples or poll deliveries. The official schedule stays at :05 and :35.
At those same times, a separate Supabase job
dispatches one POST per enabled alternative to `/forecast/api/refresh-alternative`.
Each request has a single-use UUID in its body, claimable for three minutes.
The production handler claims that model's row before loading the engine.
A stale worker cannot publish over a newer claim. Failed runs leave the last
successful snapshot and timestamp intact. No additional Vercel cron is needed.

Both paths log Open-Meteo request timing and retry at most once on 429,
502–504, timeout or connection failure. The retry waits for jittered backoff
and respects Retry-After. A wait over six seconds or insufficient remaining
request budget leaves the next attempt to a later refresh. For the ECMWF
alternative only, hourly precipitation from −0.05 mm up to zero is logged
and set to zero before conversion to inches. Larger negatives and negative
wind speeds still reject the alternative snapshot.

For the [Open-Meteo usage audit and 429 diagnostics](../../docs/open-meteo-usage.md), see the caller inventory and matched staging and production refreshes.

The migration enables ECMWF IFS and GFS alongside the official ICON forecast.
All three use Live Corrections V3. The schedules align at the minute, but
provider calls and publication times can differ. To register another supported
model, insert a row with its packaged candidate's exact `model_id` and `lineup`
JSON and set `enabled` to true. Leave the numeric ID to the database.
The alternative job picks it up automatically on the next cycle.
`live_options.py` checks the name, family and five stages against the packaged
manifest. New providers, unshipped artifacts or new stage implementations
require code or artifact changes. The engine checks shared volume and threshold
hashes before running, so review those pins when changing the official artifacts.

### Checkpoints and comparison

`forecast_model_checkpoints` retains the earliest successful result per model,
Pacific date and slot starting at 00:05, 06:05, 12:05 and 18:05. Old rows
are marked official, using the recorded name or `legacy-unknown` when unstamped.
The service-only `forecast_checkpoints` view keeps the original grader's one
official result per slot, even on a day with a promotion. The official T0
export and scores are unchanged.

For a read-only comparison export into a new slot directory, run

```bash
python features/forecast/src/models/export_live_checkpoints.py --output /tmp/live-comparison --slot 0
```

Each model gets a separate grader-compatible CSV, plus a shared `_roles.csv`
of issuance times and official status. Supply `--model MODEL_ID` to export one.
Compare matching issue dates, slots, leads and zones with available observations.
A missed refresh can leave a gap or a later capture. Keep comparison files
separate from the official grading input.

### Rollout after approval

The application can ship before the SQL. The migration in
`db/migrations/20261216000000_live_model_registry.sql` assumes 005, 013, 023 and
024 are installed and the current official snapshot is ICON or empty. Check
the configured refresh URL and the official model before applying it. Running
the migration starts the alternative schedule. Verify the first successful
publication for each enabled model, one checkpoint per slot, and the official
view and change log. To pause a candidate, disable its row. Its history stays
available for evaluation.

The San Francisco staging trial added GFS manually and used separate cron jobs
for GFS and ECMWF. Do not replay this migration on an existing registry.
On a fresh installation verify one official job and one alternative job at
:05 and :35, with two distinct alternative requests per cycle. The manual
`db/staging.sql` setup also removes the trial's standalone GFS job on rerun.

For an offline rehearsal, run `node tests/forecast_registry.cjs` with
`@electric-sql/pglite` 0.5.16 available to Node. It uses an in-memory database
with simulated cron and HTTP calls to check the seeded lineups, schedules,
dispatch tokens, checkpoint isolation and staging pause.

## References

- [SFPUC Beach Water Quality Map](https://webapps.sfpuc.org/sapps/beachesandbay.html)
- [Friends of Mission Creek — CSO Tracking](https://www.friendsofmissioncreek.org/cso)
- [SFPUC Combined Sewer System](https://www.sfpuc.gov/about-us/our-systems/sewer-system/our-combined-sewer)
- [SFPUC Ocean & Beach Monitoring](https://www.sfpuc.gov/programs/ocean-and-beach-monitoring)
- [Windy ECMWF Forecast](https://www.windy.com/37.803/-122.437?rain)
- [MesoWest API](https://mesowest.utah.edu/cgi-bin/droman/mesomap.cgi)

## License

MIT
