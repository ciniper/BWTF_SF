"""Latest station panels for the public forecast. No prediction inputs or outputs."""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import date, datetime, timedelta

import requests

from shared import sfpuc_live
from shared.clock import PACIFIC, now_utc
from shared.datasf import BEACH_SAMPLES_URL
from shared.standards import STANDARDS
from shared.stations import STATIONS
from shared.zones import ZONES

# A short, shared cache preserves double samples and revisions. The historical
# forecast engine deduplicates by indicator and cannot supply this display.
_LOCK = threading.Lock()
_DATASF = None
_UNTIL = 0.
WINDOW = timedelta(days=30)
REQUIRED = ('ENTERO', 'COLI_FECAL', 'COLI_TOTAL')


def published_rows(today):
    global _DATASF, _UNTIL
    with _LOCK:
        if time.monotonic() >= _UNTIL:
            try:
                response = requests.get(BEACH_SAMPLES_URL, params={
                    "$select": "source,sample_date,analyte,data",
                    "$where": f"sample_date >= '{today - WINDOW}T00:00:00' AND analyte IS NOT NULL",
                    "$limit": 5000, "$order": "sample_date DESC",
                }, timeout=2)
                response.raise_for_status()
                rows = response.json()
                _DATASF = rows if isinstance(rows, list) and len(rows) < 5000 else None
            except (requests.RequestException, ValueError):
                _DATASF = None
            _UNTIL = time.monotonic() + (180 if _DATASF is not None else 30)
        return _DATASF


def _bounds(raw):
    match = re.fullmatch(r'([<>]?)\s*(\d+(?:\.\d+)?)', str(raw).strip())
    if not match:
        return None
    sign, value = match[1], float(match[2])
    if not math.isfinite(value):
        return None
    return (0.0, value, False) if sign == '<' else (value, math.inf, True) if sign == '>' else (value, value, False)


def station_panel(rows):
    """Conservative interval grading; duplicate measurements all participate."""
    cells = {}
    for row in rows:
        bounds = _bounds(row.get('data'))
        if row.get('analyte') in STANDARDS and bounds is not None:
            cells.setdefault(row['analyte'], []).append((row, bounds))
    pending = [code for code in REQUIRED if code not in cells]
    elevated, uncertain = False, False
    for code, values in cells.items():
        limit = STANDARDS[code]['single_sample_max']
        for _, (lo, hi, lo_open) in values:
            if lo > limit or (lo == limit and lo_open):
                elevated = True
            elif hi > limit:
                uncertain = True
            if code == 'COLI_TOTAL' and hi > STANDARDS[code]['single_sample_max_ratio']:
                fecal = [b for _, b in cells.get('COLI_FECAL', [])]
                ratio = STANDARDS[code]['ratio_threshold']
                lower_limit = STANDARDS[code]['single_sample_max_ratio']
                if any((lo > lower_limit or (lo == lower_limit and lo_open)) and f[0] > ratio * hi for f in fecal):
                    elevated = True
                elif not fecal or any(f[1] > ratio * lo for f in fecal):
                    uncertain = True
    state = 'elevated' if elevated else 'partial' if pending or uncertain else 'below_limits'
    return {'state': state, 'pending': pending, 'complete': not pending, 'uncertain': uncertain and not elevated,
            'indicators': {code: [{'raw': r['data'], 'source': 'getcsv' if r.get('early') else 'datasf'}
                                  for r, _ in values] for code, values in cells.items()}}


def build_evidence(datasf, early, beaches, now):
    """Use the latest collection per station, with no cross-date filling."""
    today = now.astimezone(PACIFIC).date()
    state = early.get("state", "unavailable")
    expires = None
    if state == "current":
        try:
            age = now - datetime.fromisoformat(early["checked_at"].replace("Z", "+00:00"))
            if timedelta(0) <= age <= sfpuc_live.MAX_AGE:
                expires = (sfpuc_live.MAX_AGE - age).total_seconds()
            else:
                state = "stale"
        except (AttributeError, KeyError, TypeError, ValueError):
            state = "unavailable"

    def valid_day(value):
        try:
            day = date.fromisoformat(str(value)[:10])
            return str(day) if today - WINDOW <= day <= today else ""
        except ValueError:
            return ""

    published = [r for r in datasf or [] if isinstance(r, dict) and _bounds(r.get("data")) is not None]
    records = sfpuc_live.merge_records(published, early.get("records", []) if state == "current" else [])
    by_station = {}
    for row in records:
        source, day = row.get("source"), valid_day(row.get("sample_date"))
        if source in STATIONS and day and row.get("analyte") in STANDARDS:
            by_station.setdefault(source, {}).setdefault(day, []).append(row)
    feed_dates = {b.get("source"): valid_day(b.get("sample_date_iso")) for b in beaches}
    panels = {}
    for source in STATIONS:
        days = by_station.get(source, {})
        # A known pending collection must not silently revert to an older pass
        # when the collector expires. Never retain a stale getCSV value.
        known = valid_day(early.get("known_dates", {}).get(source))
        latest = max([*days, known, feed_dates.get(source, "")])
        panel = station_panel(days.get(latest, []))
        if not latest:
            panel["state"] = "unavailable"
        if panel["state"] == "partial":
            for day in sorted(days, reverse=True):
                prior = station_panel(days[day])
                if prior["state"] == "elevated":
                    panel["previous_elevated"] = day
                    break
                if prior["state"] == "below_limits":
                    break
        panel.update(source=source, name=STATIONS[source].name, date=latest or None)
        panels[source] = panel
    zones = {}
    for key, zone in ZONES.items():
        stations = [panels[s] for s in zone.source_ids]
        counts = {state: sum(p["state"] == state for p in stations)
                  for state in ("elevated", "below_limits", "partial", "unavailable")}
        zones[key] = {"stations": stations, "counts": counts}
    return {"zones": zones, "state": state, "checked_at": early.get("checked_at"),
            "expires_in": expires, "datasf_available": datasf is not None}


def read(beaches):
    """One independent, display-only read. A failed lab lookup costs no forecast."""
    published = published_rows(now_utc().astimezone(PACIFIC).date())
    early = sfpuc_live.read_evidence_snapshot()
    now = now_utc()
    out = build_evidence(published, early, beaches, now)
    if out["state"] == "current":
        # A sleeping or disconnected tab can discard only the early readings
        # on expiry while keeping the independently published measurements.
        out["published_only"] = build_evidence(published, {**early, "state": "stale"}, beaches, now)
    return out
