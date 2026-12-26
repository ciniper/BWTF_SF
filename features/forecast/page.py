"""Forecast page — wraps the self-contained sf_sewage_forecast engine.

The forecaster (``live_dashboard.py`` + ``src/``) was moved here intact. Its
modules use absolute ``src.*`` imports and locate ``data/``/``config/`` relative
to ``__file__``, so we put this directory on ``sys.path`` and import it as-is —
no edits to the forecaster internals.

The ML engine (pandas/scikit-learn + the pickled models) is imported lazily so
the rest of the app runs even when those heavy deps aren't installed; the
forecast page then degrades to an "unavailable" notice.

Supabase schedules independent refreshes of the official model and enabled
alternatives. Only the official forecast retains compute-on-visit recovery.

Each route handler returns ``(status, content_type, body_bytes)`` — the simple
response contract ``app/wsgi.py`` dispatches.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo
from pathlib import Path

from flask import render_template

from features.forecast import live_policy, sample_evidence
from features.today.feed import EXPIRE, feed
from shared import supabase as sb
from shared.clock import now_utc, today_pacific
from . import live_options

# Treat this directory as the forecaster's project root (preserves its
# `from src.models...` imports and __file__-relative data/config paths).
_FORECAST_ROOT = Path(__file__).resolve().parent
if str(_FORECAST_ROOT) not in sys.path:
    sys.path.insert(0, str(_FORECAST_ROOT))

_engine = None            # the imported live_dashboard module (holds LIVE + HTML_TEMPLATE)
_engine_error = None      # human-readable reason the engine couldn't load


def _load_engine():
    """Import the forecaster lazily. Sets _engine or _engine_error (never raises)."""
    global _engine, _engine_error
    if _engine is not None or _engine_error is not None:
        return
    try:
        from features.forecast import public_engine
        _engine = public_engine
    except Exception as exc:  # missing deps, missing models, etc.
        _engine_error = f"{type(exc).__name__}: {exc}"


def is_available() -> bool:
    _load_engine()
    return _engine is not None


# ─── Supabase-cached predictions ──────────────────────────

_TABLE = live_options.TABLE
FRESH_SECONDS = 30 * 60   # a snapshot younger than this is served as-is
# Since migration 013 the production forecast recomputes on a clock (pg_cron
# every 30 min, plus a real feed transition) and visitors are served the
# stored snapshot whatever its age — up to this ceiling, past which the cron
# has clearly stopped and the old compute-on-visit path takes over.
SERVE_STORED_SECONDS = 3 * 3600
MAX_FORECAST_AGE_SECONDS = 4 * 3600  # hard ceiling, including failed-refresh fallbacks
STALE_NOTE_SECONDS = 45 * 60   # older than a missed half-hour: say so on the page
GUARD_SECONDS = 3 * 60    # a refresh claim older than this is abandoned (crashed worker)
_COLD_WAIT_SECONDS = 24   # how long a guard-losing visitor waits when there's NO snapshot yet


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _cache_writable() -> bool:
    """Only the PRODUCTION host may write the shared cache row.

    Any machine with the Supabase key can read it, but a laptop running
    older (or newer, unreleased) code must never publish its snapshot to real
    visitors — it happened 2026-09-09. Vercel sets VERCEL_ENV=production on
    the deployed site; FORECAST_CACHE_WRITE=1 forces it (the cache tests).
    Everyone else computes in memory and serves that, leaving the row alone.
    """
    return os.environ.get("FORECAST_CACHE_WRITE") == "1" or os.environ.get("VERCEL_ENV") == "production"


def _serve_from_memory():
    """Compute in-process (if the engine hasn't within the window) and serve
    it without touching the shared row."""
    if not _memory_snapshot_fresh():
        _engine.LIVE.refresh()
    return _json(_with_meta(_engine.LIVE.get_snapshot(), _engine.LIVE.last_refresh,
                            stale_note="computed on this host; the shared cache is only written from production"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value):
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _read_row():
    """The official cache row, or None (missing table / network hiccup / no row)."""
    if not sb.is_configured():
        return None
    try:
        rows = sb.select(_TABLE, {"select": "*", "id": "eq.1"})
        if not rows:
            return None
        row = rows[0]
        # During a promotion the old result must not wear the new model's label.
        if "model_id" in row and row["model_id"] != live_options.served()["name"]:
            return {**row, "snapshot": None, "generated_at": None}
        return row
    except Exception:
        return None


def _claim_refresh(now: datetime) -> bool:
    """Atomically claim the right to recompute. False = someone else owns it."""
    abandoned = _iso(now - timedelta(seconds=GUARD_SECONDS))
    try:
        won = sb.update(_TABLE, {
            "id": "eq.1",
            "or": f"(refresh_started_at.is.null,refresh_started_at.lt.{abandoned})",
        }, {"refresh_started_at": _iso(now)})
        return bool(won)
    except Exception:
        return False


def _release_claim(now: datetime) -> None:
    try:
        sb.update(_TABLE, {"id": "eq.1", "refresh_started_at": "eq." + _iso(now)}, {"refresh_started_at": None})
    except Exception:
        pass


def _store_snapshot(snap: dict, now: datetime, *, registry=False) -> bool:
    try:
        clean = json.loads(json.dumps(snap, default=str))
        patch = {"snapshot": clean, "generated_at": _iso(now), "refresh_started_at": None}
        if registry:
            official = live_options.served()
            if clean["model"]["name"] != official["name"]:
                raise ValueError("Official snapshot and served.json differ")
            patch.update(model_id=official["name"], lineup=official["lineup"])
        return bool(sb.update(_TABLE, {"id": "eq.1", "refresh_started_at": "eq." + _iso(now)}, patch))
    except Exception:
        logging.getLogger(__name__).exception("Official forecast publication failed")
        _release_claim(now)
        return False


_PACIFIC = ZoneInfo("America/Los_Angeles")


def _forecast_date(snap: dict, now: datetime) -> str:
    """The Pacific calendar day a snapshot belongs to: the engine's own
    ``is_today`` day when present, else ``now`` in Pacific time."""
    for d in (snap.get("predictions") or {}).values():
        if isinstance(d, dict) and d.get("is_today") and d.get("date"):
            return str(d["date"])[:10]
    return now.astimezone(_PACIFIC).strftime("%Y-%m-%d")


def _grading_snapshot(snap: dict) -> dict:
    """Name the model and the public correction independently for the fixed-slot export.

    The historical exporter reads model.name and model.live_corrections. Its
    legacy flat stage fields identify a trained lineup, where V3 is not a
    fitted part. Preserve that full stamp separately, including the weather
    source, without changing the reader cache or reinterpreting old rows.
    """
    stamp = snap.get("model") or {}
    policy = stamp.get("correction_policy")
    if not policy:
        return snap
    from shared import lineup

    name = stamp.get("name")
    if all(stamp.get(k) for k in ("stage1", "stage2", "weather_model", "live_corrections")):
        name = lineup.set_id(lineup.geo_v1_lineup(stamp["stage1"], stamp["stage2"],
                                                 stamp["weather_model"], stamp["live_corrections"]))
    enabled = (snap.get("live_corrections") or {}).get("enabled", True)
    return {**snap, "model": {"name": name, "live_corrections": policy if enabled else "off",
                              "correction_policy": policy, "weather_model": stamp.get("weather_model"),
                              "engine": stamp}}


def _record_history(snap: dict, now: datetime) -> bool:
    """forecast_checkpoints (migrations 023, 024): the earliest snapshot in
    each Pacific slot from 00:05, 06:05, 12:05 and 18:05; slot 0 is the
    start-of-day forecast the grading uses. The rpc keeps a slot's earliest,
    so every refresh can send. One rpc, never raises (a missing table or a
    hiccup must not fail the refresh)."""
    try:
        clean = json.loads(json.dumps(_grading_snapshot(snap), default=str))
        sb.rpc("bwtf_record_forecast", {"p_date": _forecast_date(snap, now),
                                        "p_snapshot": clean, "p_generated_at": _iso(now)})
        return True
    except Exception as e:  # noqa: BLE001
        print(f"forecast checkpoint not recorded: {e}")
        return False


def _fingerprint(snap: dict) -> str:
    """What a visitor would notice changing: per day the zone and basin
    percentages (3 dp), the live rules that fired, the day's rain (to 0.05"),
    and each station's feed status. Timestamps and the model stamp are left
    out, so an unchanged forecast fingerprints the same across refreshes."""
    days = {}
    for key, d in sorted((snap.get("predictions") or {}).items()):
        if not isinstance(d, dict):
            continue
        lc = d.get("live_corrections") or {}
        rules = sorted({str(v.get("rule")) for blk in (lc.get("stage1") or {}, lc.get("groups") or {})
                        for v in blk.values() if isinstance(v, dict)})
        days[key] = {
            "zones": {k: round(float(v), 3) for k, v in (d.get("zones") or {}).items()},
            "basins": {k: round(float(v), 3) for k, v in (d.get("discharge_probs") or {}).items()},
            "sewercast": d.get("stage3_zones"),
            "observations": d.get("stage3_observations"),
            "advisories": d.get("water_quality_advisories"),
            "rules": rules,
            "rain": round(float(d.get("rain_inches") or 0) / 0.05) * 0.05,
        }
    feed = sorted((b.get("name"), b.get("status"), bool(b.get("has_cso")))
                  for b in (snap.get("beach_status") or []) if isinstance(b, dict))
    return hashlib.sha1(json.dumps({"days": days, "feed": feed}, sort_keys=True, default=str).encode()).hexdigest()


def _record_change(snap: dict, now: datetime):
    """forecast_changes (migration 013): a new row when the fingerprint differs
    from the last stored one, else that row's last_confirmed_at moves forward.
    Returns True (new row), False (confirmed unchanged) or None (not recorded)."""
    try:
        clean = json.loads(json.dumps(snap, default=str))
        return bool(sb.rpc("bwtf_record_forecast_change",
                           {"p_fingerprint": _fingerprint(snap), "p_snapshot": clean, "p_at": _iso(now)}))
    except Exception as e:  # noqa: BLE001
        print(f"forecast_changes not recorded: {e}")
        return None


def _mirror_samples() -> int:
    """samples (migration 012): the lab results the engine just fetched for its
    window, DO NOTHING on the ones already there. Never raises."""
    try:
        from shared import samples_mirror
        rows = getattr(_engine.LIVE, "last_live_samples", None) or []
        return samples_mirror.mirror(rows) if rows else 0
    except Exception as e:  # noqa: BLE001
        print(f"samples not mirrored: {e}")
        return -1


def _poll_deliveries() -> int:
    """alert_deliveries level 2: ask Brevo what became of the last week's
    accepted messages and stamp delivery_state (features/alerts/deliveries.
    poll_brevo). Runs only here, on the production refresh — no public
    endpoint, and never from a laptop or a test (same gate as the cache row:
    a stray poll would stamp real rows). Never raises."""
    if not _cache_writable():
        return 0
    try:
        from features.alerts import deliveries
        out = deliveries.poll_brevo()
        if out.get("updated"):
            print(f"deliveries: {out}")
        return int(out.get("updated", 0))
    except Exception as e:  # noqa: BLE001
        print(f"deliveries not polled: {e}")
        return -1


def _forecast_meta(snap: dict | None, generated_at: datetime | None,
               refreshing: bool = False, stale_note: str | None = None) -> dict:
    out = dict(snap or {"last_refresh": None, "predictions": {},
                        "beach_status": [], "error": None, "thresholds": {}})
    out["generated_at"] = _iso(generated_at) if generated_at else None
    out["refreshing"] = refreshing
    if stale_note:
        out["stale_note"] = stale_note
    # Every live response (stored, memory, guard-held, or engine-less) passes
    # here. Never extend a forecast's useful life just because refresh failed.
    if out.get("predictions") and (
        generated_at is None
        or (_utcnow() - generated_at).total_seconds() >= MAX_FORECAST_AGE_SECONDS
    ):
        out["predictions"] = {}
        out["forecast_expired"] = True
        out["error"] = "No forecast updated within the last four hours is available. Please try again shortly."
        out.pop("stale_note", None)
    return out


def cached_forecast(row):
    """Today's score reader shares Forecast's age limit and Pacific-day policy."""
    row = row or {}
    out = _forecast_meta(row.get("snapshot"), _parse_ts(row.get("generated_at")))
    return live_policy.public_snapshot(out, _utcnow(), live=True)


def _with_meta(snap, generated_at, refreshing=False, stale_note=None):
    # Status is a short-lived, independently refreshed observation. Never use
    # a 30-minute weather snapshot as evidence that a sign is still posted.
    try:
        check = feed.read(refresh=True)
    except Exception:
        check = None
    now = _utcnow()
    out = _forecast_meta(snap, generated_at, refreshing, stale_note)
    out = live_policy.public_snapshot(out, now, live=bool(out.get("predictions")))
    age = now - check.checked_at if check else None
    valid = check and timedelta(0) <= age < EXPIRE
    out["beach_status"] = live_policy.beach_rows(check.stations) if valid else []
    out["beach_checked_at"] = _iso(check.checked_at) if valid else None
    if any(day.get("is_today") for day in out["predictions"].values()):
        try:
            out["lab_evidence"] = sample_evidence.read(out["beach_status"])
        except Exception:
            out["lab_evidence"] = {"state": "unavailable", "zones": {}}
    remaining = EXPIRE - (_utcnow() - check.checked_at) if valid else timedelta(0)
    if remaining <= timedelta(0):
        out.update(beach_status=[], beach_checked_at=None)
    out["beach_expires_in"] = max(0, remaining.total_seconds())
    return out


def _memory_snapshot_fresh() -> bool:
    """True when the in-process engine already computed within the window
    (covers Supabase-less checkouts and the just-computed case)."""
    last = _engine.LIVE.last_refresh  # aware UTC, set by the engine
    return bool(last) and (now_utc() - last).total_seconds() < FRESH_SECONDS


def _compute_and_store(row, now: datetime):
    """Run the engine once; persist only a successful result. Returns a response."""
    _engine.LIVE.refresh()  # network pulls + model inference (~5–20 s)
    snap = _engine.LIVE.get_snapshot()
    stored_snap = row.get("snapshot") if row else None
    stored_at = _parse_ts(row.get("generated_at")) if row else None

    if snap.get("error"):
        # Failed refresh: keep the stored snapshot, free the claim for a retry.
        if row is not None:
            _release_claim(now)
        if stored_snap:
            fallback = dict(stored_snap, beach_status=snap.get("beach_status") or [])
            return _json(_with_meta(fallback, stored_at,
                                    stale_note="The refresh failed; showing the last stored forecast."))
        return _json(_with_meta(snap, _engine.LIVE.last_refresh))

    # Apply Stage 5 once to the raw model pair before persisting any new scores.
    snap = live_policy.checkpoint(snap, now, previous=stored_snap)

    # The production host is the only writer — of the cache row AND of every
    # side job below. The request handlers already keep other hosts out, but a
    # direct call (a test on a laptop with the service key) reached the side
    # jobs unguarded once (2026-09-29: junk forecast_changes rows), so the gate
    # lives here too.
    if row is not None and _cache_writable():
        if _store_snapshot(snap, now, registry="model_id" in row):
            _record_history(snap, now)   # the production host is the only writer (migrations 023, 024)
            _record_change(snap, now)    # capture on change (migration 013)
            _mirror_samples()
            _poll_deliveries()           # alert deliveries level 2: did the mail arrive? (Brevo events)
    return _json(_with_meta(snap, now))


# ─── response helpers ────────────────────────────────────────────────────────

def _html(body: str, status: int = 200):
    return status, "text/html; charset=utf-8", body.encode()


def _json(obj, status: int = 200):
    return status, "application/json", json.dumps(obj, default=str).encode()


def _unavailable_html() -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<link rel="icon" href="/static/brand/favicon.ico">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Forecast unavailable</title>
<style>
  body{{margin:0;background:#0f172a;color:#e2e8f0;font-family:-apple-system,'Segoe UI',Roboto,sans-serif}}
  .wrap{{max-width:640px;margin:0 auto;padding:48px 24px}}
  a{{color:#38bdf8}} code{{background:#1e293b;padding:2px 6px;border-radius:6px;color:#e2e8f0}}
  .card{{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:24px;margin-top:18px}}
  h1{{color:#38bdf8;font-size:1.5em;margin:0 0 8px}}
</style></head>
<body><div class="wrap">
  <a href="/">← Back to Today</a>
  <h1>CSO Forecast — temporarily unavailable</h1>
  <p>The forecast engine needs the machine-learning dependencies, which don't appear to be installed in this environment.</p>
  <div class="card">
    <p style="margin:0 0 10px">Install the forecast extras and restart the server:</p>
    <code>pip install -r requirements.txt</code>
    <p style="margin:12px 0 0;color:#94a3b8;font-size:.9em">Details: {_engine_error or "engine not loaded"}</p>
  </div>
  <p style="margin-top:18px;color:#94a3b8">The alert and comparison pages don't need these extras and work normally.</p>
</div></body></html>"""


def _live_comparison(served: str):
    """Only display the offline study with its matching model and policy."""
    try:
        study = json.loads((_FORECAST_ROOT / "data/models/live_comparison.json").read_text())
    except (OSError, ValueError):
        return None
    if study.get("model") == served and study.get("policy") == live_policy.VERSION:
        return study
    return None


def _render_page() -> str:
    _load_engine()
    if _engine is None and _read_row() is None:
        return _unavailable_html()
    today = today_pacific().isoformat()   # the date picker's ceiling and default: the beach's today, not UTC's
    # The page shell lives in app/templates/forecast/page.html (extracted from the
    # engine's HTML_TEMPLATE with the /forecast/api namespacing + back-to-dashboard
    # button baked in); live_dashboard.py is left untouched. Predictions load
    # client-side via the /forecast/api/* endpoints.
    served = _served_name()
    return render_template(
        "forecast/page.html",
        served_name=served,
        comparison=_live_comparison(served),
        correction_policy=live_policy.VERSION,
        live_models=live_options.options(),
        min_date="2016-03-19",   # Poo Bot archive floor (discharges + samples); DataSF bacteria from 2020-07-27
        max_date=today,
        default_date=today,
        zones_json=json.dumps(_zones_for_template()),
        groups_json=json.dumps(_groups_for_template()),
    )


def _served_name() -> str:
    """The served model set's name from data/models/served.json (promote.py), for
    the footer's 'How the model works' link; the original bundle's if the descriptor is missing."""
    fallback = "icon-trees-nosplit-lt1-bflags"
    try:
        with open(Path(__file__).resolve().parent / "data" / "models" / "served.json") as f:
            return str(json.load(f).get("name") or fallback)
    except Exception:  # noqa: BLE001
        return fallback


def _zones_for_template() -> list:
    """Zone cards' metadata from the shared registries (no hand-typed names)."""
    from shared.zones import ZONES
    gauge = {"Westside": "SF Oceanside", "North Shore": "SF Downtown",
             "Central": "SF Downtown", "Southeast": "SF Downtown"}
    return [{"key": z.key, "label": z.label,
             "stations": [s.name for s in z.stations],
             "basins": list(z.basins),
             "gauge": gauge[z.basins[0]]} for z in ZONES.values()]


def _groups_for_template() -> dict:
    """zone key → stage-2 group names, so old cached snapshots without a
    `zones` field can still be presented by zone."""
    try:
        from src.models.groups import ZONE_GROUPS
        return dict(ZONE_GROUPS)
    except Exception:
        return {"ocean": ["Ocean Beach"], "baker_china": ["Baker-China"],
                "north": ["Crissy Field", "Aquatic Park"], "east": ["Southeast", "Mission Creek"]}


# ─── route handlers ──────────────────────────────────────────────────────────

def handle_page(query, body):
    return _html(_render_page())


def _require_engine():
    _load_engine()
    if _engine is None:
        return _json({"error": _engine_error or "forecast engine unavailable"}, status=503)
    return None


def handle_data(query, body):
    now = _utcnow()
    row = _read_row()
    stored_snap = row.get("snapshot") if row else None
    stored_at = _parse_ts(row.get("generated_at")) if row else None

    # 1. A stored snapshot → serve instantly, no engine work at all. The clock
    #    (pg_cron, migration 013) keeps it fresh; a visitor never computes
    #    unless the clock has been silent for SERVE_STORED_SECONDS.
    if stored_snap and stored_at:
        age = (now - stored_at).total_seconds()
        if age < SERVE_STORED_SECONDS:
            note = None if age < STALE_NOTE_SECONDS else \
                f"last computed {int(age // 60)} min ago; the scheduled refresh has not run since"
            return _json(_with_meta(stored_snap, stored_at, stale_note=note))

    # 2. Stale or missing → the engine has to run. An engine-less host can
    #    still serve whatever snapshot another host stored.
    _load_engine()
    if _engine is None:
        if stored_snap:
            return _json(_with_meta(stored_snap, stored_at,
                                    stale_note="forecast engine unavailable on this host; "
                                               "showing the last stored forecast"))
        return _json({"error": _engine_error or "forecast engine unavailable"}, status=503)

    # 3. This process computed recently (Supabase-less checkout, or the row
    #    vanished mid-flight) → serve memory rather than recompute per visit.
    if row is None and _memory_snapshot_fresh():
        # _iso() treats naive datetimes as local time, matching how the engine
        # stamps last_refresh.
        return _json(_with_meta(_engine.LIVE.get_snapshot(), _engine.LIVE.last_refresh))

    # 3b. Not the production host → never claim, never store; memory only.
    if not _cache_writable():
        return _serve_from_memory()

    # 4. Claim the guard (only meaningful when the cache row exists).
    if row is not None and not _claim_refresh(now):
        if stored_snap:
            # Another visitor is computing; stale data now beats a spinner.
            return _json(_with_meta(stored_snap, stored_at, refreshing=True))
        # Cold start with a concurrent computer: briefly wait for their result.
        deadline = time.monotonic() + _COLD_WAIT_SECONDS
        while time.monotonic() < deadline:
            time.sleep(2)
            retry = _read_row()
            if retry and retry.get("snapshot"):
                return _json(_with_meta(retry["snapshot"], _parse_ts(retry.get("generated_at"))))
        return _json(_with_meta(None, None, refreshing=True))

    # 5. We own the refresh: compute once, store, serve.
    return _compute_and_store(row, now)


def handle_alternative(query, body):
    """Visitors only read enabled snapshots. Missing or stale data never starts a run."""
    ids = query.get("model") or []
    if len(ids) != 1 or not live_options.MODEL_ID.fullmatch(ids[0]):
        return _json({"error": "Invalid model"}, status=400)
    model_id = ids[0]
    try:
        manifest = live_options.candidate(model_id)
    except (KeyError, ValueError, OSError, TypeError):
        return _json({"error": "Unknown alternative"}, status=404)
    try:
        rows = sb.select(_TABLE, {"select": "lineup,snapshot,generated_at", "enabled": "eq.true",
                                  "promoted": "eq.false", "model_id": "eq." + model_id})
        if not rows:
            return _json({"error": "Disabled or missing model"}, status=404)
        row = rows[0]
        snap = row.get("snapshot") or {}
        stamp = snap.get("model") or {}
        generated = _parse_ts(row.get("generated_at"))
        if (not generated or stamp.get("name") != model_id or not stamp.get("alternative")
                or stamp.get("lineup") != manifest["lineup"] or row["lineup"] != manifest["lineup"]
                or len(snap.get("predictions") or {}) != 6):
            return _json({"error": "No matching forecast available"}, status=503)
        age = (_utcnow() - generated).total_seconds()
        note = f"Last updated {int(age // 60)} minutes ago" if age >= STALE_NOTE_SECONDS else None
        return _json(_with_meta(snap, generated, stale_note=note))
    except Exception:
        logging.getLogger(__name__).exception("Could not read alternative forecast")
        return _json({"error": "Forecast unavailable"}, status=503)


def handle_refresh_alternative(query, body):
    """Consume one short-lived dispatch from pg_cron before loading any models."""
    if not _cache_writable():
        return _json({"error": "Refresh disabled"}, status=403)
    try:
        job = json.loads(body) if len(body) <= 512 else {}
        model_id = job["model"]
        token = str(UUID(job["token"]))
        if not live_options.MODEL_ID.fullmatch(model_id):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return _json({"error": "Invalid dispatch"}, status=400)

    now = _utcnow()
    cutoff = _iso(now - timedelta(seconds=GUARD_SECONDS))
    filters = {"model_id": "eq." + model_id, "promoted": "eq.false", "enabled": "eq.true"}
    try:
        claimed = sb.update(_TABLE, {
            **filters, "dispatch_token": "eq." + token, "dispatched_at": "gte." + cutoff,
            "or": f"(refresh_started_at.is.null,refresh_started_at.lt.{cutoff})",
        }, {"dispatch_token": None, "refresh_started_at": _iso(now)})
    except Exception:
        return _json({"error": "Registry unavailable"}, status=503)
    if not claimed:
        return _json({"error": "Invalid or expired dispatch"}, status=403)

    # A delayed worker cannot overwrite a newer run, even after lock recovery.
    owner = {**filters, "refresh_started_at": "eq." + _iso(now)}
    try:
        manifest = live_options.candidate(model_id)
        if claimed[0]["lineup"] != manifest["lineup"]:
            raise ValueError("Registry and packaged lineup differ")
        from .alternative_forecast import compute
        snapshot = compute(model_id)
        if _forecast_date(snapshot, now) != now.astimezone(_PACIFIC).date().isoformat():
            raise ValueError("Forecast crossed Pacific midnight")
        snapshot = live_policy.checkpoint(snapshot, now, previous=claimed[0].get("snapshot"))
        # The table trigger records the checkpoint in this same transaction.
        stored = sb.update(_TABLE, owner, {
            "snapshot": json.loads(json.dumps(snapshot, default=str, allow_nan=False)),
            "generated_at": _iso(now), "refresh_started_at": None,
        })
        if not stored:
            return _json({"error": "Refresh superseded"}, status=409)
        return _json({"updated": model_id})
    except Exception:
        logging.getLogger(__name__).exception("Scheduled forecast failed for %s", model_id)
        try:
            sb.update(_TABLE, owner, {"refresh_started_at": None})
        except Exception:
            logging.getLogger(__name__).exception("Could not release alternative lock")
        return _json({"error": "Scheduled forecast failed"}, status=503)


def handle_refresh(query, body):
    """Official scheduled and feed-triggered refresh, protected by the row claim."""
    err = _require_engine()
    if err:
        return err
    if not _cache_writable():
        _engine.LIVE.refresh()
        return _serve_from_memory()
    now = _utcnow()
    row = _read_row()
    if row is not None and not _claim_refresh(now):
        return _json(_with_meta(row.get("snapshot"), _parse_ts(row.get("generated_at")),
                                refreshing=True))
    return _compute_and_store(row, now)


def handle_historical(query, body):
    err = _require_engine()
    if err:
        return err
    date_str = (query.get("date") or [""])[0]
    if not date_str:
        return _json({"error": "Missing ?date=YYYY-MM-DD parameter"})
    return _json(_engine.LIVE.get_historical(date_str))


def handle_bacteria(query, body):
    err = _require_engine()
    if err:
        return err
    date_str = (query.get("date") or [""])[0]
    if not date_str:
        return _json({"error": "Missing ?date=YYYY-MM-DD parameter"})
    return _json(_engine.LIVE.get_bacteria_ground_truth(date_str))


def handle_actuals(query, body):
    """What happened around a date: gauge rain, reported discharges + the
    beaches they post, watcher postings, bacteria samples — per zone."""
    err = _require_engine()
    if err:
        return err
    date_str = (query.get("date") or [""])[0]
    if not date_str:
        return _json({"error": "Missing ?date=YYYY-MM-DD parameter"})
    return _json(_engine.LIVE.get_actuals(date_str))


def handle_scorecard(query, body):
    """Model check: training-time hindcast vs labels around a date, plus the
    scorecard over a window (train_v4 artifact). Optional ?from= / ?to=
    (YYYY-MM-DD) time-box the scorecard; default = the date's rain season."""
    err = _require_engine()
    if err:
        return err
    date_str = (query.get("date") or [""])[0]
    if not date_str:
        return _json({"error": "Missing ?date=YYYY-MM-DD parameter"})
    start = (query.get("from") or [""])[0] or None
    end = (query.get("to") or [""])[0] or None
    model = (query.get("model") or [""])[0] or None   # a candidate set's name; default = the served v4 artifact
    sc = _engine.LIVE.get_scorecard(date_str, start, end, model)
    if isinstance(sc, dict) and sc.get("models"):
        sc["models"] = with_lineups(sc["models"])
    return _json(sc)


def with_lineups(models: list) -> list:
    """Each set named by its stage lineup (STAGES_DESIGN.md A8 and Part B 36, shared/lineup.py): S1 … S5, the
    parts it was made with, as its stored name is their id. The Model check's hindcast runs on measured rain with
    no live corrections, so it grades S2–S4; S1 and S5 are in the name all the same. ``differs`` marks the parts
    that are not the served set's. A part with no words shows its id (tests/test_lineup.py keeps that from
    happening)."""
    from shared import lineup as LU
    parts = [m.get("lineup") or {"s1": "", **LU.geo_v1_parts(m.get("stage1") or "", m.get("stage2") or "v1"), "s5": ""}
             for m in models]
    served = next((p for m, p in zip(models, parts) if m.get("served")), None)
    out = []
    for m, p in zip(models, parts):
        row = []
        for col in LU.STAGE_COLS:
            try:
                words = LU.words(col, p[col])
            except KeyError:
                words = p[col]
            row.append({"col": col, "words": words, "differs": served is not None and p[col] != served[col]})
        out.append({**m, "lineup": row})
    return out


def handle_models(query, body):
    """The served model set plus every candidate set on disk (scorecards only —
    candidates are never served live)."""
    err = _require_engine()
    if err:
        return err
    return _json({"models": with_lineups(_engine.LIVE.list_models())})


# The Model check's stage builder: every stage's parts with their own scores and every scored chain, distilled
# offline from the stage artifacts (which the app bundle leaves out) by src/models/export_stage_builder.py.
STAGE_BUILDER_FILE = _FORECAST_ROOT / "data" / "models" / "stage_builder.json"
_stage_builder_body: bytes | None = None


def handle_stage_builder(query, body):
    """The builder's data as committed: read once per process, served byte for byte. No engine needed."""
    global _stage_builder_body
    if _stage_builder_body is None:
        try:
            _stage_builder_body = STAGE_BUILDER_FILE.read_bytes()
        except OSError as e:
            return _json({"error": f"stage scores unavailable: {type(e).__name__}"}, status=503)
    return 200, "application/json", _stage_builder_body


GET_ROUTES = {
    "/forecast/api/alternative": handle_alternative,
    "/forecast": handle_page,
    "/forecast/api/data": handle_data,
    "/forecast/api/refresh": handle_refresh,
    "/forecast/api/historical": handle_historical,
    "/forecast/api/bacteria": handle_bacteria,
    "/forecast/api/actuals": handle_actuals,
    "/forecast/api/scorecard": handle_scorecard,
    "/forecast/api/models": handle_models,
    "/forecast/api/stage-builder": handle_stage_builder,
}
POST_ROUTES = {"/forecast/api/refresh-alternative": handle_refresh_alternative}
