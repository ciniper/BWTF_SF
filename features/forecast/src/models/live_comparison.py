"""Offline Water Quality comparison. Run from the repo root with --write.

Only the two measured-rain evaluation folds are reconstructed. No promotion,
model writes, database access, simulated advisories or stage archive edits.
One sample outcome per zone-day. Filed starts select days, never predictions.
"""
from collections import defaultdict
import argparse
import json
from pathlib import Path

import pandas as pd

import stages_build as B
import beachwatch
from features.forecast import live_policy, public_engine
from shared import risk_levels
from shared.stations import STATIONS
from shared.zones import ZONE_OF_STATION, ZONES

OUT = Path(__file__).resolve().parents[2] / "data" / "models" / "live_comparison.json"
DAY = pd.Timedelta(days=1)
GROUPS = ("start", "later", "neighbor")
ARMS = ("model", "v2", "v3")


def advisory_days(geo, start, end):
    """BeachWatch approximates posting days, without time-of-day or polling health."""
    active = defaultdict(set)
    for r in beachwatch.load_advisories().itertuples():
        if (r.cause_class != "cso" or r.duration_days > beachwatch.MAX_DURATION_DAYS
                or r.reopened_on < start or r.posted_on > end):
            continue
        sid = STATIONS[r.station].sfpuc_id
        assert ZONE_OF_STATION[sid] == r.zone
        for d in pd.date_range(max(start, r.posted_on), min(end, r.reopened_on)):
            active[d].add(sid)
    posted = {(d, ZONE_OF_STATION[s]) for d, ids in active.items() for s in ids}
    # The archive can establish a blank posting day, not station-by-station uptime.
    starts, flags, observations = defaultdict(list), defaultdict(set), []
    for d, ids in sorted(active.items()):
        for sid in sorted(ids):
            basin = geo.station_basin(sid)
            if basin:
                flags[d].add(basin)
            if d > start and sid not in active.get(d - DAY, set()):
                observations.append({"date": d, "station": sid})
                if (d - DAY, ZONE_OF_STATION[sid]) not in posted:
                    starts[d].append(sid)
    feed = B.S5.observations(geo, observations, era=(start, end), flags=flags, name="beachwatch")
    return posted, starts, feed


def cases(build, posted, starts, end):
    """Disjoint, sampled cases. Never treat missing ledger coverage as no discharge."""
    geo = build.bundle.geo
    events = B.T.ledger_events(geo)
    filed = set(zip(events.date, events.zone))
    carrying = set()
    for e in events.itertuples():
        if not e.start_parsed or not e.duration_known:
            carrying.add((e.date + DAY, e.zone))
        elif e.end > e.date + DAY:
            carrying.update((d, e.zone) for d in pd.date_range(e.date + DAY, e.end, inclusive="left"))
    basins = {z: set(B.T.feeding_basins(geo, z)) for z in ZONES}
    siblings = {z: {s for s in ZONES if s != z and basins[z] & basins[s]} for z in ZONES}
    starts_z = {(d, ZONE_OF_STATION[s]) for d, ids in starts.items() for s in ids}
    labs = B.T.zone_elevated(geo)
    valid = build.rows["out"]
    valid = valid[(valid.date <= end) & (valid.excl == "") & (valid.entry == "rain")]
    matched = valid.rename(columns={"unit": "zone"}).merge(
        labs[labs.hist_known][["date", "zone", "y"]].rename(columns={"y": "elevated"}),
        on=["date", "zone"], validate="1:1")
    for r in matched.itertuples():
        d, z = r.date, r.zone
        window = [(d - k * DAY, z) for k in range(8)]
        if (d, z) in filed:
            group = "start"
        elif filed.intersection(window):
            group = "later"
        elif (not posted.intersection(window) and not carrying.intersection(window)
              and any((dt, other) in starts_z for dt, _ in window for other in siblings[z])):
            group = "neighbor"
        else:
            continue
        yield dict(date=d, zone=z, tier=r.tier, fold=r.fold, group=group, elevated=int(r.elevated))


def replay():
    build = B.build(entries=("rain",), tiers=("T1-holdout", "T1"), steps=("s2", "out"), feeds=["oracle"])
    geo = build.bundle.geo
    lo, hi = B.T.postings_span()
    start = build.rows["out"].date.min()
    end = min(hi, build.rows["out"].date.max())
    if lo > start - 11 * DAY or live_policy.VERSION != "live_v3":
        raise ValueError("Check advisory coverage and correction policy before publishing this replay")
    posted, starts, feed = advisory_days(geo, start - 11 * DAY, end)
    rows = pd.DataFrame(cases(build, posted, starts, end))
    rain = B.E.frames("oracle", ["avg"], input_rules=B.input_rules(build.bundle))["avg"].set_index("date").precip_avg
    for key, part in rows.groupby(["tier", "fold"]):
        spec = build.specs[key]
        s2 = build.rows["s2"]
        fold = s2[(s2.tier == key[0]) & (s2.fold == key[1]) & (s2.entry == "oracle")]
        p = fold.pivot(index="date", columns="unit", values="p")
        v = fold.pivot(index="date", columns="unit", values="v_hat")
        # Do not let a gap or a fold boundary silently borrow the wrong history.
        if not p.index.equals(pd.date_range(p.index.min(), p.index.max())) or part.date.min() < p.index[B.S5.HISTORY_DAYS]:
            raise ValueError("Missing history for paired comparison")
        inputs = B.C.BasinInputs(p, v, rain)
        comp = B.C.compose(geo, spec, inputs)
        terms = public_engine.composition_terms(spec["s4"], comp, p.index.date)
        for (d, group), targets in part.groupby(["date", "group"]):
            # Measure persistence with only previous days' signs. Start-day and
            # neighbor checks also allow signs that appeared on the sample date.
            cutoff = d - DAY if group == "later" else d
            seen = feed[feed.date <= cutoff].copy()
            seen.attrs["flags"] = {dt: bs for dt, bs in feed.attrs["flags"].items() if dt <= cutoff.date()}
            v2 = B.S5.correct(geo, spec, inputs, seen, "basin_swap", days=[d]).r
            onsets = {str(dt.date()): ids for dt, ids in starts.items() if d - 7 * DAY <= dt <= cutoff}
            plain = B.C.payload_blocks(geo, spec["s4"], comp, d)
            v3 = live_policy.public_day({"date": str(d.date()), "plain": plain},
                                        {"enabled": True}, onsets, terms)
            for i, z in targets.zone.items():
                scores = [plain["zones"][z], v2.at[d, z], v3["zones"][z]]
                if group == "neighbor":
                    assert scores[0] == scores[2]
                rows.loc[i, list(ARMS)] = scores
    return build.bundle.name, start, end, rows.sort_values(["date", "zone"])


def summarize(rows):
    if rows.duplicated(["date", "zone"]).any():
        raise ValueError("Repeated sample zone-day")
    if not rows.elevated.isin([0, 1]).all() or not all(rows[a].between(0, 1).all() for a in ARMS):
        raise ValueError("Missing or invalid matched score")
    result = {}
    for group in GROUPS:
        r = rows[rows.group == group]
        y = r.elevated
        item = {"n": len(r), "elevated": int(y.sum()),
                "few_elevations": int(y.sum()) < B.X.POWER_MIN_POSITIVES}
        for arm in ARMS:
            high = r[arm] >= risk_levels.edges()[0]
            item[arm] = {"brier": round(float(((r[arm] - y) ** 2).mean()), 4) if len(r) else None,
                         "over": int((high & (y == 0)).sum()), "under": int((~high & (y == 1)).sum())}
        result[group] = item
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--csv", type=Path, help="Optional paired audit rows")
    args = parser.parse_args()
    model, start, end, rows = replay()
    doc = {"model": model, "policy": live_policy.VERSION, "start": str(start.date()), "end": str(end.date()),
           "threshold": risk_levels.LEVELS[1].lo, "groups": summarize(rows),
           "post": summarize(rows[rows.tier == "T1"])["later"]}
    output = json.dumps(doc, indent=2, allow_nan=False)
    if args.write:
        OUT.write_text(output + "\n")
    if args.csv:
        rows.to_csv(args.csv, index=False)
    print(output)
