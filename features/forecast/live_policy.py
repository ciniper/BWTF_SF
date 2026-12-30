"""Stage 5 for the public forecast. No training or historical replay dependencies."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
import logging
from math import prod

from features.forecast.src.models.groups import GROUP_OF_STATION, GROUPS_BY_BASIN, ZONE_GROUPS, zone_risks
from shared import supabase as sb
from shared.alert_log import REALTIME_SOURCES
from shared.clock import PACIFIC
from shared.cso_mapping import DOGPATCH_CSO
from shared.stations import SFPUC_TO_SFGOV_SOURCES, STATIONS
from shared.zones import ZONE_OF_SOURCE, ZONE_OF_STATION, ZONES

VERSION = "live_v3"
WINDOW = 7
_ZONE_BY_GROUP = {g: z for z, groups in ZONE_GROUPS.items() for g in groups}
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


def _transitions(rows, start, now):
    """Use only dated, real station transitions, never a dispatch's full list."""
    by_day = defaultdict(set)
    for row in rows or ():
        try:
            at = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
            if not start <= at <= now:
                continue
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        results = row.get("results")
        transitions = results.get("transitions") if isinstance(results, dict) else None
        for t in transitions if isinstance(transitions, list) else ():
            if (isinstance(t, dict) and t.get("to") == "cso" and t.get("from") != "cso"
                    and not t.get("simulated") and str(t.get("station_id")) in _BY_ID):
                by_day[at.astimezone(PACIFIC).date()].add(str(t["station_id"]))
    return by_day


def zone_starts(transitions, history):
    """A new start requires the zone to have ended the prior Pacific day clear.

    The log has interpreted station IDs. The daily summaries retain raw carrier
    IDs, including the Dogpatch flag filed at Aquatic Park. A daily maximum
    alone never creates an event. Missing prior-day coverage isn't a clearance.
    """
    covered = defaultdict(set)
    posted = defaultdict(set)
    cleared = defaultdict(set)
    for row in history:
        sid = str(row.get("station_id"))
        if sid not in _BY_ID or row.get("status_max") not in ("ok", "posted", "cso"):
            continue
        d = date.fromisoformat(row["day"])
        covered[d].add(sid)
        if row.get("cso") or row["status_max"] == "cso" or row.get("status_last") == "cso":
            # A morning clearance still leaves the daily maximum at CSO.
            # Require evidence of both states before overriding a logged onset.
            if row.get("status_last") in ("ok", "posted") and not row.get("last_cso"):
                cleared[d].add(sid)
                continue
            if sid == "4613":
                if row.get("last_cso") == DOGPATCH_CSO:
                    sid = "4620"
                elif not row.get("last_cso"):
                    # The sign cleared before the last poll. The daily maximum
                    # alone can't distinguish the two zones on this carrier.
                    posted[d].add(ZONE_OF_STATION["4620"])
            posted[d].add(ZONE_OF_STATION[sid])
    for d, ids in transitions.items():
        posted[d].update(ZONE_OF_STATION[sid] for sid in ids if sid not in cleared[d])
    starts = {}
    for d, ids in transitions.items():
        prev = d - timedelta(days=1)
        accepted = []
        for sid in sorted(ids):
            zone = ZONE_OF_STATION[sid]
            if zone not in posted[prev] and covered[prev].issuperset(ZONES[zone].station_ids):
                accepted.append(sid)
        if accepted:
            starts[str(d)] = accepted
    return starts


def onsets(now):
    if not sb.is_configured():
        return {}
    today = now.astimezone(PACIFIC).date()
    start = datetime.combine(today - timedelta(days=WINDOW), time.min, PACIFIC)
    try:
        rows = sb.select("alert_log", {
            "select": "created_at,results", "event_type": "eq.cso", "simulated": "eq.false",
            "source": f"in.({','.join(REALTIME_SOURCES)})",
            "created_at": f"gte.{start.isoformat()}", "order": "created_at.asc", "limit": "500",
        }, timeout=1.5)
        transitions = _transitions(rows, start, now)
        if not transitions:
            return {}
        history = sb.select("feed_station_days", {
            "select": "day,station_id,cso,status_max,status_last,last_cso:raw_last->>cso",
            "day": f"gte.{min(transitions) - timedelta(days=1)}", "limit": "200",
        }, timeout=1.5)
        return zone_starts(transitions, history)
    except Exception as exc:
        logging.getLogger(__name__).warning("Advisory history unavailable (%s)", type(exc).__name__)
        return {}


def _water_quality(out, target, starts, terms):
    """Recompose only the affected groups from the frozen, unrounded inputs.

    Same lag order and rounding as compose_v2.out. Event days replace p after
    the geographic split. Keep each day's volume curve and all other inputs.
    """
    groups = dict(out.get("impact_groups") or {})
    zones = dict(out.get("zones") or {})
    dates = [str(target - timedelta(days=i)) for i in range(WINDOW + 1)]
    changes = {}
    for group, days in starts.items():
        active = days.intersection(dates)
        if not active:
            continue
        zone = _ZONE_BY_GROUP[group]
        if zone not in zones:
            continue
        if dates[0] in active:
            active = {dates[0]}
            adjusted = 1.
        else:
            # Old snapshots have no lag inputs. Never infer decay from a
            # rounded score, another model, or the age of the advisory.
            factors = []
            for lag, d in enumerate(dates):
                row = (terms.get(d) or {}).get(group)
                if not isinstance(row, list) or len(row) != WINDOW + 2:
                    break
                p, weight = row[0], row[lag + 1]
                if not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in (p, weight)):
                    break
                if weight == 0 or p == 1:
                    active.discard(d)
                factors.append(1. - (1. if d in active else p) * weight)
            if not active or len(factors) != len(dates):
                continue
            adjusted = round(1. - prod(factors), 3)
            if adjusted <= groups.get(group, 0.):
                continue
        groups[group] = adjusted
        changes.setdefault(zone, set()).update(active)
    if not changes:
        return
    corrected = zone_risks(groups)
    notes = {}
    for zone, dates_seen in changes.items():
        before, after = zones[zone], corrected[zone]
        if after > before or str(target) in dates_seen:
            zones[zone] = after
            notes[zone] = {"dates": sorted(dates_seen), "from": before, "to": after}
    out["impact_groups"] = groups
    out["zones"] = zones
    out["water_quality_advisories"] = notes
    if out.get("predictions"):
        scores = {b: max(out["predictions"].get(b, 0.), max(groups.get(g, 0.) for g in gs))
                  for b, gs in GROUPS_BY_BASIN.items()}
        out["predictions"] = {**scores, "citywide": max(scores.values())}


def public_day(day, switch, starts, terms):
    """Project from the original model every time. Never mutate a checkpoint."""
    if not day:
        return {}
    plain = day.get("plain") or {}
    out = {**day, **plain, "observed_cso": [], "discharge_probs_live": None,
           "live_corrections": switch, "stage3_observations": {}, "water_quality_advisories": {}}
    out.pop("_impact_terms", None)
    if "stage3_zones" not in plain:
        out.pop("stage3_zones", None)
    else:
        out["stage3_zones"] = dict(plain["stage3_zones"] or {})
    if not switch["enabled"] or not starts or not day.get("date"):
        return out
    by_group = defaultdict(set)
    for d, ids in starts.items():
        for sid in ids:
            source = _BY_ID[sid]
            by_group[GROUP_OF_STATION[source]].add(d)
            zone = ZONE_OF_STATION[sid]
            if d != day["date"] or zone not in out.get("stage3_zones", {}):
                continue
            out["stage3_zones"][zone] = 1.
            out["stage3_observations"].setdefault(zone, []).append({
                "station_id": sid, "source": source, "name": STATIONS[source].name,
                "date": d, "evidence": "sfpuc_advisory_onset"})
    _water_quality(out, date.fromisoformat(day["date"]), by_group, terms)
    return out


def _verified_starts(now, previous):
    """Retain already verified starts through a transient log outage, even at refresh."""
    today = now.astimezone(PACIFIC).date()
    earliest = str(today - timedelta(days=WINDOW))
    starts = defaultdict(set)
    cached = previous.get("_zone_starts") if (previous.get("live_corrections") or {}).get("version") == VERSION else {}
    for records in (cached or {}, onsets(now)):
        for d, ids in records.items():
            if earliest <= d <= str(today):
                starts[d].update(s for s in ids if s in _BY_ID)
    return {d: sorted(ids) for d, ids in starts.items() if ids}


def public_snapshot(snapshot, now, *, live=False, freeze=False, previous=None):
    """Today and Forecast use one projection, including across Pacific midnight."""
    info = snapshot.get("live_corrections") or {}
    switch = {"version": VERSION, "enabled": info.get("enabled", True), "source": info.get("source", "default")}
    today = now.astimezone(PACIFIC).date()
    predictions = snapshot.get("predictions") or {}
    terms = snapshot.get("_impact_terms") or {}
    starts = {}
    if live and switch["enabled"] and predictions:
        starts = _verified_starts(now, previous or snapshot)
    days = {}
    for day in predictions.values():
        if isinstance(day, dict) and day.get("_impact_terms"):
            terms = day["_impact_terms"]
    for key, day in predictions.items():
        if not isinstance(day, dict):
            continue
        if day.get("date") and "day_offset" in day:
            target = date.fromisoformat(day["date"])
            offset = (target - today).days
            if offset < 0:
                continue
            if offset != day["day_offset"]:
                day = dict(day, day_offset=offset, is_today=offset == 0, is_forecast=offset > 0,
                           label=("Today", "Tomorrow")[offset] if offset < 2 else target.strftime("%a %b %d"))
        days[key] = public_day(day, switch, starts, terms)
    model = {**(snapshot.get("model") or {}), "correction_policy": VERSION}
    out = dict(snapshot, predictions=days, live_corrections=switch, model=model)
    out.pop("experimental", None)
    out.pop("_impact_terms", None)
    out.pop("_zone_starts", None)
    if freeze:
        out.update(_impact_terms=terms, _zone_starts=starts)
    return out


def checkpoint(snapshot, now, previous=None):
    """Freeze effective scores and keep the former policy off the public API."""
    out = public_snapshot(snapshot, now, live=True, freeze=True, previous=previous)
    out["experimental"] = {
        "policy": (snapshot.get("live_corrections") or {}).get("version"),
        "days": {key: {field: d.get(field) for field in ("zones", "stage3_zones", "live_corrections")}
                 for key, d in snapshot["predictions"].items() if isinstance(d, dict)},
    }
    return out
