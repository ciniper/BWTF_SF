"""Online Postings Timeline (was "Online Postings Timeline" and before that "CSO Event Timeline"; renamed 2026-09-28, the route /cso-history is kept) —
what the public could see, minute by minute, per station.

A public read-only page (no passphrase — it exposes no subscriber data)
showing every posting / CSO event the watcher has detected since real-time
monitoring began: when each station escalated and (post-migration 006) when it
cleared. Data is the alert_log's transition records — source='watcher'
(2-minute thread, the first few days) and source='pg_shadow'/'pg_live'
(1-minute pg_cron path since 2026-08-16), simulated rows excluded.

Privacy: alert_log.results also carries recipient contact info for dispatch
rows. The PostgREST select here pulls ONLY ``results->transitions`` (station
id/name + from/to), so recipient data never even reaches this process, let
alone the response.

Event windows are assembled server-side (testable) from the transition
stream; the page renders them client-side like the other pages.

Since 2026-09-27 each station also carries a samples row: the day each lab
sample was collected (from the Supabase ``samples`` mirror of the city's
dataset) and, for results the production refresh picked up as the city
published them, how long until the result appeared online — the publish lag
the live-corrections rules assume is one day. Backfilled rows show the
collection day only. Together with the flags this makes the page the
"what did the public-facing sources show, and when" view. Each route
handler returns ``(status, content_type, body_bytes)`` — the contract
``app/wsgi.py`` dispatches.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone

from flask import render_template
from requests.exceptions import RequestException

from shared import supabase as sb
from .coverage import build_coverage
from shared.stations import STATIONS
from shared.datasf import BEACH_SAMPLES_URL, DATASET_PAGE_URL
from zoneinfo import ZoneInfo

from shared.alert_log import REALTIME_SOURCES as _SOURCES  # our real-time detections only
_SEVERITY = {"ok": 0, "posted": 1, "cso": 2}
_PAGE_SIZE = 500
# An open window with no clear record and no live roster to consult is shown
# as "ongoing" only while young; older ones are "end not recorded".
_ASSUME_ONGOING_HOURS = 24
_PACIFIC = ZoneInfo("America/Los_Angeles")
_FEED_HISTORY_SINCE = "2026-09-27"   # feed_station_days began (012): a sample date the map already showed that day was there before we watched
_SFPUC_OF_SOURCE = {sid: s.sfpuc_id for sid, s in STATIONS.items()}    # DataSF station id → SFPUC feed id (the timeline's key)
_NAME_OF_SFPUC = {s.sfpuc_id: s.sfpuc_name for s in STATIONS.values()}


def _parse_ts(value) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _pages(table, params):
    """PostgREST may cap responses even when a larger limit is requested."""
    rows = []
    while True:
        batch = sb.select(table, {**params, "offset": str(len(rows)), "limit": str(_PAGE_SIZE)})
        rows.extend(batch)
        if len(batch) < _PAGE_SIZE:
            return rows


def _fetch_event_rows(start, end):
    return _pages("alert_log", {
        "select": "id,created_at,source,event_type,station_ids,station_names,"
                  "transitions:results->transitions",
        "source": f"in.({','.join(_SOURCES)})",
        "simulated": "eq.false",
        "and": f"(created_at.gte.{_iso(start)},created_at.lt.{_iso(end)})",
        "order": "created_at.asc,id.asc",
    })


def _watcher_failures(start, end):
    # Only timestamps, never error messages. Include checks bracketing midnight.
    from features.cso_history.color_history import MAX_CHECK_INTERVAL
    rows = _pages("watcher_errors", {
        "select": "at", "kind": "in.(http,fetch,harvest,issue)",
        "and": f"(at.gte.{_iso(start - MAX_CHECK_INTERVAL)},at.lte.{_iso(end + MAX_CHECK_INTERVAL)})",
        "order": "at.asc,id.asc",
    })
    return [row["at"] for row in rows]


def _coverage_rows(first, last):
    return _pages("feed_station_days", {
        "select": "day,station_id,first_seen_at,last_seen_at,ticks",
        "and": f"(day.gte.{first},day.lte.{last})", "order": "day.asc,station_id.asc",
    })


def _watcher_clock(start, end):
    # A staging copy can contain real daily summaries but have no local watcher.
    mode = sb.select("watcher_config", {"select": "value", "key": "eq.mode"})
    if not mode or mode[0]["value"] not in ("live", "shadow"):
        return None, None
    runtime = sb.select("watcher_runtime", {"select": "last_processed_at", "id": "eq.1"})
    latest = runtime[0]["last_processed_at"] if runtime else None
    try:
        gaps = sb.rpc("bwtf_timeline_cron_gaps", {"p_start": _iso(start), "p_end": _iso(end)})
    except (sb.SupabaseError, RequestException):
        gaps = None
    return latest, gaps


def _fetch_monitoring_since() -> str | None:
    """First real-time log row of any kind (simulated tests count — they prove
    the watch was on), i.e. when continuous detection began."""
    rows = sb.select("alert_log", {
        "select": "created_at",
        "source": f"in.({','.join(_SOURCES)})",
        "order": "created_at.asc",
        "limit": "1",
    })
    return _iso(_parse_ts(rows[0]["created_at"])) if rows else None


def _boundary_status(first, last, now):
    """Only use recorded status at the two edges. Never call the live map."""
    prior = first - timedelta(days=1)
    rows = sb.select("feed_station_days", {
        "select": "station_id,day,status_last,last_seen_at",
        "day": f"in.({prior},{last})",
    })
    opening, roster = {}, {}
    for row in rows:
        sid = row["station_id"]
        if sid not in _NAME_OF_SFPUC:
            continue
        if row["day"] == str(prior):
            if row["status_last"] in ("posted", "cso"):
                opening[sid] = row["status_last"]
        elif last != now.astimezone(_PACIFIC).date() or now - _parse_ts(row["last_seen_at"]) <= timedelta(minutes=15):
            roster[sid] = {"status": row["status_last"], "station_name": _NAME_OF_SFPUC[sid]}
    return opening, roster


def _sample_history(table, start, end, *, days=None):
    # Include arrivals in the window even if collection predates it. Fetch
    # complete station-days for those dates before deciding what is pending.
    fields, order, arrival = {
        "samples": ("station_id,sample_date,exceeds,first_seen_at,source",
                    "sample_date,station_id,analyte,value_raw", "first_seen_at"),
        "feed_sample_dates": ("station_id,sample_date,first_seen_at,approx,status_first,posting_color_first,note",
                              "sample_date,station_id", "first_seen_at"),
        "sfpuc_getcsv_observations": ("source_code,sample_date,analyte,observed_at,value_raw,observation_kind",
                                     "sample_date,source_code,analyte,observed_at", "observed_at"),
    }[table]
    params = {"select": fields, "order": order}
    if days is not None:
        rows = []
        for i in range(0, len(days), 50):
            rows.extend(_pages(table, {**params, "sample_date": f"in.({','.join(days[i:i+50])})"}))
        return rows
    first, stop = start.date(), end.date()
    real_time = "source.eq.refresh," if table == "samples" else ""
    return _pages(table, {**params, "or": (
        f"(and(sample_date.gte.{first},sample_date.lt.{stop}),"
        f"and(sample_date.lt.{first},{real_time}{arrival}.gte.{_iso(start)},{arrival}.lt.{_iso(end)}))")})


def parse_feed_date(text) -> str | None:
    """The feed's sample_date (MM/DD/YY, occasionally MM/DD/YYYY) as ISO, else None."""
    if not text:
        return None
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(str(text).strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def derive_feed_sample_rows(day_rows: list[dict]) -> list[dict]:
    """feed_sample_dates-shaped rows from station-day rows: for each (station,
    sample date) the first day whose last tick showed it, flagged ``approx``."""
    seen: dict[tuple[str, str], dict] = {}
    for r in sorted(day_rows, key=lambda r: str(r.get("day") or "")):
        sd = parse_feed_date(r.get("feed_sample_date"))
        sid = str(r.get("station_id") or "")
        if not sd or not sid or (sid, sd) in seen:
            continue
        seen[(sid, sd)] = {"station_id": sid, "sample_date": sd, "first_seen_at": r.get("first_seen_at"), "approx": True,
                           "status_first": r.get("status_last") or "ok", "posting_color_first": r.get("posting_color")}
    return list(seen.values())


def build_feed_dates(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """{(SFPUC station id, ISO sample date): {seen, seen_day, approx, censored, status, note}}.
    ``seen`` = when SFPUC's map first showed that sample date for the station:
    the tick for rows the watcher recorded (018), noon Pacific of the day for
    rows derived from the station-day table (``approx``) — unless the row
    carries a ``note`` (019: a hand-entered observation), in which case the
    row's time stands and the note travels with it. ``censored``: the map
    already showed the date on the first day we recorded the feed, so all we
    know is "by then"."""
    out: dict[tuple[str, str], dict] = {}
    for r in rows:
        sid = str(r.get("station_id") or "")
        day = str(r.get("sample_date") or "")[:10]
        fs = _parse_ts(r.get("first_seen_at"))
        if sid not in _NAME_OF_SFPUC or len(day) != 10 or fs is None:
            continue
        approx = bool(r.get("approx"))
        note = (r.get("note") or "").strip() or None
        seen_day = fs.astimezone(_PACIFIC).date()
        censored = approx and not note and seen_day.isoformat() <= _FEED_HISTORY_SINCE
        seen = datetime.combine(seen_day, time(12, 0), tzinfo=_PACIFIC) if (approx and not note) else fs
        out[(sid, day)] = {"seen": _iso(seen), "seen_day": seen_day.isoformat(), "approx": approx,
                           "censored": censored, "status": r.get("status_first") or "ok", "note": note}
    return out


def _map_fields(f: dict | None, day: str) -> dict:
    """The map-feed part of a sample-day entry (see build_sample_days)."""
    if not f:
        return {"map_seen": None, "map_lag_days": None, "map_approx": False, "map_censored": False, "map_note": None}
    lag = None if f["censored"] else (date.fromisoformat(f["seen_day"]) - date.fromisoformat(day)).days
    return {"map_seen": f["seen"], "map_lag_days": lag, "map_approx": f["approx"], "map_censored": f["censored"], "map_note": f.get("note")}


def build_sample_days(rows: list[dict], feed: dict | None = None, now: datetime | None = None, getcsv: list[dict] | None = None) -> dict[str, list[dict]]:
    """{SFPUC station id: [{date, elevated, n, source, first_seen, lag_days,
    map_seen, map_lag_days, map_approx, map_censored, lane}]}, one entry per
    station-day. ``elevated`` = any analyte over its limit that day;
    ``first_seen`` = when the mirror first saw the day's results (the earliest
    row); ``lag_days`` = the Pacific day first seen minus the collection day —
    only for days whose rows the production refresh picked up in real time
    (source ``refresh``); a day with any backfilled row has no honest lag and
    shows the collection day alone. ``feed`` (build_feed_dates) adds when
    SFPUC's map first showed the sample date (``map_seen``, ``map_lag_days``);
    a date the map shows that the lab dataset has not published yet becomes a
    ``pending`` entry — result unknown, ``pending_days`` since collection as of
    ``now`` — the "graded and posted online, numbers not yet public" state."""
    feed = feed or {}
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(_PACIFIC).date()
    days: dict[tuple[str, str], dict] = {}
    for r in rows:
        sfpuc = _SFPUC_OF_SOURCE.get(str(r.get("station_id") or ""))
        day = str(r.get("sample_date") or "")[:10]
        if not sfpuc or len(day) != 10:
            continue
        e = days.setdefault((sfpuc, day), {"elevated": False, "first_seen": None, "source": "refresh", "n": 0})
        e["n"] += 1
        e["elevated"] = e["elevated"] or bool(r.get("exceeds"))
        fs = _parse_ts(r.get("first_seen_at"))
        if fs is not None and (e["first_seen"] is None or fs < e["first_seen"]):
            e["first_seen"] = fs
        if r.get("source") != "refresh":
            e["source"] = "backfill"
    out: dict[str, list[dict]] = {}
    for (sfpuc, day), e in sorted(days.items()):
        real = e["source"] == "refresh" and e["first_seen"] is not None
        lag = (e["first_seen"].astimezone(_PACIFIC).date() - datetime.strptime(day, "%Y-%m-%d").date()).days if real else None
        entry = {"date": day, "elevated": e["elevated"], "n": e["n"], "source": e["source"],
                 "first_seen": _iso(e["first_seen"]) if real else None, "lag_days": lag}
        entry.update(_map_fields(feed.get((sfpuc, day)), day))
        out.setdefault(sfpuc, []).append(entry)
    # the map is ahead of the lab dataset: sample dates it shows whose numbers are not published yet
    for (sfpuc, day), f in sorted(feed.items()):
        if (sfpuc, day) in days or day > today.isoformat():
            continue
        entry = {"date": day, "elevated": None, "n": 0, "source": "feed", "first_seen": None, "lag_days": None,
                 "pending": True, "pending_days": (today - date.fromisoformat(day)).days}
        entry.update(_map_fields(f, day))
        out.setdefault(sfpuc, []).append(entry)
    # getCSV can lead BOTH the map and DataSF; retain those sample-days too.
    from shared.sfpuc_live import first_observations
    csv_days = {}
    for (source, day, code), observation in first_observations(getcsv or []).items():
        sid = _SFPUC_OF_SOURCE.get(source)
        if sid and day <= today.isoformat():
            csv_days.setdefault((sid, day), []).append({"code": code, **observation})
    existing = {(sid, e["date"]): e for sid, entries in out.items() for e in entries}
    for (sid, day), indicators in csv_days.items():
        entry = existing.get((sid, day))
        if entry is None:
            entry = {"date": day, "elevated": None, "n": 0, "source": "getcsv", "first_seen": None,
                     "lag_days": None, "pending": True, "pending_days": (today - date.fromisoformat(day)).days}
            entry.update(_map_fields(feed.get((sid, day)), day))
            out.setdefault(sid, []).append(entry)
        first = min(indicators, key=lambda i: _parse_ts(i["at"]))
        entry.update(getcsv_seen=first["at"], getcsv_censored=first["censored"],
                     getcsv_indicators=sorted(indicators, key=lambda i: _parse_ts(i["at"])))
    for entries in out.values():
        entries.sort(key=lambda e: e["date"])
        assign_lanes(entries, now)
    return out


MIN_BAR_LAG_DAYS = 0   # every wait draws a bar, even a day's (Chase, 2026-09-29; it was 2 — a short bar is thinner than the dot in the all-time view, and that is fine)


def assign_lanes(entries: list[dict], now: datetime | None = None) -> int:
    """Give each publish-lag bar a lane so overlapping bars stack instead of
    smearing (a storm week's resamples are all published together). A bar
    spans the collection day to first_seen — or to ``now`` for a pending
    entry (the map shows the sample, the numbers are not out); sorted by
    start, each takes the first lane whose previous bar has ended. Entries
    without a bar (no first_seen and not pending) get lane None. Returns the
    number of lanes used."""
    now_iso = _iso(now) if now else None

    def bar_end(e: dict) -> str | None:
        if e.get("first_seen") and (e.get("lag_days") or 0) >= MIN_BAR_LAG_DAYS:
            return e["first_seen"]
        if e.get("pending") and now_iso and (e.get("pending_days") or 0) >= MIN_BAR_LAG_DAYS:
            return now_iso
        return None

    bars = [(e, end) for e in entries for end in [bar_end(e)] if end]
    for e in entries:
        e["lane"] = None
    lane_end: list[str] = []          # per lane, the ISO end of its last bar
    for e, end in sorted(bars, key=lambda t: (t[0]["date"], t[1])):
        start = e["date"] + "T20:00:00Z"   # ~noon Pacific on the collection day, the same anchor the page draws
        lane = 0
        while lane < len(lane_end) and lane_end[lane] > start:
            lane += 1
        if lane == len(lane_end):
            lane_end.append(end)
        else:
            lane_end[lane] = end
        e["lane"] = lane
    return len(lane_end)


def _median(values: list) -> float | None:
    if not values:
        return None
    s = sorted(values)
    m = len(s) // 2
    return float(s[m]) if len(s) % 2 else (s[m - 1] + s[m]) / 2


def _row_transitions(row: dict) -> list[dict]:
    """Per-station from/to for one log row. pg rows carry them in results;
    watcher rows (a list of dispatch results there) fall back to the row-level
    station arrays with to=event_type and an unknown 'from'."""
    transitions = row.get("transitions")
    if isinstance(transitions, list) and transitions:
        return transitions
    if row.get("event_type") not in ("posted", "cso"):
        return []
    ids = row.get("station_ids") or []
    names = row.get("station_names") or []
    return [{"station_id": sid,
             "station_name": names[i] if i < len(names) else "",
             "from": None, "to": row["event_type"]}
            for i, sid in enumerate(ids)]


def build_station_windows(rows: list[dict], roster: dict[str, dict],
                          now: datetime) -> list[dict]:
    """Fold the transition stream into per-station event windows.

    A window opens on a severity increase and closes on a clear to 'ok';
    intermediate moves (posted→cso, cso→posted) become segments. Duplicate
    detections from the parallel watcher/pg run coalesce (a same-or-lower
    escalation into an open window is a no-op), and a clear with no open
    window (e.g. a simulated event's teardown) is ignored.
    """
    stations: dict[str, dict] = {}

    def entry(sid: str, name: str) -> dict:
        st = stations.setdefault(sid, {"station_id": sid, "station_name": name,
                                       "windows": [], "_open": None})
        if name:
            st["station_name"] = name
        return st

    for row in sorted(rows, key=lambda r: str(r.get("created_at") or "")):
        ts = _parse_ts(row.get("created_at"))
        if ts is None:
            continue
        for t in _row_transitions(row):
            sid = t.get("station_id")
            if not sid:
                continue
            st = entry(sid, t.get("station_name") or "")
            to = t.get("to")
            frm = t.get("from")
            open_win = st["_open"]
            escalation = _SEVERITY.get(to, 0) > _SEVERITY.get(frm or "ok", 0)

            if escalation:
                if open_win is None:
                    st["_open"] = {"start": ts,
                                   "segments": [{"start": ts, "status": to}]}
                elif _SEVERITY.get(to, 0) > _SEVERITY.get(open_win["segments"][-1]["status"], 0):
                    open_win["segments"].append({"start": ts, "status": to})
                # same/lower severity into an open window: parallel-source dup
            elif open_win is not None:
                if to == "ok":
                    open_win["end"] = ts
                    st["windows"].append(open_win)
                    st["_open"] = None
                elif _SEVERITY.get(to, 0) < _SEVERITY.get(open_win["segments"][-1]["status"], 0):
                    open_win["segments"].append({"start": ts, "status": to})
            # clear with no open window: dangling end, ignore

    # Roster stations with no events still get a row (coverage is the story
    # during a clean dry season).
    for sid, info in roster.items():
        entry(sid, info.get("station_name") or "")

    out = []
    for st in stations.values():
        current = roster.get(st["station_id"], {}).get("status")
        windows = []
        for w in st["windows"] + ([st["_open"]] if st["_open"] else []):
            closed = "end" in w
            if closed:
                ongoing, end_recorded = False, True
            elif current in ("posted", "cso"):
                ongoing, end_recorded = True, False
            elif current == "ok":
                ongoing, end_recorded = False, False  # cleared before 006: end unknown
            else:  # no live roster to consult
                age = now - w["start"]
                ongoing = age < timedelta(hours=_ASSUME_ONGOING_HOURS)
                end_recorded = False
            windows.append({
                "start": _iso(w["start"]),
                "end": _iso(w.get("end")),
                "ongoing": ongoing,
                "end_recorded": end_recorded,
                "segments": [{"start": _iso(s["start"]), "status": s["status"]}
                             for s in w["segments"]],
            })
        out.append({"station_id": st["station_id"],
                    "station_name": st["station_name"] or st["station_id"],
                    "current_status": current,
                    "windows": windows})

    # Stations with events first (most recent event on top), then the quiet
    # ones alphabetically. ISO-Z strings sort chronologically.
    eventful = sorted((s for s in out if s["windows"]),
                      key=lambda s: max(w["start"] for w in s["windows"]),
                      reverse=True)
    quiet = sorted((s for s in out if not s["windows"]),
                   key=lambda s: s["station_name"].lower())
    return eventful + quiet


# ─── response helpers (same contract as the forecast routes) ─────────────────

def _html(body: str, status: int = 200):
    return status, "text/html; charset=utf-8", body.encode()


def _json(obj, status: int = 200):
    return status, "application/json", json.dumps(obj, default=str).encode()


# ─── route handlers ──────────────────────────────────────────────────────────

def handle_page(query, body):
    return _html(render_template("cso_history/page.html", datasf_api=BEACH_SAMPLES_URL, datasf_page=DATASET_PAGE_URL))


def _fetch_daily_colors(first_day: date, last_day: date) -> list[dict]:
    rows = []
    page_size = 500
    while True:
        page = sb.select("feed_station_days", {
            "select": "station_id,station_name,day,sample_color,status_last",
            "and": f"(day.gte.{first_day},day.lte.{last_day})",
            "order": "day.asc,station_id.asc",
            "limit": str(page_size),
            "offset": str(len(rows)),
        })
        rows.extend(page)
        if len(page) < page_size:
            return rows


def build_daily_color_tracks(rows: list[dict], days: list[date]) -> list[dict]:
    names = dict(_NAME_OF_SFPUC)
    colors = {}
    for row in rows:
        station_id = row["station_id"]
        names[station_id] = row["station_name"] or names.get(station_id, station_id)
        if row["status_last"] == "ok":
            colors[station_id, row["day"]] = {"W": "gray", "Y": "gray"}.get(row["sample_color"], "green")

    tracks = []
    for station_id, name in sorted(names.items(), key=lambda item: (item[1].casefold(), item[0])):
        runs = []
        for day in days:
            color = colors.get((station_id, day.isoformat()))
            if runs and runs[-1]["color"] == color:
                runs[-1]["end"] = day
                runs[-1]["days"] += 1
            else:
                runs.append({"color": color, "start": day, "end": day, "days": 1})
        tracks.append({"station_id": station_id, "name": name, "runs": runs})
    return tracks


def handle_daily_colors(query, body):
    ranges = (14, 30, 90)
    selected = query.get("days", ["30"])[0]
    count = next((days for days in ranges if str(days) == selected), 30)
    today = datetime.now(_PACIFIC).date()
    end = today
    error = None
    if query.get("start") or query.get("end"):
        try:
            start = date.fromisoformat(query.get("start", [""])[0])
            end = date.fromisoformat(query.get("end", [""])[0])
            if start > end or end > today or (end - start).days >= 366:
                raise ValueError
            count = (end - start).days + 1
        except ValueError:
            error = "Choose dates in order, ending no later than today, with at most 366 days."
            end = today
    days = [end - timedelta(days=offset) for offset in range(count - 1, -1, -1)]
    tracks = []
    unavailable = not sb.is_configured()
    if not unavailable:
        try:
            rows = _fetch_daily_colors(days[0], days[-1])
        except (sb.SupabaseError, RequestException):
            unavailable = True
        else:
            if rows:
                tracks = build_daily_color_tracks(rows, days)
    return _html(render_template("cso_history/daily_colors.html", tracks=tracks, days=days,
                                 count=count, ranges=ranges, unavailable=unavailable, range_error=error,
                                 datasf_api=BEACH_SAMPLES_URL, datasf_page=DATASET_PAGE_URL))


def handle_daily_colors_api(query, body):
    """Read only the saved daily summaries; never poll an upstream source."""
    today = datetime.now(_PACIFIC).date()
    try:
        first = date.fromisoformat(query.get("start", [(today - timedelta(days=13)).isoformat()])[0])
        last = date.fromisoformat(query.get("end", [today.isoformat()])[0])
        if first > last or last > today or (last - first).days >= 366:
            raise ValueError
    except (ValueError, IndexError):
        return _json({"error": "Choose up to 366 days in order, ending no later than today."}, 400)
    if not sb.is_configured():
        return _json({"error": "Daily color history is unavailable in this environment."}, 503)
    try:
        rows = _fetch_daily_colors(first, last)
    except (sb.SupabaseError, RequestException):
        return _json({"error": "Daily color history is temporarily unavailable."}, 503)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return _json({"start": first.isoformat(), "end": last.isoformat(),
                  "tracks": build_daily_color_tracks(rows, days)})


def handle_color_history(query, body):
    from .color_history import payload
    data, status = payload(query)
    return _json(data, status)


def handle_events(query, body):
    now = datetime.now(timezone.utc)
    today = now.astimezone(_PACIFIC).date()
    try:
        first = date.fromisoformat(query.get("start", [str(today - timedelta(days=13))])[0])
        last = date.fromisoformat(query.get("end", [str(today)])[0])
        if first > last or last > today or (last-first).days >= 366:
            raise ValueError
    except (ValueError, IndexError):
        return _json({"error": "Choose up to 366 days in order, ending no later than today."}, 400)
    start = datetime.combine(first, time.min, _PACIFIC)
    end = datetime.combine(last + timedelta(days=1), time.min, _PACIFIC)
    if not sb.is_configured():
        return _json({"generated_at": _iso(now), "monitoring_since": None,
                      "stations": [], "event_count": 0,
                      "note": "event history is unavailable in this environment"})
    notes = []
    tables = ("samples", "feed_sample_dates", "sfpuc_getcsv_observations")
    with ThreadPoolExecutor(max_workers=9) as pool:
        coverage_rows = pool.submit(_coverage_rows, first, last)
        clock = pool.submit(_watcher_clock, start, min(end, now))
        failures = pool.submit(_watcher_failures, start, end)
        events = pool.submit(_fetch_event_rows, start, end)
        edges = pool.submit(_boundary_status, first, last, now)
        since = pool.submit(_fetch_monitoring_since)
        jobs = {t: pool.submit(_sample_history, t, start, end) for t in tables}
        try:
            rows = events.result()
        except (sb.SupabaseError, RequestException):
            rows = []
            notes.append("Posting history is temporarily unavailable.")
        try:
            monitoring_since = since.result()
        except (sb.SupabaseError, RequestException):
            monitoring_since = None
        try:
            opening, roster = edges.result()
        except (sb.SupabaseError, RequestException):
            opening, roster = {}, {}
            notes.append("Station status at the range boundaries is unavailable.")
        posting_note = " ".join(notes) or None
        try:
            watcher_failures = failures.result()
        except (sb.SupabaseError, RequestException):
            watcher_failures = None  # No transition inference without error history.
        try:
            runtime, cron = clock.result()
        except (sb.SupabaseError, RequestException):
            runtime, cron = None, None
        try:
            coverage = build_coverage(first, last, now, _NAME_OF_SFPUC,
                                      coverage_rows.result(), watcher_failures, runtime, cron)
        except (sb.SupabaseError, RequestException):
            coverage = None
        notes = []
        history = {}
        for table, job in jobs.items():
            try:
                history[table] = job.result()
            except (sb.SupabaseError, RequestException):
                notes.append(f"{table} history is temporarily unavailable.")
        # Only look up earlier sample dates with an actual arrival in this range.
        older = sorted({r["sample_date"] for batch in history.values() for r in batch
                        if r["sample_date"] < str(first)})
        if older:
            extra = {t: pool.submit(_sample_history, t, start, end, days=older) for t in history}
            for table, job in extra.items():
                try:
                    history[table] = [r for r in history[table] if r["sample_date"] >= str(first)] + job.result()
                except (sb.SupabaseError, RequestException):
                    history.pop(table)
                    notes.append(f"{table} history is incomplete.")

    if opening:
        rows.insert(0, {"created_at": _iso(start), "transitions": [
            {"station_id": sid, "station_name": _NAME_OF_SFPUC[sid], "from": "ok", "to": status}
            for sid, status in opening.items()]})
    stations = build_station_windows(rows, roster, min(now, end))
    for station in stations:
        for w in station["windows"]:
            if station["station_id"] in opening and w["start"] == _iso(start):
                w["carried"] = True
            if last < today and w["ongoing"]:
                w["through_end"], w["ongoing"] = True, False
    # Without a complete lab read, absence cannot be interpreted as pending.
    samples = build_sample_days(history["samples"], build_feed_dates(history.get("feed_sample_dates", [])),
                                now, history.get("sfpuc_getcsv_observations", [])) if "samples" in history else {}
    for entries in samples.values():
        entries[:] = [e for e in entries if e["date"] >= str(first) or any(
            start <= _parse_ts(e[key]) < end for key in ("first_seen", "map_seen", "getcsv_seen") if e.get(key))]
        assign_lanes(entries, now)
    known = {s["station_id"] for s in stations}
    extra = [{"station_id": sid, "station_name": _NAME_OF_SFPUC.get(sid, sid), "current_status": None, "windows": []}
             for sid in (samples.keys() | _NAME_OF_SFPUC.keys()) if sid not in known]
    if extra:   # eventful stations stay on top; the quiet ones re-sort alphabetically
        eventful = [s for s in stations if s["windows"]]
        quiet = sorted([s for s in stations if not s["windows"]] + extra, key=lambda s: s["station_name"].lower())
        stations = eventful + quiet
    entries = [d for v in samples.values() for d in v]
    lags = [d["lag_days"] for d in entries if d["lag_days"] is not None]
    map_lags = [d["map_lag_days"] for d in entries if d.get("map_lag_days") is not None]
    after_map = [d["lag_days"] - d["map_lag_days"] for d in entries if d["lag_days"] is not None and d.get("map_lag_days") is not None]
    return _json({
        "generated_at": _iso(now),
        "monitoring_since": monitoring_since,
        "watcher_failures": watcher_failures,
        "coverage": coverage,
        "note": posting_note,
        "stations": stations,
        "event_count": sum(len(s["windows"]) for s in stations),
        "samples": samples,
        "sample_lag": {"n": len(lags), "median_days": _median(lags),
                       "measured_since": "2026-09-27",   # the mirror's first real-time pickup (migration 012)
                       # collection → SFPUC's map; map → the numbers online; sample dates on the map with no numbers yet
                       "map": {"n": len(map_lags), "median_days": _median(map_lags),
                               "after_map_n": len(after_map), "after_map_median_days": _median(after_map),
                               "pending": sum(1 for d in entries if d.get("pending") and d.get("map_seen")),
                               "measured_since": _FEED_HISTORY_SINCE}},
        "sample_note": " ".join(notes) or None,
    })


GET_ROUTES = {
    "/cso-history": handle_page,
    "/cso-history/daily-colors": handle_daily_colors,
    "/cso-history/api/events": handle_events,
    "/cso-history/api/color-history": handle_color_history,
    "/cso-history/api/daily-colors": handle_daily_colors_api,
}
