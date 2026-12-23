# The Oceanside fill: the gauge's own readings through NOAA's dead runs

*Brian, 2026-12-04. Branch `design/sfpuc-osp-fill`. Companion to `SFPUC_GAUGES_PLAN.md` (the survey of SFPUC's
SMR rain tables and why the rest of that plan stops here) and `RAIN_SOURCES.md` (the earlier grading of rain
sources, which introduced the MRMS fill). Every number below is printed by
`venv/bin/python features/forecast/src/models/osp_fill_report.py` from committed files.*

## What this is

The forecast's rain is the two NOAA gauges, SF Downtown and SF Oceanside. The Westside and Southeast overflow
models are trained on their mean. The Oceanside station goes quiet for weeks at a time, reporting exactly 0.00
through storms; the record has eight such runs since 2018, 341 days. The served set is trained on the raw record:
through those runs the record says Oceanside had 0.00, and the Westside and Southeast models are fed the mean of
the two gauges, so on Jan 6 2019 (a 39 MG discharge) the model was fed 0.64 in where the mean should have been
1.36, roughly half. Ten of the 65 Westside discharge days since 2018 fall in a dead run: seven of the 51 in the
training window (through Oct 2025) were learned on half their rain, and the other three are Feb 2026 scoring
days. They are mid-sized days, 15% of the days and 8% of the volume; the period's three largest (Dec 31 2022,
Jan 8 2018, Oct 24 2021) are not among them. Serving and scoring apply a rule (`gauge_outage_v1`) that
detects the run and reads Downtown instead; a candidate rule (`gauge_outage_v2`) reads MRMS radar at the
gauge's cell from Oct 2020. Neither is the gauge.

The NOAA "SF Oceanside" station (USC00047767) is SFPUC's Oceanside plant gauge, reported to NOAA by SFPUC. The
same gauge's daily total is printed in SFPUC's monthly Self-Monitoring Report to the Regional Board, on the
"Monthly Wet Weather / Flow Summary – Westside" page, as `OSP Rain Gauge`, with a notes block naming any day
SFPUC zeroed or substituted. Those reports are text PDFs from January 2018 on and the chapter holds all of them
(`data/01_ciwqs_smr_pdfs`, from CIWQS). So the dead runs can be filled with the instrument's own reading rather
than a stand-in. That is all this change does.

## 1. The NOAA station is this gauge

Days both report, outside NOAA's dead runs: 2,398. Identical to the cent on 2,317 (96.6%). 39 days differ by more
than 0.05 in, and they sort into four kinds:

| kind | days | example |
|---|---|---|
| NOAA short | 21 | 2021-10-24: NOAA 2.24, report 5.18, Downtown 4.02 (the atmospheric river) |
| NOAA has 0, report has rain | 7 | 2018-10-05: report 1.02, both NOAA gauges 0.00 (suspicious either way) |
| SFPUC zeroed it, NOAA kept it | 7 | 2020-03-09: NOAA 1.90, Downtown 0.00; SMR note "anomalous, zeroed" |
| NOAA high | 4 | 2024-11-21/22: NOAA 2.47 then 0.03, report 0.50 then 2.47 (a day shift) |

Over those 2,398 days NOAA sums to 135.24 in and the report to 140.38 in. The report is the QC'd version: SFPUC
zeroes readings it knows to be instrument faults and says so in the notes (3/9/2020, 10/13/2023, 9/30/2024,
10/21/2025, among others). The full table is in the report script's output.

## 2. NOAA's dead runs since 2018

| run | days | Downtown (today's fill) | SMR Oceanside | MRMS cell | wet days ≥0.1 | storm days ≥0.5 | Westside discharge days |
|---|---|---|---|---|---|---|---|
| 2018-01-12 → 2018-02-25 | 45 | 1.30 | 0.92 | | 3 | 0 | 1 |
| 2018-03-01 → 2018-03-02 | 2 | 1.01 | 1.07 | | 2 | 1 | 1 |
| 2018-12-25 → 2019-01-31 | 38 | 5.13 | 5.19 | | 9 | 3 | 3 |
| 2019-12-30 → 2020-03-06 | 68 | 2.47 | 2.41 | | 5 | 1 | 1 |
| 2023-04-12 → 2023-08-01 | 112 | 1.23 | 0.45 | 0.74 | 2 | 0 | 0 |
| 2023-10-23 → 2023-12-01 | 40 | 1.82 | 2.55 | 2.22 | 5 | 3 | 1 |
| 2024-01-23 → 2024-01-30 | 8 | 0.59 | 0.54 | 0.37 | 1 | 1 | 0 |
| 2026-01-29 → 2026-02-25 | 28 | 4.37 | 4.39 | 4.81 | 9 | 4 | 3 |

341 days. The report has 17.52 in where NOAA, and the served training record, have 0.00: 36 wet days, 13 storm
days. Note that the Downtown totals over the runs are close to the gauge's (17.92 against 17.52); the error of a
Downtown stand-in is in the day-by-day pattern, not the season sum. Feb 2018 is a scanned report, read by eye
(`data/csd/smr_rain_hand_read.csv`, printed total 0.45 in checks); every other month is a text layer.

## 3. The discharge days the served set learned with half their rain

The served set trains on the raw record (no input rule). On a dead-run day the two-gauge mean is Downtown over 2.

| day | outfalls | MG | Downtown | NOAA Oceanside | report | mean as trained | mean with the report |
|---|---|---|---|---|---|---|---|
| 2018-01-24 | 1 | 0.13 | 0.42 | 0.00 | 0.30 | 0.21 | 0.36 |
| 2018-03-01 | 1 | 0.10 | 0.83 | 0.00 | 0.89 | 0.41 | 0.86 |
| 2019-01-06 | 3 | 38.78 | 1.28 | 0.00 | 1.45 | 0.64 | 1.36 |
| 2019-01-16 | 5 | 25.94 | 1.14 | 0.00 | 1.41 | 0.57 | 1.27 |
| 2019-01-17 | 2 | 0.38 | 0.52 | 0.00 | 0.70 | 0.26 | 0.61 |
| 2020-01-16 | 5 | 11.47 | 1.24 | 0.00 | 1.43 | 0.62 | 1.33 |
| 2023-11-18 | 5 | 3.59 | 0.81 | 0.00 | 1.02 | 0.41 | 0.92 |
| 2026-02-16 | 4 | 37.32 | 1.07 | 0.00 | 1.23 | 0.54 | 1.15 |
| 2026-02-17 | 1 | 0.12 | 0.84 | 0.00 | 0.61 | 0.42 | 0.72 |
| 2026-02-19 | 3 | 48.10 | 0.77 | 0.00 | 0.79 | 0.39 | 0.78 |

Ten of 65 Westside discharge days since 2018, and one of 21 Southeast days (2019-01-16). Seven of the ten are in
the served set's training window (through 2025-10-31): 7 of its 51 Westside discharge days, 14%, learned with
0.2 to 0.6 in where the gauge had 0.3 to 1.5. The three largest in the list (Feb 19 2026, Jan 6 2019, Feb 16
2026; 48, 39 and 37 MG) are mid-sized for the period, whose largest days (Dec 31 2022, 491 MG; Jan 8 2018, 245;
Oct 24 2021, 216) are not in a dead run. The 2026 pair came after training ended, so the served set did not learn
them; they are the days whose live forecasts scored 24% and 1% (`rain_features.py`, the comment above the outage
rule).

## 4. What a stand-in costs on an ordinary day

On the 2,786 alive days since 2018 the two NOAA gauges correlate at r 0.959 and Downtown reads 0.98 of
Oceanside over the period. Day by day it is looser:

| Oceanside day | days | Downtown/Oceanside median | 10th pct | 90th pct | Downtown under half | Downtown over double |
|---|---|---|---|---|---|---|
| 0.1–0.5 in | 196 | 0.95 | 0.53 | 1.70 | 13 | 8 |
| 0.5–1.0 in | 64 | 0.92 | 0.61 | 1.41 | 1 | 1 |
| 1.0 in and up | 36 | 0.88 | 0.68 | 1.13 | 1 | 0 |

MRMS at the gauge's cell (the v2 fill, Oct 2020 on) correlates at r 0.979 and reads 0.88 of the gauge. Both are
decent stand-ins. The report is not a stand-in.

## 5. The rule and the candidate

`gauge_outage_v3` (`rain_features.GAUGE_OUTAGE_V3`): the same dead runs v1 finds; a dead SF Oceanside day reads
the report's total for that gauge first (`train_v4.fill_from_smr`, from `data/raw/sfpuc_osp_daily.csv`), MRMS at
the cell second, Downtown last. Opt-in, like v2; the served set and the live page are untouched. On the whole
record the rule fills 766 Oceanside days from the report (the dead runs plus NOAA's ordinary gaps), 66 from MRMS
and 5 from Downtown, against v1's 771 from Downtown.

The candidate is the served design refit under the rule, the way the MRMS-fill candidates were (`train_terms.py
--fill smrfill`): the same nine terms, the same C, the 2011 record, three linger-table variants, named
`iconsmr-t9wind3h-{nosplit-lt1,osplit-lt2,osplit-lt2more}-bflags`. The S1 part `icon_seamless_smrfill` ("ICON,
dead gauges from SFPUC's own reports") carries the rule in the lineup.

The term lab's nested grade under the fill: T2 skill 0.637 against the live 0.633, T1-holdout 0.762 against
0.747, both "no clear difference". Re-scoring the post-training window under the rule moved 14 to 16 zone-days
by 0.05 or more.

### Stage scores

`stages_build.py --set iconsmr-t9wind3h-osplit-lt2more-bflags --root candidates --write`, paired against the
served set on the same unit-days (`scores.json` → `paired.vs_served`; the served set rebuilt first on this code,
which reproduced its committed scores to floating-point noise). Δ Brier ×1000, candidate − served, negative is
better, 90% interval in brackets. T2 is the nine cross-validated seasons (Oct 2016 – Jun 2025), T1-holdout
Jul 2023 – Oct 2025, T1 the post-training window Nov 2025 – Aug 2026.

| what | T2, nine seasons | T1-holdout | T1, post-training |
|---|---|---|---|
| S2 with the rain known, pooled | −0.08 [−0.23, +0.03] | −0.25 [−0.67, +0.02] | +0.09 [−0.06, +0.24] |
| S2 with the rain known, Westside | **−0.37** [−0.73, −0.09] | **−0.64** [−1.31, −0.13] | +0.38 [−0.14, +0.90] |
| S2 one day ahead, pooled | **−0.24** [−0.49, −0.02] | **−0.20** [−0.37, −0.05] | +0.00 [−0.10, +0.09] |
| Public number one day ahead, pooled | **−0.55** [−0.90, −0.21] | **−0.60** [−1.01, −0.23] | +0.06 [−0.20, +0.31] |
| Public number one day ahead, Ocean Beach | −0.94 [−2.10, +0.22] | **−1.33** [−2.51, −0.36] | −0.22 [−0.70, +0.29] |
| Public number one day ahead, Baker & China | **−0.51** [−0.88, −0.16] | **−0.66** [−1.11, −0.22] | +0.16 [−0.38, +0.79] |
| Public number one day ahead, East | **−0.54** [−0.98, −0.16] | −0.23 [−0.60, +0.10] | **+0.34** [+0.06, +0.67] worse |
| Public number with the rain known, pooled | **−0.22** [−0.45, −0.02] | −0.46 [−1.11, +0.05] | +0.08 [−0.13, +0.35] |

Bold: the interval excludes zero. Reading it:

- **Where the fill touches the record, it helps, and the gain is where it should be.** The Westside overflow
  model with the rain known is clearly better on both development windows, and the public number one day ahead
  is clearly better pooled and at Ocean Beach and Baker & China, the beaches the Westside model feeds. Nothing in
  the North Shore or Central changes, as nothing was changed there.
- **The post-training window does not move.** Nov 2025 – Aug 2026 holds one dead run (Feb 2026), MRMS and the
  report agree closely on it (4.81 against 4.39 in), and the window's model was in any case trained before it.
  East is worse one day ahead there (+0.34), the same number the MRMS-fill set showed, from the Southeast model
  having learned more rain on the shared dead-run days.
- **Nearly the MRMS-fill result, with the gauge instead of radar.** Part B 40 reported −0.64 and −0.67 for the
  public number one day ahead on the same two windows; this set reads −0.55 and −0.60, with the Westside S2 gain
  on the holdout the same (−0.64 both). The difference is in what fills the days: the gauge's own reading back
  to 2018 rather than radar from Oct 2020, which is why this set also moves T2 where the MRMS set could not.

**Protocol §9:** 2 of 5. Criterion 1 (S2 superior on T2, nested) is not met, as for the MRMS fill: pooled S2
with the rain known is −0.08 on T2, inside its interval, because 341 days out of ten years is a small lever on a
pooled score. Criteria 2 and 3 are met (non-inferior at +5% on the post-training window, rain known and lead 1;
calibration not worse). Criteria 4 and 5 are the owner's. Serving it also needs `gauge_outage_v3` added to
`rain_features.INPUT_RULES_SERVABLE`, which is a one-line decision with a note that the live page applies v1 to a
run in progress; `promote.py` refuses the set until then. The other two linger-table variants
(`iconsmr-t9wind3h-nosplit-lt1-bflags`, `-osplit-lt2-bflags`) are built and scored beside it.

## 6. Risks and limits

- **One source for the truth.** The report values are SFPUC's own instrument with SFPUC's own QC. There is no
  independent check of a dead-run day, only the consistency with Downtown and MRMS shown above.
- **The live page still falls back to Downtown.** A run in progress has no report yet (they arrive about a month
  after month end), so a model trained under v3 is served under v1 on those days. That is the same skew the
  served set has today, on fewer days, and v3 falls through to exactly v1 when the file has no day. The report
  file should be refreshed with the quarterly CIWQS pull (`smr_rain.py`) so last quarter's outage days are filled
  before the next retrain.
- **Dec 2019 to Mar 2020** may be partly real dryness: Feb 2020 printed 0.00 at every gauge in the city, and the
  rule flags the whole span as one run because Downtown totalled 2.47 in across its ends. The fill is still the
  gauge's own reading on every day, so nothing is invented, but the run count overstates the outage.
- **2018-10-05** reads 1.02 in in the report with 0.00 at Downtown, 0.00 at NOAA Oceanside and no note. Left as
  printed; one day.
- **The rest of the SFPUC gauges are not used.** Sea Cliff, NPF, SEP and GFS were parsed for Oct 2025 – Aug 2026
  (`SFPUC_GAUGES_PLAN.md` §8) and not taken further: a basin's own gauge is already predicted by the NOAA pair at
  r 0.96 to 0.98, a constant ratio is absorbed by the per-basin models, and nothing can serve them live. AQPI
  tracked them worse than the NOAA gauges do (r 0.85 to 0.89, one wet day in six missed) in its first season.
- **Only the Oceanside gauge is filled.** The record's four other dead runs (37 days) are Downtown's, and the
  report has no Downtown column; v3 leaves them to MRMS and Oceanside as before. Every Oceanside run in the
  training record (2016 on) is after Jan 2018 and is covered. The older 2011–2015 rain file, read only by the
  older-reports training path, has its own Oceanside outages in scanned reports; not done.

## 7. Files

| file | what |
|---|---|
| `src/collectors/csd_ciwqs/smr_rain.py` | reads the Westside summary pages → `data/raw/sfpuc_osp_daily.csv` (date, inches, source file, page, attachment id, method) |
| `data/csd/smr_rain_hand_read.csv` | the scanned months read by eye, with the page cited |
| `src/models/osp_fill_report.py` | every table above |
| `src/models/rain_features.py`, `train_v4.py`, `stages_entries.py`, `stages_build.py`, `train_terms.py`, `shared/lineup.py` | the rule, its fill, its stage-build inputs, its set names |
| `tests/test_gauge_outage_v3.py` | the file is the gauge's record; the rule fills from it first; the lineup names it |
| `data/models/candidates/iconsmr-*` and `data/models/stages/iconsmr-*` | the candidate and its scores |
