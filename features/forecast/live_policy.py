"""Stage 5 for the public forecast. No training or historical replay dependencies."""
from datetime import datetime, time

from shared import supabase as sb
from shared.alert_log import REALTIME_SOURCES
from shared.clock import PACIFIC
from shared.stations import SFPUC_TO_SFGOV_SOURCES, STATIONS
from shared.zones import ZONE_OF_SOURCE, ZONE_OF_STATION

VERSION = "local_onset_v1"
_BY_ID = {s.sfpuc_id: code for code, s in STATIONS.items()}


def station_status(station):
    if station.has_cso:
        return "cso"
    value = getattr(station.status, "value", str(station.status))
    return {"posted": "posted", "safe": "safe", "not_sampled": "not_sampled",
            "not_routinely_sampled": "not_sampled"}.get(value, "unknown")


def beach_rows(stations):
    rows = []
    for st in stations:
        source = _BY_ID.get(str(getattr(st, "station_id", "")))
        source = source or (SFPUC_TO_SFGOV_SOURCES.get(st.station_name) or [None])[0]
        sampled = getattr(st, "sample_date", None)
        rows.append({"name": st.station_name, "status": station_status(st), "has_cso": bool(st.has_cso),
                     "source": source, "zone": ZONE_OF_SOURCE.get(source),
                     "sample_date": sampled.strftime("%m/%d/%y") if sampled else None,
                     "sample_date_iso": sampled.strftime("%Y-%m-%d") if sampled else None})
    return rows


def onsets(now):
    """Only a real transition into CSO is a local observation. The map can stay
    posted for days. Never promote a mixed dispatch's whole station list."""
    if not sb.is_configured():
        return set()
    midnight = datetime.combine(now.astimezone(PACIFIC).date(), time.min, PACIFIC)
    try:
        rows = sb.select("alert_log", {
            "select": "created_at,results", "event_type": "eq.cso", "simulated": "eq.false",
            "source": f"in.({','.join(REALTIME_SOURCES)})",
            "created_at": f"gte.{midnight.isoformat()}", "order": "created_at.asc", "limit": "500",
        }, timeout=1.5)
    except Exception:
        return set()
    ids = set()
    for row in rows or ():
        try:
            at = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
            if not midnight <= at <= now:
                continue
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        results = row.get("results")
        transitions = results.get("transitions") if isinstance(results, dict) else None
        for t in transitions if isinstance(transitions, list) else ():
            if (isinstance(t, dict) and t.get("to") == "cso" and t.get("from") != "cso"
                    and not t.get("simulated") and str(t.get("station_id")) in _BY_ID):
                ids.add(str(t["station_id"]))
    return ids


def public_day(day, switch, station_ids):
    """Project from the original model every time. Never mutate a checkpoint."""
    if not day:
        return {}
    plain = day.get("plain") or {}
    out = {**day, **plain, "observed_cso": [], "discharge_probs_live": None,
           "live_corrections": switch, "stage3_observations": {}}
    if "stage3_zones" not in plain:
        out.pop("stage3_zones", None)
        return out
    scores = out["stage3_zones"] = dict(plain["stage3_zones"] or {})
    if day.get("is_today") and switch["enabled"]:
        for sid in sorted(station_ids):
            zone = ZONE_OF_STATION.get(sid)
            if zone not in scores:
                continue
            source = _BY_ID[sid]
            scores[zone] = 1.0
            out["stage3_observations"].setdefault(zone, []).append({
                "station_id": sid, "source": source, "name": STATIONS[source].name,
                "date": day["date"], "evidence": "sfpuc_advisory_onset"})
    return out


def public_snapshot(snapshot, now, *, live=False):
    """Read legacy caches safely, including the first hours after Pacific midnight.
    Today only needs Water Quality, so it never needs to query the alert log."""
    info = snapshot.get("live_corrections") or {}
    switch = {"version": VERSION, "enabled": info.get("enabled", True), "source": info.get("source", "default")}
    today = now.astimezone(PACIFIC).date()
    events = onsets(now) if live and switch["enabled"] else set()
    days = {}
    for key, day in (snapshot.get("predictions") or {}).items():
        if not isinstance(day, dict):
            continue
        if day.get("date") and "day_offset" in day:
            target = datetime.fromisoformat(day["date"]).date()
            offset = (target - today).days
            if offset < 0:
                continue
            if offset != day["day_offset"]:
                day = dict(day, day_offset=offset, is_today=offset == 0, is_forecast=offset > 0,
                           label=("Today", "Tomorrow")[offset] if offset < 2 else target.strftime("%a %b %d"))
        ids = set()
        if live and day.get("is_today") and day.get("date") == str(today):
            ids.update(events)
            # A transient reader outage cannot undo an already recorded onset.
            if info.get("version") == VERSION:
                for observations in (day.get("stage3_observations") or {}).values():
                    ids.update(str(o.get("station_id")) for o in observations
                               if o.get("date") == str(today) and o.get("evidence") == "sfpuc_advisory_onset")
        days[key] = public_day(day, switch, ids)
    model = {**(snapshot.get("model") or {}), "correction_policy": VERSION}
    out = dict(snapshot, predictions=days, live_corrections=switch, model=model)
    out.pop("experimental", None)
    return out


def checkpoint(snapshot, now):
    """Freeze the effective scores and keep the old comparison off the public API.

    The versioned model engine calculates both candidates from identical weather
    and volume inputs. No extra model run and no edits to historical records.
    """
    out = public_snapshot(snapshot, now, live=True)
    out["experimental"] = {
        "policy": (snapshot.get("live_corrections") or {}).get("version"),
        "days": {key: {field: d.get(field) for field in ("zones", "stage3_zones", "live_corrections")}
                 for key, d in snapshot["predictions"].items() if isinstance(d, dict)},
    }
    return out
