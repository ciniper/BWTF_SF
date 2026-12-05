#!/usr/bin/env python3
"""SFPUC's Oceanside plant rain gauge, day by day, from the monthly SMR PDFs → data/raw/sfpuc_osp_daily.csv.

NOAA's "SF Oceanside" cooperative station (USC00047767, data/raw/historical_rain.csv) IS this gauge: SFPUC's
Wastewater Enterprise reports it. The NOAA feed drops it for weeks at a time (rain_features.GAUGE_OUTAGE_RULE finds
the runs: 341 days since 2018), and on a few dozen other days books the rain a day late or short. The monthly
Self-Monitoring Report SFPUC files with the Regional Board prints the same gauge's QC'd daily total on the "Monthly
Wet Weather / Flow Summary - Westside" page (column "OSP Rain Gauge", data tag OSCP03_IO:RAIN_OSP_1.RO01 or
TELOG_RDBMS:OSP.DailyTotal), with a NOTES block naming any day it zeroed or substituted. This reads that column
from every text-layer report (Jan 2018 on; the earlier reports are scans) and merges the hand-read scanned months
from data/csd/smr_rain_hand_read.csv. gauge_outage_v3 (rain_features.GAUGE_OUTAGE_V3) fills a dead NOAA day
from this file before MRMS and the other gauge.

    venv/bin/python features/forecast/src/collectors/csd_ciwqs/smr_rain.py [--archive DIR] [--check]

The archive is the chapter's CIWQS SMR folder (Drive: BWTF_Data_Archive/01_ciwqs_smr_pdfs, by plant and year), or
data/csd/pdf_archive/pdfs/ as archive_pdfs.py fills it (flat); both are gitignored. Needs pdftotext (poppler) on
PATH. --check parses and compares against the committed CSV without writing.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
FORECAST = HERE.parents[2]
OUT_CSV = FORECAST / "data" / "raw" / "sfpuc_osp_daily.csv"
HAND_CSV = FORECAST / "data" / "csd" / "smr_rain_hand_read.csv"
ARCHIVES = [FORECAST / "data" / "01_ciwqs_smr_pdfs", FORECAST / "data" / "csd" / "pdf_archive" / "pdfs"]
FIRST_MONTH = "2018-01"                      # the first text-layer Westside report with the named gauge
DATE = re.compile(r"^\s*(\d{1,2}/\d{1,2}/\d{4})\b")
NUM = re.compile(r"(?<![\d:])(\d+\.\d+|<0\.01)(?![\d:])")
FLOW_PAGE = re.compile(r"Monthly (Flow|Wet Weather) Summary - (Westside|Oceanside)")
CSD_PAGE = re.compile(r"(Westside|Oceanside Basin) CSD Summary")
NOTE = re.compile(r"rain gauge|rainfall|instead of|substitut", re.I)


def pdf_pages(pdf: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(f"pdftotext failed on {pdf.name}: {out.stderr.strip()[:200]}")
    return out.stdout.split("\f")


def first_number(s: str):
    m = NUM.search(s)
    return None if m is None else (0.0 if m[1].startswith("<") else float(m[1]))


def westside_pdfs(archive: Path) -> list[Path]:
    """Every Oceanside-plant PDF from FIRST_MONTH on, whichever layout the archive has."""
    files = [p for p in archive.rglob("OSP_*.pdf") if p.name[4:11] >= FIRST_MONTH]
    return sorted(files, key=lambda p: (p.name[4:11], p.name))


def parse(archive: Path) -> tuple[pd.DataFrame, list[str]]:
    """(rows: date, precip_inches, source_file, page, attachment_id, page_kind; log lines). The flow-summary page's
    value is the record; the CSD page's copy of the same column is kept to cross-check."""
    rows, log = [], []
    for pdf in westside_pdfs(archive):
        month, att = pdf.name[4:11], int(pdf.name.split("_")[3])
        for i, page in enumerate(pdf_pages(pdf), 1):
            head = "\n".join(page.splitlines()[:3])
            kind = "flow" if FLOW_PAGE.search(head) else ("csd" if CSD_PAGE.search(head) else None)
            if kind is None:
                continue
            n = 0
            for line in page.splitlines():
                m = DATE.match(line)
                if not m:
                    continue
                try:
                    d = pd.Timestamp(m[1])
                except ValueError:                       # a header artefact like "1/0/2019" on an annual page
                    continue
                if d.strftime("%Y-%m") != month:         # a row of another month (the annual page, a carried-over line)
                    continue
                v = first_number(line[m.end():])
                if v is not None:
                    rows.append(dict(date=d, precip_inches=v, source_file=pdf.name, page=i, attachment_id=att, page_kind=kind))
                    n += 1
            if kind == "flow":
                notes = [l.strip() for l in page.splitlines() if re.match(r"\s*\d+[a-z]?\.", l) and NOTE.search(l)]
                log.append(f"{month} {pdf.name[:48]} p{i}: {n} days" + (f"  NOTES: {' | '.join(notes)[:240]}" if notes else ""))
    return pd.DataFrame(rows), log


def build(archive: Path) -> tuple[pd.DataFrame, dict]:
    raw, log = parse(archive)
    if raw.empty:
        raise SystemExit(f"no Westside flow-summary pages found under {archive}")
    raw = raw[raw.date >= pd.Timestamp(FIRST_MONTH + "-01")]
    flow = raw[raw.page_kind == "flow"].drop_duplicates("date", keep="last")     # a re-filed month: the later attachment
    csd = raw[raw.page_kind == "csd"].drop_duplicates("date", keep="last").set_index("date").precip_inches
    both = flow.set_index("date").precip_inches.to_frame("flow").join(csd.rename("csd"), how="inner")
    disagree = both[(both.flow - both.csd).abs() > 0.005]
    out = flow[["date", "precip_inches", "source_file", "page", "attachment_id"]].assign(method="text")
    hand = pd.read_csv(HAND_CSV, parse_dates=["date"]) if HAND_CSV.exists() else pd.DataFrame(columns=out.columns)
    hand = hand[~hand.date.isin(out.date)].assign(method="hand")
    out = pd.concat([out, hand[out.columns]], ignore_index=True).sort_values("date").reset_index(drop=True)
    span = pd.date_range(out.date.min(), out.date.max())
    missing = span.difference(out.date)
    info = {"days": len(out), "first": str(out.date.min().date()), "last": str(out.date.max().date()),
            "hand_read_days": int((out.method == "hand").sum()), "missing_days": [str(d.date()) for d in missing][:40],
            "csd_page_disagreements": [(str(d.date()), float(r.flow), float(r.csd)) for d, r in disagree.iterrows()], "log": log}
    return out, info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--archive", type=Path, help="the SMR PDF archive (default: the first of %s that exists)" % [str(a.relative_to(FORECAST)) for a in ARCHIVES])
    ap.add_argument("--check", action="store_true", help="parse and compare with the committed CSV; write nothing")
    a = ap.parse_args(argv)
    archive = a.archive or next((p for p in ARCHIVES if p.exists()), None)
    if archive is None or not archive.exists():
        raise SystemExit("no SMR archive: pass --archive, or copy the Drive folder 01_ciwqs_smr_pdfs under features/forecast/data/")
    out, info = build(archive)
    print(f"{info['days']} gauge-days {info['first']} → {info['last']}, {info['hand_read_days']} hand-read; missing days: {info['missing_days'] or 'none'}")
    if info["csd_page_disagreements"]:
        print("flow page vs CSD page copies differ on:", info["csd_page_disagreements"])
    for line in info["log"]:
        if "NOTES" in line:
            print("  " + line)
    if a.check:
        if OUT_CSV.exists():
            old = pd.read_csv(OUT_CSV, parse_dates=["date"]).set_index("date").precip_inches
            new = out.set_index("date").precip_inches
            diff = (old.reindex(new.index) - new).abs()
            print(f"against {OUT_CSV.name}: {int((diff > 0.005).sum())} days differ, {int(new.index.difference(old.index).size)} new days")
        return 0
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_CSV, index=False, float_format="%.2f")
    print(f"wrote {OUT_CSV.relative_to(FORECAST.parents[1])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
