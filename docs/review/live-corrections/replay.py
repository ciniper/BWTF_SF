"""Offline comparison. Count a zone at most once per Pacific date."""
import csv
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / "features/forecast/src"
sys.path[:0] = map(str, (ROOT, SRC / "models", SRC / "collectors"))
import beachwatch
import truth
from features.forecast.live_policy import zone_starts
from shared.clock import PACIFIC
from shared.cso_mapping import DOGPATCH_CSO
from shared.zones import ZONES, ZONE_OF_STATION

DAY = timedelta(days=1)


def read(name):
    with (HERE / name).open() as f:
        return list(csv.DictReader(f))


def watcher():
    active, cleared, transitions = defaultdict(set), {}, defaultdict(set)
    gaps = {}
    for row in read("transitions.csv"):
        t = datetime.fromisoformat(row["utc"])
        d = t.astimezone(PACIFIC).date()
        sid = row["station_id"]
        z = ZONE_OF_STATION[sid]
        if row["change"] == "off":
            active[z].remove(sid)
            if not active[z]:
                cleared[z] = t
        else:
            assert sid not in active[z]
            if not active[z]:
                gaps.setdefault((z, d), t - cleared[z] if z in cleared else None)
            active[z].add(sid)
            transitions[d].add(sid)

    history = []
    daily = read("daily.csv")
    assert not daily[0]["flagged"] and not daily[0]["final"]
    for i, row in enumerate(daily):
        assert int(row["stations"]) == len(ZONE_OF_STATION)
        assert date.fromisoformat(row["day"]) == date.fromisoformat(daily[0]["day"]) + i * DAY
        for sid in ZONE_OF_STATION:
            final = sid in row["final"].split()
            code = DOGPATCH_CSO if sid == "4613" and row["dogpatch"] == "1" else None
            history.append(dict(day=row["day"], station_id=sid, last_cso=code,
                                status_max="cso" if sid in row["flagged"].split() else "ok",
                                status_last="cso" if final else "ok"))

    def starts(rows):
        return {(ZONE_OF_STATION[s], date.fromisoformat(d))
                for d, ids in zone_starts(transitions, rows).items() for s in ids}

    # Withhold final statuses to reproduce the prior daily-maximum rule.
    baseline = starts([dict(r, status_last=None) for r in history])
    overnight = starts(history)
    any_station = {(ZONE_OF_STATION[s], d) for d, ids in transitions.items() for s in ids}
    print("Watcher: full day | final | 24h | 6h | any zone gap | any station")
    for z in ZONES:
        rules = [baseline, overnight]
        for hours in (24, 6, 0):
            rules.append({k for k, gap in gaps.items() if gap is None or gap >= timedelta(hours=hours)})
        rules.append(any_station)
        print(z, *[sum(zone == z for zone, d in rule) for rule in rules])
        for key in sorted(any_station - baseline):
            if key[0] == z:
                print(" ", key[1], gaps.get(key, "zone still flagged"), "overnight" if key in overnight else "")


# A score need not change on every eligible day (zero decay,
# rounding, or another group setting the zone maximum).
def windows(starts):
    return {d + i * DAY for d in starts for i in range(8)
            if d + i * DAY <= date(2026, 2, 28)}


def stamp(day, value):
    return datetime.fromisoformat(f"{day}T{value}").replace(tzinfo=PACIFIC).timestamp()


def archive():
    # Reopening day remains posted in the existing replay. For the alternative
    # assume it ended clear unless another advisory extended beyond that date.
    full, final, filings = defaultdict(set), defaultdict(set), defaultdict(set)
    openings, closings = defaultdict(list), defaultdict(list)
    for r in beachwatch.load_advisories().itertuples():
        if r.cause_class != "cso" or r.duration_days > beachwatch.MAX_DURATION_DAYS:
            continue
        start, end = r.posted_on.date(), r.reopened_on.date()
        filings[r.zone, start].add(r.station)
        openings[r.zone, start].append(r.posted_time)
        closings[r.zone, end].append(r.reopened_time)
        for i in range((end - start).days + 1):
            d = start + i * DAY
            full[r.zone, d].add(r.station)
            if d < end:
                final[r.zone, d].add(r.station)

    ledger = truth.zone_overflow("geo_v1")
    known = {(r.zone, r.date.date()): bool(r.y) for r in ledger.itertuples() if r.known}
    print("Archive: full day | final proxy | station proxy | added dates with filed starts D, D or D-1 / total")
    for zone in ZONES:
        candidates = {d for (z, d) in filings if z == zone and date(2018, 1, 1) <= d <= date(2026, 2, 28)
                      and (z, d) in known and (z, d-DAY) in known}
        base = {d for d in candidates if not full[zone, d-DAY]}
        proxy = {d for d in candidates if not final[zone, d-DAY]}
        station = {d for d in candidates if filings[zone, d] - final[zone, d-DAY]}
        assert base <= proxy <= station
        print(zone, len(base), len(proxy), len(station))
        for label, days in (("base", base), ("extra final", proxy-base), ("extra station", station-proxy)):
            same = sum(known[zone, d] for d in days)
            nearby = sum(known[zone, d] or known[zone, d-DAY] for d in days)
            print(" ", label, same, nearby, "/", len(days))
        print("extra dates in a correction window", len(windows(proxy) - windows(base)))
        guarded = set()
        for d in sorted(proxy-base):
            previous = closings[zone, d-DAY]
            # Only the additional dates need time data for this sensitivity check.
            gap = min(stamp(d, t) for t in openings[zone, d]) - max(stamp(d-DAY, t) for t in previous)
            if gap >= 6 * 3600:
                guarded.add(d)
            print(" ", d, timedelta(seconds=gap), "same day" if known[zone, d] else
                  "previous day" if known[zone, d-DAY] else "neither")
        print("overnight plus 6h", len(base | guarded), "extra window days",
              len(windows(base | guarded) - windows(base)))


if __name__ == "__main__":
    watcher()
    archive()
