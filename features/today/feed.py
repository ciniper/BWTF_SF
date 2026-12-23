"""Today's read-only use of the watcher, with a separate live fallback cache.

A browser background request owns the refresh while the page can still use
a previous check. With no usable check the page itself tries the live API.
No work needs to survive the end of a Vercel invocation.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from shared import supabase as sb
from shared.clock import PACIFIC, now_utc
from shared.sfpuc_api import SFPUCRealTimeAPI, SFPUCStation
from shared.stations import STATIONS

REFRESH = timedelta(minutes=3)
EXPIRE = timedelta(minutes=15)
RETRY = timedelta(seconds=30)
DB_TIMEOUT = 1.5
LIVE_TIMEOUT = 3
_IDS = {s.sfpuc_id for s in STATIONS.values()}
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Snapshot:
    checked_at: datetime
    stations: list[SFPUCStation]


def parse(api, checked_at, items):
    """Only a complete, single check can start a new freshness window."""
    if not isinstance(items, list) or len(items) != len(_IDS):
        return None
    fields = ("posted", "cso", "s_color", "p_color")
    for row in items:
        if not isinstance(row, dict) or not all(key in row for key in fields):
            return None
        if any(row[key] is not None and not isinstance(row[key], str)
               for key in fields):
            return None
        if any((row[key] or "").upper() not in {"", "R", "W", "G", "Y"}
               for key in ("s_color", "p_color")):
            return None
    if {str(row.get("stationid")) for row in items} != _IDS:
        return None
    stations = api.stations_from_items(items)
    if len(stations) == len(_IDS):
        return Snapshot(checked_at, stations)
    return None


def watcher_snapshot(api):
    """Read one complete watcher tick. Never combine stations across polls."""
    if not sb.is_configured():
        return None
    since = now_utc().astimezone(PACIFIC).date() - timedelta(days=1)
    try:
        rows = sb.select("feed_station_days", {
            "select": "last_seen_at,raw_last", "day": f"gte.{since}",
            "order": "last_seen_at.desc", "limit": 2 * len(_IDS),
        }, timeout=DB_TIMEOUT)
        # last_seen_at is the successful processing time. requested_at in
        # watcher_runtime refers to the next, still outstanding request.
        if rows:
            stamp = rows[0]["last_seen_at"]
            checked_at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if checked_at <= now_utc():
                return parse(api, checked_at, [r["raw_last"] for r in rows if r["last_seen_at"] == stamp])
    except Exception as exc:
        _LOG.warning("Today watcher read failed (%s)", type(exc).__name__)
    return None


class TodayFeed:
    """Coalesce live checks per process. Only the watcher writes to Supabase."""

    def __init__(self):
        self._last = None
        self._retry_at = None
        self._ready = threading.Condition()
        self._fetching = False

    def read(self, *, refresh=False):
        api = SFPUCRealTimeAPI()
        try:
            watcher = watcher_snapshot(api)
            with self._ready:
                if watcher and (not self._last or watcher.checked_at > self._last.checked_at):
                    self._last = watcher
                now = now_utc()
                # A normal page waits for SFPUC only when it has nothing usable.
                # The background request checks the watcher again before going live.
                threshold = REFRESH if refresh else EXPIRE
                if self._last and now - self._last.checked_at < threshold:
                    return self._last
                if self._fetching:
                    # Concurrent cold starts can share this result. A usable
                    # board never waits behind a background request.
                    if not refresh:
                        self._ready.wait_for(lambda: not self._fetching, timeout=LIVE_TIMEOUT)
                    return self._last
                if self._retry_at and now < self._retry_at:
                    return self._last
                self._fetching = True
                self._retry_at = now + RETRY
            try:
                items = api.fetch_items(timeout=LIVE_TIMEOUT)
                live = parse(api, now_utc(), items)
            except Exception as exc:
                _LOG.warning("Today live check failed (%s)", type(exc).__name__)
                live = None
            with self._ready:
                self._fetching = False
                self._ready.notify_all()
                if live and (not self._last or live.checked_at > self._last.checked_at):
                    self._last = live
                return self._last
        finally:
            api.session.close()


feed = TodayFeed()
