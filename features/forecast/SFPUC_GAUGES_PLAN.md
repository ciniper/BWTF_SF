# SFPUC's own rain gauges: from the SMR PDFs into the model

*Plan, 2026-11-18 (Brian). Companion to TODO.md "Better rain: SFPUC's own gauges from the SMR
PDFs". Nothing here is built yet; this is the survey of the archive and the order of work.*

## 1. Why

The model's rain is one citywide daily number per basin: the mean of the two NOAA gauges
(SF Downtown, SF Oceanside), or one of them where it clearly beats the mean on the holdout
(`train_v4.LOCAL_GAUGE`, `RAIN_SOURCES`, `ADOPT_PR_GAIN`). Every other source tried, ERA5,
AORC, MRMS, AQPI, CoCoRaHS, lost to the gauge pair (`RAIN_SOURCES.md`). But those were
reanalyses and radar, graded against the same two gauges. SFPUC prints the rain it measured
*inside each drainage basin*, next to the discharges it caused, in every monthly report:

| gauge | printed as | where it sits | basin it speaks for |
|---|---|---|---|
| RG10_OSP | OSP Rain Gauge | Oceanside plant, Sloat | Westside (Ocean Beach south) |
| RG13_SeaCliff | Sea Cliff Rain Gauge | Sea Cliff | Westside north (Baker, China, Mile Rock) |
| RG35_NSS | NPF Rain Gauge | North Point facility | North Shore (Aquatic Park, Crissy east) |
| RG20_SEP1 / plant gauge | SEP Rain Gauge | Southeast plant, Islais | Central |
| RG21_GFS | GFS Rain Gauge | Griffith pump station | Southeast (Bayview, Candlestick) |

**Found 2026-12-04: the NOAA "SF Oceanside" station (USC00047767, a cooperative observer) is
the OSP gauge.** Feb 2019: 28 of 28 days identical to the cent. And in Jan 2019, inside a
NOAA dead run (ACIS shows 0.00 all month), the SMR prints 5.19 in at the same gauge against
Downtown's 5.13, with day-to-day differences up to a factor of two. So the NOAA outages are
gaps in the reporting chain, not in the instrument, and the SMR carries the gauge's own
readings through them. The Bayside gauges are not NOAA stations: Feb 2019 totals were NPF
9.88, SEP 8.67, Downtown 7.94, GFS 6.21 in, daily r ≥ 0.985 with Downtown.

Three things we can do with that series, in order of certainty:

1. **A better training record.** Per-basin rain that was actually measured in the basin,
   with peak intensity on the Westside, lined up by SFPUC with its own discharge tables. If
   the local gauge beats the NOAA pair by the adoption margin, Stage 2's rain-to-overflow
   curves get fit on the right rain. The Oceanside NOAA gauge's dead runs before Oct 2020
   (where `gauge_outage_v2` has no MRMS and falls back to Downtown) can be filled with the
   OSP gauge, which is two miles away instead of seven.
2. **Truth for grading.** The T0 record (`forecast_history`, graded by `grade_prospective.py`
   once a season) keeps each day's first snapshot, rain inputs included. The SMR gauges,
   arriving about 30 days after month end, are the only per-basin "what fell" ruler for
   grading the rain link of those forecasts, and for the rain-outage checks. Minor until
   someone grades links rather than headlines.
3. **A live input, indirectly.** There is no live feed of these gauges. Section 5 is about
   what to do with a source we can train on but not serve.

## 2. What is in the archive

`features/forecast/data/01_ciwqs_smr_pdfs/` (Drive copy, 486 PDFs, 512 MB, gitignored as of
this plan). It matches `data/csd/pdf_archive/pdf_manifest.csv` file-for-file by name and size;
the one manifest row it lacks is a `.doc` narrative Drive converted to `.docx`. Survey script
and per-file text dumps are in the session scratchpad; the counts below come from them.

Four table layouts, by plant and era. The month counts are months with that layout present.

| era | months | layout | rain columns | how to read |
|---|---|---|---|---|
| **W1** Westside Jan 2013 – Dec 2017 (+ Feb 2018) | 61 | "Westside Drainage Area – Wet Weather Treatment Summary", one page, scanned, no text layer | one unnamed daily series: Rainfall (in), Maximum Hourly Rainfall (in), Hours of Rainfall; Total and Max rows | OCR or by eye. Same scans the discharge tables were hand-read from (`data/csd/pre2018/transcription/westside_months.csv` has the page number of the discharge page; the rain page is the one before it) |
| **W2** Westside Jan 2018 – Aug 2026 | 103 | text PDF. "Monthly Wet Weather Summary / Monthly Flow Summary – Westside Basins" (daily rows) and "Westside CSD Summary" (daily rows, wide) | Flow summary: `OSP Rain Gauge` total. CSD summary: `OSP Rain Gauge Total` + `OSP Max. Rainfall Intensity (in/hr)`, `Sea Cliff Rain Gauge Total` + `Sea Cliff Max. Rainfall Intensity`. Data-tag row names the Telog tag (`TELOG_RDBMS:OSP.DailyTotal`, `TELOG:RG13_Sea Cliff.Intensity`) | pdfplumber, x-anchored on header cells like `parse_csd.py` already does for the discharge columns of the same page |
| **B1** Bayside Jan 2013 – Sep 2016 | 45 | "Monthly Wet Weather Summary – North Shore, Central and Southeast Basins", text PDF (2016 originals are OCR'd scans with a dirty text layer) | one series, measured at the Southeast plant per the narrative: Rainfall (in), Hours of Rainfall, Maximum Hour (in); plus "Est. Rainfall Collected/Treated" volumes we don't need | pdfplumber; the 2016 months with the dirty layer re-rendered and OCR'd or cross-checked against the Total row |
| **B2** Bayside Oct 2016 – Aug 2026 | 117 | text PDF. Summary page (NPF and SEP gauges, daily) + four CSD pages: North Shore (NPF), Central #1 and #2 (SEP), Southeast (GFS) | daily totals only, three gauges; no intensity column on the Bayside | pdfplumber. Oct 2016 – Sep 2017 exist only as "2023Sep Revision" re-filings with this layout, filed in 2023 (SEP went back and re-issued them); the originals for those months are B1-style and need not be read |

Known wrinkles the parser must handle, all seen in the sample:

- **Substitutions are in footnotes, not headers.** OSP Aug 2026 note 1: `RG12_Legion` used for
  Sea Cliff. SEP Mar 2023 notes 2 and 2b: `RG34` (Palace of Fine Arts) for NPF on 3/21–3/24
  and 3/28–3/31. SEP Jan 2023 and OSP May–Jun 2023 also mention them (survey hit). Parse the
  NOTES block for `instead of|substituted|in place of` with an `RG\d+` and a date range.
- **The SEP gauge changed tags.** `SM1RAIN_GA:930TQ200A.PNT` (plant instrument) through at
  least Jan 2017, `TELOG:RG20_SEP1.Intensity` by Mar 2023. Keep `tag_as_printed`; find the
  switch month and check for a step in the bias against Downtown.
- **Re-filings.** One month in 220 has two attachments with gauge tables (an amendment); the
  2016–17 Bayside months have an original and a 2023 revision. Rule: the latest filing wins
  (highest attachment id, or "Revision"/"Amend" in the name); keep the alternates in a side
  file and report disagreements.
- **Gaps.** SEP Jul–Aug 2019 have no gauge tables in any attachment (dry months, maybe a
  different form). OSP Feb 2018 is a last scan in the W1 layout. Expect a handful more.
- **Day boundary.** SFPUC days are calendar days, Pacific. NOAA Oceanside is a cooperative
  gauge with an observation-time question (TODO.md, Oceanside alignment). The SFPUC series
  may also explain some of the NOAA pair's "missed" storms.
- **Zeros.** A gauge that prints 0.00 through a storm its neighbours saw is dead, not dry.
  Apply the same outage rule as the NOAA gauges before any use.

## 3. Extraction: a `sfpuc_gauges` collector

New module `src/collectors/csd_ciwqs/parse_rain.py` beside `parse_csd.py`, same conventions
(pdfplumber, `group_lines`, header x-anchors), plus a driver `build_sfpuc_gauges.py`.

**Input.** The archive path (Drive layout or the flat `pdf_archive/pdfs/`; resolve through
`pdf_manifest.csv` so provenance is by CIWQS document and attachment id, not filename).

**Per file:** classify each page by its title line (W1/W2/B1/B2 and which sub-page), pull the
daily rows (date, gauge values), the printed TOTAL and MAX rows, the Data Tag row, and the
NOTES block. For W1 and the dirty 2016 B1 pages, render at 300 dpi and OCR (`tesseract`, not
installed yet, `brew install tesseract`; dev-only like pdfplumber). A page passes when the
column sum matches the printed Total within 0.02 in and the printed Max equals the column
max; a failing page goes to `hand_read_rows.csv` with file and page, exactly as the pre-2018
discharge transcription did, and the reporting QC lists it.

**Output.** `data/raw/sfpuc_gauges.csv`, one row per gauge-day:

```
date, gauge, total_in, max_in_hr, hours_rain, tag_as_printed, substituted_from,
facility, document_id, attachment_id, page, layout, method (text|ocr|hand), filed_at
```

`gauge` is the canonical id (`RG10_OSP`, `RG13_SeaCliff`, `RG35_NSS`, `RG20_SEP1`, `RG21_GFS`,
and for the single-series eras `OSP_plant` and `SEP_plant`). `max_in_hr` exists for W1, W2
and B1; `hours_rain` for W1 and B1 only. Plus `sfpuc_gauges_qc.json` (per month: source,
total check, max check, alternates, substitutions) and a coverage grid by gauge and month.

**Checks before anyone trains on it** (`--qc`, printed like `RAIN_SOURCES.md`):

- each gauge against Downtown and Oceanside: monthly bias, daily correlation, storms over
  0.5 in seen by one and not the other, dead runs;
- OSP against Oceanside through the Oceanside outage windows (the fill candidate);
- gauge against gauge within a plant (OSP vs Sea Cliff, NPF vs SEP vs GFS): the spread is
  the thing we are buying, so measure it; by storm direction (south wind) if it is large;
- SEP plant gauge before and after the Telog tag switch;
- the W1/W2 and B1/B2 seams: the first months of the named-gauge era against the last of the
  single-series era.

## 4. Into training

`train_v4.rain_series` is the one place a source is defined; add a branch that reads
`sfpuc_gauges.csv` and the names to `RAIN_SOURCES`. Candidates, cheapest first:

1. **Fill, not replace.** `gauge_outage_v3`: Oceanside's masked runs filled from the SMR's
   OSP column, which is the same gauge's own reading (see section 1), then MRMS, then
   Downtown. Zero modelling risk; it only changes days the record already distrusts, and it
   restores the instrument's actual values rather than a stand-in. The Jan–Feb 2018 run
   needs the two scanned months read; Jan 2019 and later are text. Check whether the
   Dec 2019 – Mar 2020 run is partly real dryness (Feb 2020 printed 0.00 at every gauge).
2. **Local gauge per basin.** `LOCAL_GAUGE` → Westside RG10_OSP, North Shore RG35_NSS,
   Central RG20_SEP1, Southeast RG21_GFS, NOAA behind them where the series is short. Judged
   by the existing adoption rule (PR-AUC +0.01, Brier slack) on the holdout *and* the
   post-training window (`RETRAIN_PLAN.md`, "before promoting a candidate"). The Bayside
   named gauges start Oct 2016, the Westside Jan 2018 with the W1 series behind; the training
   window starts 2016, so coverage is nearly full once W1 is read.
3. **Intensity from the gauge.** On the Westside, `max_in_hr` from the OSP gauge against the
   ERA5-derived `rain_max3h`. If it wins, that is also an argument for the records request
   (section 6), since hourly Telog data is what makes it servable.
4. **Blends.** Mean of basin gauge and NOAA pair, or the leaderboard's `avg3` pattern with the
   basin gauge as the third. Only if 2 is close.

Each candidate goes through `leaderboard.py` and `train_v4.py --rescore`, and nothing is
promoted until section 5 has an answer, because a model trained on a gauge we cannot read
live is a model we cannot serve.

## 5. Into serving: the live problem

The live forecast feeds ICON hourly at one city point, overlays KSFO observations for past
hours, and rebases complete past days on NOAA ACIS (`live_dashboard._daily_frames`). None of
that sees the SFPUC gauges, and the SMRs arrive a month late. Three ways through, to be
chosen on section 4's numbers:

- **A. Proxy gauge.** Fit each SFPUC gauge on inputs we do have live (the two NOAA gauges,
  the MRMS or ICON cell at the gauge's location, wind direction) and serve the fitted value.
  Honest if the fit is tight; the training-vs-serving skew is then measured, not hoped.
  MRMS at the gauge cells already exists for the outage fill (Oct 2020 on); a live MRMS job
  is an open TODO.
- **B. Use them only to calibrate.** Keep NOAA as the served rain but let the SFPUC record
  set the per-basin transfer (how much more it rains at GFS than Downtown in a south-wind
  storm). Smaller gain, no skew.
- **C. Get the feed.** `data/rain_gauges_records_request_draft.md` already asks for the Telog
  export. The parsed SMR series is the evidence for that request: it shows the gauges exist,
  are maintained (substitutions are logged) and matter. A live feed would make A unnecessary.

Whatever is chosen, the seasonal T0 grading could take `sfpuc_gauges.csv` as a second rain
truth beside the NOAA pair, so a "rain fed vs rain fell" split per basin is possible when the
season is graded. A file input, no table.

## 6. Order of work

| step | what | needs | done when |
|---|---|---|---|
| 0 | archive in place, gitignored; decide whether to flatten into `pdf_archive/pdfs/` so `archive_pdfs.py` can top it up each quarter | nothing | `git status` clean of the PDFs |
| 1 | `parse_rain.py` for W2 and B2 (text, 220 months, the five named gauges); footnote parser; QC against printed totals | pdfplumber (dev) | `sfpuc_gauges.csv` Oct 2016 → Aug 2026, every month accounted for or listed as a gap |
| 2 | QC report against NOAA (section 3 checks); first look at basin spread | step 1 | a `SFPUC_GAUGES.md` like `RAIN_SOURCES.md` |
| 3 | B1 (45 text months, one series) and W1 (61 scanned months, OCR + checks, hand fallback) | tesseract (dev) | series back to Jan 2013 both sides |
| 4 | `gauge_outage_v3` fill from RG10_OSP; rescore | steps 1–3 | leaderboard row |
| 5 | local-gauge and intensity candidates; leaderboard; post-training check | step 4 | adopt / reject per basin, written up |
| 6 | serving path per section 5 (proxy gauge, calibration, or feed) | step 5's answer | live_dashboard change, or the records request filed |
| 7 | quarterly recipe: `archive_pdfs.py` then `build_sfpuc_gauges.py --since` | step 1 | one command in the refresh notes |

Steps 1–5 are files and scripts only: no database, no deploy, nothing Chase has to apply.
Step 6 is the first thing that touches production.

## 7. Open questions

- Is the OSP gauge the same instrument across W1 → W2 (plant gauge vs Telog RG10)? The W1
  pages never name it. Check the seam (Dec 2017 vs Jan 2018 bias against Oceanside).
- Westside intensity is "max hourly" in W1 and "max rainfall intensity (in/hr)" in W2. Same
  quantity? W2 may be a 5- or 15-minute rate scaled to in/hr. The records request answers it;
  until then treat them as two columns.
- The 21-gauge network: only five (plus two stand-ins) ever appear in the SMRs. The other
  fourteen exist only in Telog. That is the records request's real prize.
- SEP Jul–Aug 2019 and OSP Feb 2018: find the rain elsewhere in the filing or mark missing.
- 2011–2012 (archive folder `04_pre2018_discharge_records/raw_pdfs/monthly_2011-2012/`): two
  more seasons for the older-reports training path, same W1/B1 readers. Last.

## 8. First check, done 2026-12-04: the five gauges against AQPI and NOAA, Oct 2025 – Aug 2026

Parsed from the text-layer Flow Summary PDFs (`data/sfpuc_gauges/compare_aqpi.py`, outputs beside
it; 3,013 gauge-day rows, the duplicate columns on the CSD and summary pages agree on all but one
day, no month missing). AQPI is the repo's hourly extract (`rain_grids/aqpi_hourly.csv.gz`): the
exact cell for the OSP gauge, basin rectangles as proxies for the other four. Scored on the 239
days every AQPI region has and the NOAA Oceanside dead run (Jan 29 – Feb 25) is out.

| gauge | best AQPI read | ratio | r | wet days missed | NOAA read | ratio | r | wet days missed |
|---|---|---|---|---|---|---|---|---|
| OSP (RG10) | exact cell | 1.21 | 0.89 | 17% | Oceanside (same instrument) | 1.00 | 1.00 | 0 |
| Sea Cliff (RG13) | westside rect | 0.89 | 0.88 | 14% | NOAA pair mean | 0.85 | 0.96 | 3% |
| NPF (RG35) | north shore rect | 1.01 | 0.85 | 15% | Downtown | 0.98 | 0.97 | 0 |
| SEP (RG20) | central rect | 1.16 | 0.89 | 14% | NOAA pair mean | 1.13 | 0.98 | 0 |
| GFS (RG21) | southeast rect | 1.28 | 0.87 | 17% | Downtown | 1.28 | 0.97 | 0 |

Findings:

- **AQPI does not track the SFPUC gauges; the NOAA gauges do, far better.** Mean error on wet
  days 0.24–0.30 in for AQPI against 0.08–0.13 in for NOAA. AQPI's bias wanders by month
  (about 2× in Oct 2025, 1.3–1.5× in Nov, near 1 in Dec–Feb, 0.5–0.9× in Apr 2026), missed the
  Dec 19 storm outright and doubled Oct 13. Its season totals are flat across the city
  (21.7–23.9 in) while the gauges run 16.6 (GFS) to 22.8 (Sea Cliff). Whatever corrects AQPI,
  it is not pulling it onto these gauges.
- **NOAA Oceanside is the OSP gauge.** 318 overlapping days, identical except the Feb 2026
  dead run (SMR 4.39 in, NOAA 0.00) and two 0.01 in rounding days. The dead-run fill stands.
- **The spatial spread is real but mostly a ratio.** Season ratio to Downtown: Sea Cliff 1.13,
  NPF 0.99, OSP 0.97, SEP 0.90, GFS 0.80, with daily r 0.90–0.97. A per-basin model absorbs a
  constant ratio; what is left is a handful of storm days (Dec 22, Dec 25–26, Jan 4) where one
  side of the city got half again what the other did.

What this changes: route A through AQPI is not supported by its first season. A "virtual gauge"
from the NOAA pair is already most of the way there, which also means the live past-days input
is less of a problem than section 5 feared; the unresolved rain error is in the forecast days,
not the observed ones. Still open: whether the raw 250 m, 15-minute AQPI at the exact gauge
cells (Chase's archive folder `06_aqpi_radar_rain`, not on this machine) or Kyle's live feed
behaves better than the hourly region extract, and whether AQPI's calibration settles after its
first season. Next: the Oceanside fill (section 4, item 1) and the two scanned 2018 months.

## 9. Status, 2026-12-04

Steps 0–2 done for the text eras (section 8). Step 4 built: `gauge_outage_v3` and the `iconsmr-*` candidates
(`OSP_FILL.md` has the analysis and the scores). Steps 3, 5, 6 and 7 are not pursued: section 8 showed the NOAA
pair already predicts the basin gauges at r 0.96–0.98, the spread is mostly a constant ratio a per-basin model
absorbs, and AQPI does not reproduce the gauges, so there is no live stand-in to train toward. The quarterly
refresh of the Oceanside file (`smr_rain.py`) is the one recurring task. The Wunderground station network is
noted in TODO.md as the only spatial source that could be both training and live input.
