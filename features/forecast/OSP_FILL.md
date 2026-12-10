# The Oceanside fill: the gauge's own readings through NOAA's dead runs

*Brian, 2026-12-04. Branch `design/sfpuc-osp-fill`. Companion to `SFPUC_GAUGES_PLAN.md` (the survey of SFPUC's
SMR rain tables and why the rest of that plan stops here) and `RAIN_SOURCES.md` (the earlier grading of rain
sources, which introduced the MRMS fill). Every number below is printed by
`venv/bin/python features/forecast/src/models/osp_fill_report.py` from committed files; §7's by
`osp_promotion_case.py`, which also rebuilds the candidate's day rows.*

## What this is

The forecast's rain is the two NOAA gauges, SF Downtown and SF Oceanside. The Westside overflow model (and the
citywide one) is trained on their mean; the North Shore, Central and Southeast models read Downtown alone. The Oceanside station goes quiet for weeks at a time, reporting exactly 0.00
through storms; the record has eight such runs since 2018, 341 days. The served set is trained on the raw record:
through those runs the record says Oceanside had 0.00, and the Westside model is fed the mean of the two gauges, so on Jan 6 2019 (a 39 MG discharge) the model was fed 0.64 in where the mean should have been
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

The served set trains on the raw record (no input rule). On a dead-run day the Westside model's rain, the two-gauge
mean, is Downtown over 2. (The Southeast model reads Downtown alone, so its one discharge day inside a run,
2019-01-16, was trained with its full rain; it is not in this table.)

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

Ten of 65 Westside discharge days since 2018. Seven of the ten are in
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
  East is worse one day ahead there (+0.34), the same number the MRMS-fill set showed. The fill never touches the
  East's rain (its basins read Downtown alone); what differs is that under any input rule Downtown's own four short
  runs (Mar 2020, Oct 2021, Nov 2024, Apr 2026; 37 days, no discharge day) are read from MRMS or the other gauge
  where the raw record the served set trained on has 0.00.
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

## 7. The promotion case: what would have changed on the page

Protocol §9 wants, beyond the scores, a per-zone shadow-run Δ report the owner has seen (criterion 4; P11, never
built for any promotion). `osp_promotion_case.py` is that report for this candidate: on every zone-day the stages
build scored both sets (20,537: the public number, rain known and one day ahead, nothing excluded), the
probability each would have shown, the risk level at the page's fixed edges, and the outcome. One day ahead is
scored where an archived forecast exists, Jan 20 2024 on; rain known from Oct 2016. Merged to main as PR 58
(2026-12-06), the candidate is an option in the Model check's stage builder; nothing served changed.

**Where the five criteria stand** (the build's own statement, `scores.json` → `promotion`): 1 not met (S2 pooled
on the nine seasons is −0.08, interval through 0: the fill touches 7 of 51 Westside training discharge days and
no other basin's rain), 2 met (non-inferior post-training, rain known and one day ahead), 3 met (calibration),
4 is this section, 5 is Chase's. The served set was promoted on 2026-10-07 at the same 2 of 5, with the build's
per-zone paired table standing in for criterion 4 (STAGES_DESIGN.md item 37).

**What the fill changed in the model.** The served Westside model learned seven of its 51 discharge days with
half their rain, so it learned that a Westside discharge can follow a 0.6-inch day. With the gauge's own readings
back, those days read 1.3 to 1.4 inches, and the refit model wants more rain before it raises the number. On the
page that is a lower probability on wet days that did not discharge, and a slightly lower one on days that did:

| one day ahead | days | discharge days | Δ Brier ×1000 (90% CI) | from quiet days | from discharge days | mean p on discharge days |
|---|---|---|---|---|---|---|
| nine seasons, all zones | 1,977 | 77 | −0.55 [−0.90, −0.21] better | −0.64 | +0.09 | 0.681 → 0.675 |
| nine seasons, Ocean Beach | 506 | 15 | −0.94 [−2.10, +0.22] | −1.13 | +0.19 | 0.661 → 0.645 |
| holdout, all zones | 2,463 | 85 | −0.60 [−1.01, −0.23] better | −0.87 | +0.27 | 0.651 → 0.641 |
| holdout, Ocean Beach | 629 | 15 | −1.33 [−2.51, −0.36] better | −2.22 | +0.89 | 0.690 → 0.642 |
| post-training, all zones | 984 | 41 | +0.06 [−0.20, +0.31] | −0.11 | +0.17 | 0.541 → 0.538 |
| post-training, Ocean Beach | 248 | 9 | −0.22 [−0.70, +0.29] | −0.45 | +0.23 | 0.496 → 0.491 |

The gain is all on the quiet days (fewer false alarms); the discharge days cost a little back. Baker & China
moves with Ocean Beach (both fed by the Westside model: −0.51 and −0.66, both clear); North and East barely
move, as their basins read Downtown alone.

**What a reader of the page would have seen differently.** Risk levels, one day ahead, on the two development
windows together (the same 2024–25 days are scored in both, with weights refit two ways): 30 zone-days read a
different level, 16 of them in the outcome's direction. 16 quiet zone-days dropped a level (a false alarm
removed), 5 rose, 9 discharge zone-days dropped a level and none rose. The nine that dropped are the Jan 31 –
Feb 5 2024 storm at Ocean Beach and Baker & China (Extreme → High on Jan 31 at 0.94 → 0.75; High → Medium on
Feb 1, 2 and 5, with the served set itself at 0.51–0.63), one East day at the Medium edge (0.213 → 0.201) and
one North day at the High edge (0.509 → 0.495). Post-training,
four days moved, all toward the outcome. The largest single moves are all Ocean Beach quiet days lowered
(Jan 22 2024: 0.71 → 0.42; Dec 13 2024: 0.52 → 0.31; Mar 29 2024: 0.57 → 0.41).

**The dead-run discharge days themselves barely move at scoring time** (§3's ten days: Ocean Beach Jan 6 2019
0.75 → 0.82, Nov 18 2023 0.24 → 0.28, Feb 2026 within 0.05): both sets are scored with nearly the full rain
(the served set reads Downtown through a dead run under `gauge_outage_v1`), so what differs is only what each
learned. The fill's effect is in the weights, spread over every wet day, not in those ten days' forecasts.

**Two caveats.** (1) The candidate is scored with the gauge's SMR reading through the Feb 2026 run, which the
live page would not have had (it reads Downtown until the report arrives, as `gauge_outage_v1` does; v3 is v1 on
a live day). The difference on those days is at most 0.05 of probability (§7 table 7 of the report), so the
post-training verdicts stand. (2) East one day ahead post-training reads "worse" (+0.34 [+0.06, +0.67]). It is
four quiet days in Nov–Dec 2025 where the East number rose by 0.01–0.02 from an already high 0.3–0.7, and a
discharge day lowered by 0.01; the fill never touches the East's rain, and the East weights differ only because
Downtown's own four short dead runs (37 days, no discharge day) are read from MRMS or the other gauge under any
input rule where the raw record has 0.00. The MRMS-fill set showed the same +0.34.

**Reading.** The candidate is the served design with one input corrected at its source, and it is better where
that input matters and flat elsewhere. The protocol's two confirmatory criteria are met, and criterion 1 fails
for a structural reason (the pooled S2 primary averages the Westside's clear gain, −0.37 and −0.64, over three
basins the fill cannot touch), the same reason the MRMS fill failed it. The cost is one storm (Jan 31 – Feb 5 2024)
whose Ocean Beach and Baker & China days would have read one level lower, all still Medium or above, against
sixteen quiet zone-days that would have read a level lower. Promotion is Chase's call (§9.5): `promote.py iconsmr-t9wind3h-osplit-lt2more-bflags --line 0.25`,
then the goldens, explorers, the fidelity rescore and a deploy, as `promote.py`'s docstring lists.

## 8. Files

| file | what |
|---|---|
| `src/collectors/csd_ciwqs/smr_rain.py` | reads the Westside summary pages → `data/raw/sfpuc_osp_daily.csv` (date, inches, source file, page, attachment id, method) |
| `data/csd/smr_rain_hand_read.csv` | the scanned months read by eye, with the page cited |
| `src/models/osp_fill_report.py` | every table in §1–4 |
| `src/models/osp_promotion_case.py` | §7: the per-zone, day-by-day shadow comparison against the served set (rebuilds the candidate's rows in-process, or reads them with `--rows`) |
| `src/models/rain_features.py`, `train_v4.py`, `stages_entries.py`, `stages_build.py`, `train_terms.py`, `shared/lineup.py` | the rule, its fill, its stage-build inputs, its set names |
| `tests/test_gauge_outage_v3.py` | the file is the gauge's record; the rule fills from it first; the lineup names it |
| `data/models/candidates/iconsmr-*` and `data/models/stages/iconsmr-*` | the candidate and its scores |
