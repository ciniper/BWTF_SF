#!/usr/bin/env python3
"""The Oceanside fill, in numbers (OSP_FILL.md): SFPUC's SMR total for the Oceanside gauge (data/raw/sfpuc_osp_daily.csv)
against NOAA's SF Oceanside (the same instrument), the NOAA dead runs and what each fill puts there, the Downtown
stand-in's error by storm size, and the Westside discharge days the served set trained with half their rain (the
Southeast model reads Downtown alone, so its one day inside a run is listed for the record only). Reads committed files only; prints Markdown tables.

    venv/bin/python features/forecast/src/models/osp_fill_report.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parents[3]):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import rain_features as RF  # noqa: E402
import train_v4 as T  # noqa: E402

FORECAST = HERE.parents[1]


def load() -> tuple:
    noaa = pd.read_csv(T.RAW_DIR / "historical_rain.csv", parse_dates=["date"]).pivot_table(index="date", columns="rain_station_name", values="precip_inches")
    smr = pd.read_csv(T.SMR_OSP_CSV, parse_dates=["date"]).set_index("date")
    mrms = pd.read_csv(T.MRMS_DAILY_CSV, parse_dates=["date"]).set_index("date")["oceanside_gauge"]
    x = noaa.join(smr.precip_inches.rename("smr"), how="left").join(mrms.rename("mrms"), how="left").loc["2018-01-01":]
    runs = [r for r in RF.find_gauge_outages(noaa.reset_index()) if r["gauge"] == T.SMR_GAUGE]
    dead = pd.Series(False, index=x.index)
    for r in runs:
        dead.loc[r["start"]:r["end"]] = True
    return x, runs, dead, smr


def md(df: pd.DataFrame, index: bool = True) -> str:
    """A Markdown table without tabulate: floats to two places, dates to ISO days."""
    d = df.reset_index() if index else df.copy()
    if index and d.columns[0] in ("date", "event_date", "index"):
        d = d.rename(columns={d.columns[0]: "day"})
    def cell(v):
        if isinstance(v, float):
            return "" if np.isnan(v) else f"{v:.2f}"
        if isinstance(v, pd.Timestamp):
            return str(v.date())
        return str(v)
    head = "| " + " | ".join(map(str, d.columns)) + " |\n|" + "---|" * len(d.columns)
    return head + "\n" + "\n".join("| " + " | ".join(cell(v) for v in row) + " |" for row in d.itertuples(index=False))


def main() -> int:
    x, runs, dead, smr = load()
    print(f"SMR Oceanside column: {smr.index.min().date()} → {smr.index.max().date()}, {len(smr)} days, "
          f"{int((smr.method == 'hand').sum())} hand-read (scanned months).\n")

    # 1. the same instrument
    both = x.dropna(subset=["smr", T.SMR_GAUGE])
    alive = both[~dead.reindex(both.index)]
    d = (alive.smr - alive[T.SMR_GAUGE])
    print("## 1. The NOAA station is this gauge")
    print(f"Days both report, outside NOAA's dead runs: {len(alive)}. Identical to the cent on {int((d.abs() <= 0.005).sum())} "
          f"({(d.abs() <= 0.005).mean():.1%}); differ by more than 0.05 in on {int((d.abs() > 0.05).sum())}. "
          f"Sums over those days: NOAA {alive[T.SMR_GAUGE].sum():.2f} in, SMR {alive.smr.sum():.2f} in.\n")
    big = alive[d.abs() > 0.05][["SF Downtown", T.SMR_GAUGE, "smr"]].copy()
    big["kind"] = np.where((big.smr == 0) & (big[T.SMR_GAUGE] > 0), "SFPUC zeroed it (NOAA kept it)",
                  np.where((big[T.SMR_GAUGE] == 0) & (big.smr > 0), "NOAA has 0, report has rain",
                  np.where(big.smr > big[T.SMR_GAUGE], "NOAA short", "NOAA high")))
    print("Days differing by more than 0.05 in:\n")
    print(md(big.rename(columns={"SF Downtown": "Downtown", T.SMR_GAUGE: "NOAA Oceanside", "smr": "SMR Oceanside"})), "\n")
    print("Kinds:", big.kind.value_counts().to_dict(), "\n")

    # 2. the dead runs
    rows = []
    for r in runs:
        w = x.loc[r["start"]:r["end"]]
        rows.append({"run": f"{r['start']} → {r['end']}", "days": r["days"], "Downtown (today's fill)": w["SF Downtown"].sum(),
                     "SMR Oceanside": w.smr.sum() if w.smr.notna().any() else np.nan, "MRMS cell": w.mrms.sum() if w.mrms.notna().any() else np.nan,
                     "wet days ≥0.1": int((w.smr >= 0.1).sum()), "storm days ≥0.5": int((w.smr >= 0.5).sum()),
                     "Westside discharge days": 0, "Southeast discharge days": 0})
    ev = pd.read_csv(FORECAST / "data" / "csd" / "sf_csd_events.csv", parse_dates=["event_date"])
    ws_days = ev[ev.facility.str.startswith("Oceanside")].groupby("event_date").agg(outfalls=("outfall_id", "nunique"), volume_MG=("volume_MG", "sum"))
    se_days = ev[ev.basin.str.startswith("Southeast")].groupby("event_date").agg(outfalls=("outfall_id", "nunique"), volume_MG=("volume_MG", "sum"))
    for row, r in zip(rows, runs):
        row["Westside discharge days"] = int(((ws_days.index >= r["start"]) & (ws_days.index <= r["end"])).sum())
        row["Southeast discharge days"] = int(((se_days.index >= r["start"]) & (se_days.index <= r["end"])).sum())
    runs_df = pd.DataFrame(rows)
    print("## 2. NOAA's dead runs since 2018 (inches over the run)\n")
    print(md(runs_df, index=False), "\n")
    print(f"Totals: {runs_df.days.sum()} days; the report has {runs_df['SMR Oceanside'].sum():.2f} in where NOAA has 0.00 and the served "
          f"training record has 0.00; {runs_df['wet days ≥0.1'].sum()} wet days, {runs_df['storm days ≥0.5'].sum()} storm days.\n")

    # 3. the labels inside the runs
    print("## 3. Discharge days the served set trained with half their rain\n")
    print("The served set trains on the raw record (no input rule), so on these days the Westside model's rain, the two-gauge "
          "mean, was half of Downtown. Columns: the mean as trained, the mean with the gauge's own reading back. The Southeast "
          "model reads Downtown alone, so its rows below were trained with their full rain; they are listed for the record.\n")
    for name, days in (("Westside", ws_days), ("Southeast", se_days)):
        inside = days[dead.reindex(days.index).fillna(False).astype(bool)].join(x[["SF Downtown", T.SMR_GAUGE, "smr", "mrms"]])
        inside["mean as trained"] = (inside["SF Downtown"] + inside[T.SMR_GAUGE]) / 2
        inside["mean with SMR"] = (inside["SF Downtown"] + inside.smr) / 2
        print(f"**{name}**: {int((days.index >= '2018-01-01').sum())} discharge days since 2018, {len(inside)} inside a dead run.\n")
        if len(inside):
            print(md(inside.rename(columns={"SF Downtown": "Downtown", T.SMR_GAUGE: "NOAA Oceanside", "smr": "SMR", "mrms": "MRMS"})), "\n")

    # 4. the stand-in's error on ordinary days
    a = x[~dead].dropna(subset=["smr", "SF Downtown"])
    print("## 4. What a Downtown stand-in costs on an ordinary day\n")
    print(f"Alive days 2018 on, both gauges reporting: {len(a)}; daily r {a['SF Downtown'].corr(a.smr):.3f}, Downtown/Oceanside season ratio "
          f"{a['SF Downtown'].sum() / a.smr.sum():.2f}.\n")
    out = []
    for lo, hi in ((0.1, 0.5), (0.5, 1.0), (1.0, 99)):
        w = a[(a.smr >= lo) & (a.smr < hi)]
        rel = w["SF Downtown"] / w.smr
        out.append({"Oceanside day": f"{lo}–{hi if hi < 99 else '…'} in", "days": len(w), "Downtown/Oceanside median": rel.median(),
                    "10th pct": rel.quantile(.1), "90th pct": rel.quantile(.9), "Downtown < half": int((rel < 0.5).sum()), "Downtown > double": int((rel > 2).sum())})
    print(md(pd.DataFrame(out), index=False), "\n")
    m = x[~dead].dropna(subset=["smr", "mrms"])
    print(f"MRMS at the gauge's cell (Oct 2020 on, gauge_outage_v2's fill) on alive days: {len(m)} days, r {m.mrms.corr(m.smr):.3f}, ratio {m.mrms.sum() / m.smr.sum():.2f}.\n")

    # 5. the rule's fills on the whole record
    for rules in (None, ["gauge_outage_v1"], ["gauge_outage_v2"], ["gauge_outage_v3"]):
        _, note = T.rain_series(T.SMR_GAUGE, rules)
        print(f"- `{rules}`: " + ", ".join(f"{k} {v}" for k, v in note.items() if k != "older_rain"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
