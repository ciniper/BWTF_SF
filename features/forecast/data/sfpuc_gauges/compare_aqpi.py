"""SFPUC's five SMR rain gauges, Oct 2025 – Aug 2026, against AQPI (repo extract) and the NOAA gauges (SFPUC_GAUGES_PLAN.md §8).
Run: venv/bin/python features/forecast/data/sfpuc_gauges/compare_aqpi.py  (needs the SMR archive under data/ and pdftotext).
Parses the text-layer Flow Summary PDFs with pdftotext -layout; writes sfpuc_gauges_2025-26.csv; prints the checks."""
import glob, re, subprocess, sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]          # features/forecast
ARCH = ROOT / "data/01_ciwqs_smr_pdfs"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
MONTHS = [f"{y}-{m:02d}" for y, m in [(2025, 10), (2025, 11), (2025, 12)] + [(2026, m) for m in range(1, 9)]]
DATE = re.compile(r"^\s*(\d{1,2}/\d{1,2}/\d{4})\b")
NUM = re.compile(r"(?<![\d:])(\d+\.\d+|<0\.01)(?![\d:])")


def pages(pdf):
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout.split("\f")


def numbers(line):
    """[(center_col, value)] for every decimal token in a row (times like 6:56 are skipped by the lookarounds)."""
    out = []
    for m in NUM.finditer(line):
        v = 0.0 if m[1].startswith("<") else float(m[1])
        out.append(((m.start() + m.end()) / 2, v))
    return out


def header_anchors(lines, word):
    """Char centers of `word` in the header block (the lines before the first date row)."""
    anchors = []
    for line in lines:
        if DATE.match(line):
            break
        for m in re.finditer(word, line):
            anchors.append((m.start() + m.end()) / 2)
    return anchors


def nearest(nums, col, tol=9):
    best = min(nums, key=lambda t: abs(t[0] - col), default=None)
    return best[1] if best and abs(best[0] - col) <= tol else None


def first_numeric_after_date(page, want_date_prefix=None):
    out = {}
    for line in page.splitlines():
        m = DATE.match(line)
        if not m:
            continue
        rest = line[m.end():]
        n = numbers(rest)
        if n:
            out[pd.Timestamp(m[1])] = n[0][1]
    return out


def westside(month):
    rows, notes = [], []
    fs = [f for f in glob.glob(str(ARCH / f"Oceanside_WPCP_CA0037681/{month[:4]}/OSP_{month}_*.pdf")) if "Flow_Summary" in f or "FLow_Summary" in f]
    if not fs:
        notes.append(f"{month}: no Westside flow summary file"); return rows, notes
    pg = pages(fs[0])
    flow = next((p for p in pg if re.search(r"Monthly (Flow|Wet Weather) Summary - Westside", p)), None)
    csd = next((p for p in pg if "Westside CSD Summary" in p or "Oceanside Basin CSD Summary" in p), None)
    osp_flow = first_numeric_after_date(flow) if flow else {}
    if csd:
        lines = csd.splitlines()
        # the two gauges' header words: "Total" tokens next to "Gauge", and "Intensity" tokens
        inten = header_anchors(lines, r"Intensity")
        hdr = "\n".join(l for l in lines[:14])
        second = "RG12_Legion" if "Legion" in hdr else "RG13_SeaCliff"
        # fall back: the first two numeric tokens of a row are OSP total and intensity; the second gauge's pair
        # sits under the right-hand "Intensity" anchor
        for line in lines:
            m = DATE.match(line)
            if not m:
                continue
            d = pd.Timestamp(m[1]); n = numbers(line[m.end():])
            n = [(c + m.end(), v) for c, v in n]
            if len(n) >= 2:
                rows.append(dict(date=d, gauge="RG10_OSP", total_in=n[0][1], max_in_hr=n[1][1], src="csd"))
            if inten:
                right = max(inten)
                it = nearest(n, right)
                tt = nearest([(c, v) for c, v in n if c < right], right - 12, tol=12) if it is not None else None
                if it is not None and tt is not None:
                    rows.append(dict(date=d, gauge=second, total_in=tt, max_in_hr=it, src="csd"))
        for l in lines:
            if re.search(r"instead of|substitut|in place of", l, re.I):
                notes.append(f"{month} OSP note: {l.strip()[:160]}")
    for d, v in osp_flow.items():
        rows.append(dict(date=d, gauge="RG10_OSP", total_in=v, max_in_hr=None, src="flow"))
    return rows, notes


def bayside(month):
    rows, notes = [], []
    fs = [f for f in glob.glob(str(ARCH / f"Southeast_WPCP_Bayside_CA0037664/{month[:4]}/SEP_{month}_*.pdf")) if "Flow_Summary" in f]
    if not fs:
        notes.append(f"{month}: no Bayside flow summary file"); return rows, notes
    pg = pages(fs[0])
    for title, gauge in (("North Shore Basin CSD", "RG35_NSS"), ("Central Basin #1 CSD", "RG20_SEP1"), ("Central Basin #2 CSD", "RG20_SEP1_b"), ("Southeast Basin CSD", "RG21_GFS")):
        p = next((p for p in pg if title in p), None)
        if p is None:
            notes.append(f"{month}: no page '{title}'"); continue
        for d, v in first_numeric_after_date(p).items():
            rows.append(dict(date=d, gauge=gauge, total_in=v, max_in_hr=None, src="csd"))
        for l in p.splitlines():
            if re.search(r"instead of|substitut|in place of", l, re.I):
                notes.append(f"{month} SEP note: {l.strip()[:160]}")
    summ = next((p for p in pg if re.search(r"Monthly (Flow|Wet Weather) Summary - North Shore", p)), None)
    if summ is not None:
        lines = summ.splitlines()
        a_npf = header_anchors(lines, r"NPF Rain Gauge"); a_sep = header_anchors(lines, r"SEP Rain Gauge")
        for line in lines:
            m = DATE.match(line)
            if not m:
                continue
            n = numbers(line)
            if a_npf: rows.append(dict(date=pd.Timestamp(m[1]), gauge="RG35_NSS", total_in=nearest(n, a_npf[0], 12), max_in_hr=None, src="flow"))
            if a_sep: rows.append(dict(date=pd.Timestamp(m[1]), gauge="RG20_SEP1", total_in=nearest(n, a_sep[0], 12), max_in_hr=None, src="flow"))
    return rows, notes


# ── parse ────────────────────────────────────────────────────────────────────
rows, notes = [], []
for mo in MONTHS:
    for fn in (westside, bayside):
        r, n = fn(mo); rows += r; notes += n
raw = pd.DataFrame(rows)
raw["date"] = pd.to_datetime(raw["date"])

# cross-checks: csd vs flow page for the same gauge-day
chk = raw.pivot_table(index=["date", "gauge"], columns="src", values="total_in", aggfunc="first").reset_index()
both = chk.dropna(subset=["csd", "flow"])
dis = both[(both.csd - both.flow).abs() > 0.005]
print(f"parsed {len(raw)} rows; gauge-days with both pages: {len(both)}, disagreeing: {len(dis)}")
if len(dis): print(dis.head(10).to_string(index=False))
b = raw[raw.gauge == "RG20_SEP1_b"].set_index("date").total_in
a = raw[(raw.gauge == "RG20_SEP1") & (raw.src == "csd")].set_index("date").total_in
print("Central #1 vs #2 SEP column disagreements:", int(((a - b).abs() > 0.005).sum()))
for n in notes: print("NOTE", n)

g = raw[raw.gauge != "RG20_SEP1_b"].sort_values("src", key=lambda c: c.ne("flow")).groupby(["date", "gauge"], as_index=False).agg(total_in=("total_in", "first"), max_in_hr=("max_in_hr", "max"))
wide = g.pivot(index="date", columns="gauge", values="total_in").sort_index()
g.to_csv(OUT / "sfpuc_gauges_2025-26.csv", index=False)
print("\ngauge-days per gauge:", wide.count().to_dict())
print("missing days per gauge inside Oct 1 – Aug 31:", (pd.date_range("2025-10-01", "2026-08-31").size - wide.count()).to_dict())

# ── NOAA and AQPI ────────────────────────────────────────────────────────────
noaa = pd.read_csv(ROOT / "data/raw/historical_rain.csv", parse_dates=["date"]).pivot_table(index="date", columns="rain_station_name", values="precip_inches")
h = pd.read_csv(ROOT / "data/raw/rain_grids/aqpi_hourly.csv.gz", parse_dates=["timestamp_utc"]).set_index("timestamp_utc")
h.index = (h.index - pd.Timedelta(hours=1)).tz_convert("America/Los_Angeles").tz_localize(None)   # hour START, Pacific
day = h.index.normalize()
cnt = h.groupby(day).count(); tot = h.groupby(day).sum(min_count=1)
aq = tot.where(cnt.ge(23))          # a day needs (nearly) all its hours; DST days have 23/25
aq.columns = ["aqpi_" + c for c in aq.columns]

PAIRS = [("RG10_OSP", "aqpi_oceanside_gauge", "exact cell"), ("RG10_OSP", "aqpi_westside", "westside rect"),
         ("RG13_SeaCliff", "aqpi_westside", "westside rect"), ("RG35_NSS", "aqpi_north_shore", "north shore rect"),
         ("RG20_SEP1", "aqpi_central", "central rect"), ("RG20_SEP1", "aqpi_downtown_gauge", "downtown cell"),
         ("RG21_GFS", "aqpi_southeast", "southeast rect"),
         ("RG10_OSP", "SF Oceanside", "NOAA same instrument"), ("RG13_SeaCliff", "SF Oceanside", "NOAA"),
         ("RG35_NSS", "SF Downtown", "NOAA"), ("RG20_SEP1", "SF Downtown", "NOAA"), ("RG21_GFS", "SF Downtown", "NOAA"),
         ("RG13_SeaCliff", "SF Downtown", "NOAA"), ("RG13_SeaCliff", "NOAA avg", "NOAA pair mean"), ("RG35_NSS", "NOAA avg", "NOAA pair mean"),
         ("RG20_SEP1", "NOAA avg", "NOAA pair mean"), ("RG21_GFS", "NOAA avg", "NOAA pair mean"),
         ("SF Downtown", "aqpi_downtown_gauge", "exact cell"), ("SF Oceanside", "aqpi_oceanside_gauge", "exact cell")]
all_ = wide.join(noaa, how="left").join(aq, how="left").loc["2025-10-01":"2026-08-30"]
all_["NOAA avg"] = all_[["SF Downtown", "SF Oceanside"]].mean(axis=1)
dead = (all_.index >= "2026-01-29") & (all_.index <= "2026-02-25")
common = all_[[c for c in all_.columns if c.startswith("aqpi_")] + ["SF Downtown", "SF Oceanside", "RG10_OSP", "RG35_NSS", "RG20_SEP1", "RG21_GFS"]].notna().all(axis=1) & ~dead
print(f"\ncommon day set: {int(common.sum())} days (all AQPI regions present, NOAA Oceanside dead run excluded)")


def score(truth, src):
    x = all_.loc[common, [truth, src]].dropna()
    t, s = x[truth], x[src]
    wet = t >= 0.1
    out = dict(gauge=truth, source=src, days=len(x), ratio=round(s.sum() / t.sum(), 2) if t.sum() else None, r=round(t.corr(s), 2),
               mae_wet=round((s - t)[wet].abs().mean(), 2) if wet.any() else None,
               miss=round(float(((s < 0.05) & wet).sum() / wet.sum()), 2) if wet.any() else None,
               false=round(float(((s >= 0.1) & (t < 0.05)).sum() / max(1, (t < 0.05).sum())), 2))
    for th in (0.1, 0.5, 1.0):
        hit = ((t >= th) & (s >= th)).sum(); mis = ((t >= th) & (s < th)).sum(); fa = ((t < th) & (s >= th)).sum()
        out[f"csi{th}"] = f"{hit / (hit + mis + fa):.2f} ({int((t >= th).sum())})" if (hit + mis + fa) else "-"
    return out


res = pd.DataFrame([dict(score(t, s), where=w) for t, s, w in PAIRS])
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
print("\n=== daily comparison, Oct 2025 – Aug 2026 (ratio = source total / gauge total; csi (n days gauge ≥ threshold)) ===")
print(res.to_string(index=False))

print("\n=== monthly totals (inches) ===")
mo = all_.resample("MS").sum(min_count=1)
cols = ["RG13_SeaCliff", "RG10_OSP", "SF Oceanside", "RG35_NSS", "RG20_SEP1", "RG21_GFS", "SF Downtown",
        "aqpi_oceanside_gauge", "aqpi_westside", "aqpi_north_shore", "aqpi_central", "aqpi_southeast", "aqpi_downtown_gauge"]
print(mo[cols].round(2).to_string())
print("\nseason totals:"); print(mo[cols].sum().round(2).to_string())

print("\n=== SFPUC gauges against each other (season ratio to Downtown NOAA, daily r) ===")
for gname in ["RG13_SeaCliff", "RG10_OSP", "RG35_NSS", "RG20_SEP1", "RG21_GFS"]:
    x = all_[[gname, "SF Downtown"]].dropna()
    print(f"{gname:14s} ratio {x[gname].sum() / x['SF Downtown'].sum():.2f}  r {x[gname].corr(x['SF Downtown']):.3f}  wet days(≥0.1) {int((x[gname] >= 0.1).sum())}")

print("\n=== storm days (any SFPUC gauge ≥ 0.5 in): gauges and AQPI side by side ===")
storm = all_[(all_[["RG13_SeaCliff", "RG10_OSP", "RG35_NSS", "RG20_SEP1", "RG21_GFS"]] >= 0.5).any(axis=1)]
print(storm[["RG13_SeaCliff", "RG10_OSP", "RG35_NSS", "RG20_SEP1", "RG21_GFS", "SF Downtown", "aqpi_oceanside_gauge", "aqpi_westside", "aqpi_north_shore", "aqpi_central", "aqpi_southeast"]].round(2).to_string())
all_.to_csv(OUT / "sfpuc_vs_aqpi_daily.csv")
