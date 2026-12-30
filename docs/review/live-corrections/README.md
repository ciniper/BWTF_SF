# When should Live Corrections V3 restart?

**The draft's overnight rule catches Ocean Beach on December 29.** It also
catches two Baker & China starts and leaves North and East unchanged in the
watcher data. The longer archive exposes a problem with calendar boundaries.
Five of twelve extra starts follow gaps of only one or two minutes at New Year.
Test a minimum clear interval before choosing a rule for production.

## What the watcher recorded

We counted distinct Pacific dates per zone when both scores would be set to
100% and a new seven-day Water Quality correction would begin. Multiple
stations on the same date count once. Earlier contributions still decay.
These counts describe posting transitions. They cannot establish actual flow.

| Zone | Current full day | Draft overnight | 24 hours | 6 hours | Any zone gap | Any station |
|---|---:|---:|---:|---:|---:|---:|
| Ocean Beach | 2 | 3 | 3 | 3 | 4 | 6 |
| Baker & China | 6 | 8 | 7 | 8 | 9 | 9 |
| North Beaches | 3 | 3 | 3 | 3 | 4 | 4 |
| East Beaches | 3 | 3 | 3 | 3 | 3 | 6 |
| **Total** | **14** | **17** | **16** | **17** | **20** | **25** |

- **Full day** requires no CSO flag anywhere in the zone on the prior Pacific date.
  **Overnight** checks its last readings instead. Both require complete station
  coverage and a new logged flag.
- **Elapsed time** runs from the last station clearing to the first returning.
  It can include a gap within one day. The first observed episode follows weeks
  without flags. **Any zone gap** accepts even a brief interruption.
- **Any station** accepts every date with a new station transition, even
  while another station remains flagged. The five extra dates over any zone
  gap were Ocean on Nov 15 and 17 and East on Nov 18, Nov 21 and Dec 29.

| Return in 2026 | Zone-wide clear interval | Decision |
|---|---:|---|
| Nov 15 · Baker & China | 23h 49m | Overnight accepts it. A 24-hour threshold misses by 11 minutes. |
| Nov 18 · Baker & China | 24h 21m | Both accept it. |
| Nov 18 · Ocean | 1h 19m | Only the unrestricted zone gap and station rules accept it. |
| Dec 28 · Baker & China | 1h 32m | Same-day return |
| Dec 28 · North | 5h 05m | Same-day return |
| Dec 29 · Ocean | 35h 16m | Cleared Dec 28 at 08:48. First return Dec 29 at 20:04. |

The watcher covers Sep 27 through Dec 29, 2026, with transitions cut off at
22:06 Pacific on Dec 29. All 94 dates have rows for all 20 stations. This
does not guarantee uninterrupted polling. Durations measure logged changes,
rounded to minutes here. A daily maximum can remain high after a clearance.

## Longer history and discharge records

We used the committed [BeachWatch advisories](../../../features/forecast/data/beachwatch/NOTES.md)
from Jan 2018 through Feb 2026, with prior history for boundary dates.
We excluded advisories longer than 60 days and required known CIWQS coverage
for both the filing date and previous date in that zone. We used the project's
outfall mapping. Watcher transitions and archived advisory filings are
different sources, so we report them separately.

| Zone | Current | Overnight estimate | Overnight plus 6h | Station estimate | Extra overnight starts with nearby discharge | Extra days in window, overnight / plus 6h |
|---|---:|---:|---:|---:|---:|---:|
| Ocean Beach | 36 | 38 | 37 | 43 | 2/2 | 5 / 4 |
| Baker & China | 35 | 38 | 37 | 40 | 3/3 | 6 / 6 |
| North Beaches | 33 | 36 | 35 | 40 | 2/3 | 9 / 8 |
| East Beaches | 44 | 48 | 46 | 70 | 3/4 | 19 / 12 |
| **Total** | **148** | **160** | **155** | **193** | **10/12** | **39 / 30** |

The current replay treats the reopening date as posted through the day.
The overnight estimate assumes a filing closed by the end of its reopening
date. The station estimate applies this check only to the newly filed station.
For the six-hour sensitivity check we kept existing starts and compared the
last reopening time with the first posting time for each of the 12 additions.
All twelve had usable times. Many other filings lack reopening times, so we
cannot reliably reconstruct all intraday returns across this archive.

- **Timing matters.** Of 12 additional overnight starts, two coincide with a
  filed zone discharge start that day, eight match only the day before, and
  two match neither. A nearby start may belong to the preceding episode.
  Repeated dates in one storm are correlated.
- **Year-end records can mimic resets.** On Jan 1, 2023 all four zones
  returned at 00:01 after 23:59 closures. East also returned at 00:00 on
  Jan 1, 2024. These look like administrative splits. Removing those five
  leaves seven additions, six with nearby starts. The other seven gaps range
  from 18h 16m to 24h 02m. Six hours is illustrative. These data cannot
  distinguish it from several other thresholds.
- **East merits separate review.** Of 33 station-only additions over overnight,
  22 are in East, including 14 with same-day discharge starts. Inspect the
  individual outfalls before treating all of these as continuations.
- **Exposure to a rule is different from a score change.** Window counts
  deduplicate overlapping start dates through day seven, clipped at Feb 28.
  A new start can change a score inside an existing window. Decay, rounding
  or another beach group can also leave the displayed score unchanged.

## Reproduce and review

Run `python docs/review/live-corrections/replay.py` from the repository root
with the project dependencies. It uses local files only. [The SQL](extract.sql)
documents the two station-only extracts. The final partial day's summary
does not determine any starts. The script uses the draft's zone logic with
and without final readings and prints dates and gap lengths for inspection.

Before selecting a policy, compare lab outcomes on affected dates, check
whether overlapping corrections should compound, and decide how the UI
should explain multiple contributing dates. The public historical scorecard
still uses its existing full-day approximation. This study does not establish
a gain in predictive accuracy.
