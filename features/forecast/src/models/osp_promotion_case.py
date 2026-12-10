#!/usr/bin/env python3
"""The per-zone shadow-run Δ report for the Oceanside-fill candidate (protocol §9 criterion 4; OSP_FILL.md §8):
what the public number would have said, zone by zone and day by day, had iconsmr-t9wind3h-osplit-lt2more-bflags
served instead of icon-t9wind3h-osplit-lt2more-bflags, on every day the stages build scored both.

    venv/bin/python features/forecast/src/models/osp_promotion_case.py [--rows PATH] [--candidate NAME]

The served set's rows come from its committed data/models/stages/<set>/rows.csv.gz. A GEO_V1 candidate's rows are
not committed (stages_build writes rows for the served set and stage candidates only), so the candidate is built
in-process (stages_build.build, about five minutes) unless --rows names a CSV saved from an earlier run
(stages_build.rows_frame). Scores with a confidence interval are read from the candidate's committed scores.json
(paired/vs_served and promotion); everything else is counted from the two row tables. Prints Markdown.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parents[3]):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import candidates as C  # noqa: E402

STAGES = C.SERVE_DIR / "stages"
CANDIDATE = "iconsmr-t9wind3h-osplit-lt2more-bflags"
EDGES = (0.205, 0.505, 0.805)                       # protocol §5: Low | Medium | High | Extreme
LEVELS = ("Low", "Medium", "High", "Extreme")
WINDOW = {"T2": "nine seasons", "T1-holdout": "holdout", "T1": "post-training"}
ZONE = {"pooled": "all zones", "ocean": "Ocean Beach", "baker_china": "Baker & China", "north": "North", "east": "East"}
ENTRY = {"L1": "one day ahead", "rain": "rain known"}
DEAD_RUN_DISCHARGE_DAYS = ["2018-01-24", "2018-03-01", "2019-01-06", "2019-01-16", "2019-01-17", "2020-01-16",
                           "2023-11-18", "2026-02-16", "2026-02-17", "2026-02-19"]   # OSP_FILL.md §3


def md(df: pd.DataFrame) -> str:
    """Floats to two places, signed in a Δ column; dates to ISO days."""
    signed = {c for c in df.columns if "Δ" in str(c) or str(c).startswith("from ")}
    def cell(v, c):
        if isinstance(v, float):
            return "" if np.isnan(v) else (f"{v:+.2f}" if c in signed else f"{v:.2f}")
        if isinstance(v, pd.Timestamp):
            return str(v.date())
        return str(v)
    head = "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns)
    return head + "\n" + "\n".join("| " + " | ".join(cell(v, c) for v, c in zip(row, df.columns)) + " |" for row in df.itertuples(index=False))


def level(p) -> np.ndarray:
    return np.searchsorted(EDGES, p, side="right")


def out_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """The public number's scored zone-days: stage OUT, rain known and one day ahead, the three scored windows,
    nothing excluded, outcome known."""
    o = rows[(rows.stage == "out") & rows.entry.isin(["rain", "L1"]) & rows.tier.isin(list(WINDOW))]
    o = o[o.excl.isna() & o.y.notna()]
    return o[["date", "unit", "entry", "tier", "p", "y"]].assign(date=lambda t: pd.to_datetime(t.date))


def candidate_rows(name: str, path: Path | None) -> pd.DataFrame:
    if path is not None:
        return pd.read_csv(path, low_memory=False, keep_default_na=False, na_values=[""])
    import stages_build as SB  # noqa: PLC0415
    print(f"<!-- building {name} in-process (stages_build.build): a few minutes -->", file=sys.stderr)
    return SB.rows_frame(SB.build(name, "candidates").rows)


def join(served: str, name: str, path: Path | None) -> pd.DataFrame:
    a = out_rows(pd.read_csv(STAGES / served / "rows.csv.gz", low_memory=False, keep_default_na=False, na_values=[""]))
    b = out_rows(candidate_rows(name, path)).drop(columns="y")
    m = a.merge(b, on=["date", "unit", "entry", "tier"], suffixes=("_srv", "_cnd"))
    if len(m) != len(a) or len(m) != len(b) + 0:
        print(f"<!-- joined {len(m)} of served {len(a)}, candidate {len(b)} -->", file=sys.stderr)
    m["bs_srv"], m["bs_cnd"] = (m.p_srv - m.y) ** 2, (m.p_cnd - m.y) ** 2
    m["lv_srv"], m["lv_cnd"] = level(m.p_srv), level(m.p_cnd)
    m["moved"] = m.lv_cnd != m.lv_srv
    m["toward"] = (m.p_cnd - m.y).abs() < (m.p_srv - m.y).abs() - 1e-9
    return m


def sel(m: pd.DataFrame, entry: str, window: str, zone: str) -> pd.DataFrame:
    g = m[(m.entry == entry) & (m.tier == window)]
    return g if zone == "pooled" else g[g.unit == zone]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidate", default=CANDIDATE)
    ap.add_argument("--rows", type=Path, help="the candidate's rows as stages_build.rows_frame saved them (skips the build)")
    a = ap.parse_args(argv)
    served = C.served_info()["name"]
    sc = json.loads((STAGES / a.candidate / "scores.json").read_text())
    vs = sc["paired"]["vs_served"]
    if vs["served"] != served:
        raise SystemExit(f"{a.candidate}'s scores were paired with {vs['served']}, not the served {served}: rebuild it")
    m = join(served, a.candidate, a.rows)

    print(f"# {a.candidate} against the served {served}: the public number, zone by zone\n")
    print(f"Zone-days both sets scored (stage OUT, nothing excluded, outcome known): {len(m):,}. One day ahead is scored "
          f"where an archived forecast exists ({m[m.entry == 'L1'].date.min().date()} →); rain known from "
          f"{m[m.entry == 'rain'].date.min().date()}. Risk levels at the page's edges (protocol §5): "
          + ", ".join(f"{n} {'<' if i == 0 else '≥'} {EDGES[max(i - 1, 0)]:.3f}" for i, n in enumerate(LEVELS)) + ".\n")

    print("## Protocol §9, as the stages build states it\n")
    for c in sc["promotion"]["criteria"]:
        print(f"{c['n']}. **{c['status']}** — {c['criterion']}")
    print(f"\n{sc['promotion']['summary']}.\n")

    print("## 1. Per zone and window: the score, and what moved on the page\n")
    print("Δ Brier ×1000 is candidate − served with the build's 90% interval (negative = better); a level move is a day "
          "whose risk level would have read differently. Toward = the move was in the outcome's direction.\n")
    for e in ("L1", "rain"):
        rows = []
        for w in WINDOW:
            for z in ZONE:
                g = sel(m, e, w, z)
                if not len(g):
                    continue
                c = vs["out"][z][e][w]
                mv = g[g.moved]
                rows.append({"entry": ENTRY[e], "window": WINDOW[w], "zone": ZONE[z], "days": len(g), "discharge days": int(g.y.sum()),
                             "Δ Brier ×1000": c["delta"] * 1000, "90% CI": f"[{c['lo'] * 1000:+.2f}, {c['hi'] * 1000:+.2f}]",
                             "verdict": c["verdict"], "level moves": len(mv), "toward": int(mv.toward.sum()),
                             "down on a quiet day": int(((mv.lv_cnd < mv.lv_srv) & (mv.y == 0)).sum()),
                             "up on a quiet day": int(((mv.lv_cnd > mv.lv_srv) & (mv.y == 0)).sum()),
                             "down on a discharge day": int(((mv.lv_cnd < mv.lv_srv) & (mv.y == 1)).sum()),
                             "up on a discharge day": int(((mv.lv_cnd > mv.lv_srv) & (mv.y == 1)).sum())})
        print(f"### {ENTRY[e].capitalize()}\n")
        print(md(pd.DataFrame(rows)), "\n")

    print("## 2. Where the score moves: quiet days and discharge days\n")
    print("Each window's Δ split by outcome (the two parts sum to the total). Mean p is the average probability the page "
          "would have shown.\n")
    rows = []
    for e in ("L1", "rain"):
        for w in WINDOW:
            for z in ("pooled", "ocean"):
                g = sel(m, e, w, z)
                d = g.bs_cnd - g.bs_srv
                rows.append({"entry": ENTRY[e], "window": WINDOW[w], "zone": ZONE[z], "Δ total": d.sum() / len(g) * 1000,
                             "from quiet days": d[g.y == 0].sum() / len(g) * 1000, "from discharge days": d[g.y == 1].sum() / len(g) * 1000,
                             "quiet days lowered": int(((g.y == 0) & (g.p_cnd < g.p_srv - 0.005)).sum()),
                             "quiet days raised": int(((g.y == 0) & (g.p_cnd > g.p_srv + 0.005)).sum()),
                             "mean p, discharge days (served → candidate)": f"{g[g.y == 1].p_srv.mean():.3f} → {g[g.y == 1].p_cnd.mean():.3f}"})
    print(md(pd.DataFrame(rows)), "\n")

    print("## 3. Discharge days whose level would have moved, one day ahead\n")
    d = m[(m.entry == "L1") & (m.y == 1) & m.moved].sort_values(["date", "unit"])
    print(md(pd.DataFrame({"day": d.date, "zone": d.unit.map(ZONE), "window": d.tier.map(WINDOW), "served": d.p_srv.round(3),
                           "candidate": d.p_cnd.round(3), "level": [f"{LEVELS[i]} → {LEVELS[j]}" for i, j in zip(d.lv_srv, d.lv_cnd)]})), "\n")

    print("## 4. The Oceanside dead-run discharge days (OSP_FILL.md §3), as scored\n")
    print("The candidate was scored with the gauge's own reading on these days; the served set with Downtown standing in "
          "(gauge_outage_v1), which is close. What differs is the weights each learned.\n")
    x = m[m.date.isin(pd.to_datetime(DEAD_RUN_DISCHARGE_DAYS)) & m.unit.isin(["ocean", "baker_china"])].sort_values(["date", "unit", "entry"])
    print(md(pd.DataFrame({"day": x.date, "zone": x.unit.map(ZONE), "entry": x.entry.map(ENTRY), "window": x.tier.map(WINDOW),
                           "discharge": x.y.astype(int), "served": x.p_srv.round(3), "candidate": x.p_cnd.round(3)})), "\n")

    print("## 5. The largest moves one day ahead\n")
    g = m[m.entry == "L1"].assign(d=lambda t: t.p_cnd - t.p_srv)
    for title, part in (("Lowered most", g.nsmallest(10, "d")), ("Raised most", g.nlargest(10, "d"))):
        print(f"**{title}**\n")
        print(md(pd.DataFrame({"day": part.date, "zone": part.unit.map(ZONE), "window": part.tier.map(WINDOW), "discharge": part.y.astype(int),
                               "served": part.p_srv.round(3), "candidate": part.p_cnd.round(3)})), "\n")

    print("## 6. East, post-training, one day ahead: the days behind +0.34\n")
    ea = m[(m.entry == "L1") & (m.tier == "T1") & (m.unit == "east")].assign(dbs=lambda t: t.bs_cnd - t.bs_srv)
    top = ea.nlargest(5, "dbs")
    print(f"{len(ea)} days; Δ {ea.dbs.mean() * 1000:+.2f}, of which the five days below contribute {top.dbs.sum() / len(ea) * 1000:+.2f}.\n")
    print(md(pd.DataFrame({"day": top.date, "discharge": top.y.astype(int), "served": top.p_srv.round(3), "candidate": top.p_cnd.round(3)})), "\n")

    print("## 7. Ocean Beach through the Feb 2026 dead run (post-training)\n")
    f = m[(m.unit == "ocean") & (m.date >= "2026-02-13") & (m.date <= "2026-02-22")].sort_values(["date", "entry"])
    print(md(pd.DataFrame({"day": f.date, "entry": f.entry.map(ENTRY), "discharge": f.y.astype(int), "served": f.p_srv.round(3), "candidate": f.p_cnd.round(3)})), "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
