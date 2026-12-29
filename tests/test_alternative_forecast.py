"""Scheduled live registry, isolated candidate engines and snapshot reads."""
import copy
import json
import subprocess
import sys
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
from features.forecast import page
from features.forecast import alternative_forecast as alt
from features.forecast.live_options import candidate, options, served
import make_stages_goldens as G

ECMWF_ID = "ecmwf-t9wind3h-osplit-lt2more-bflags"
GFS_ID = "gfs-t9wind3h-osplit-lt2more-bflags"


def test_five_stages_with_ecmwf_inputs_and_no_promoted_mutation():
    rain, gauges = G.load_fixture_rain()
    ld = alt.ld
    before = copy.deepcopy(ld.LIVE.get_snapshot())
    params_before = dict(ld.METEO_PARAMS)
    hourly = {
        "time": rain.timestamp.dt.strftime("%Y-%m-%dT%H:%M").tolist(),
        "precipitation": (rain.precip_inches * 25.4).tolist(),
        "temperature_2m": [12.] * len(rain),
        "wind_speed_10m": rain.wind_speed_kmh.tolist(),
        "wind_direction_10m": rain.wind_dir_deg.tolist(),
    }
    response = Mock()
    response.json.return_value = {"hourly": hourly}
    with ExitStack() as stack:
        stack.enter_context(patch.object(ld, "_now_local", return_value=G.NOW))
        stack.enter_context(patch.object(ld, "_supabase", None))
        get = stack.enter_context(patch.object(ld.requests, "get", return_value=response))
        stack.enter_context(patch.object(ld.requests, "post", G._fake_acis_post(gauges, ld.ACIS_URL)))
        stack.enter_context(patch.object(alt.CandidateForecast, "_overlay_observed_rain", lambda self, df: df))
        stack.enter_context(patch.object(alt.CandidateForecast, "_fetch_sfpuc", return_value=[]))
        stack.enter_context(patch.object(alt.CandidateForecast, "_fetch_observed_cso", return_value=G.LIVE_ONSETS))
        stack.enter_context(patch.object(alt.CandidateForecast, "_live_corrections_enabled", return_value=(True, "fixture")))
        stack.enter_context(patch.object(alt.CandidateForecast, "_watcher_health", return_value=G.LIVE_HEALTH))
        stack.enter_context(patch.object(alt.CandidateForecast, "_cso_flag_days", return_value=G.LIVE_FLAGS))
        stack.enter_context(patch.object(alt.CandidateForecast, "_sample_flags", return_value=G.LIVE_DATASF))
        stack.enter_context(patch.object(alt.CandidateForecast, "_feed_sample_flags", return_value=G.LIVE_FEED))
        first = alt.compute(ECMWF_ID)
        # Change only the provider's future rain: the fully composed forecast must respond.
        hourly["precipitation"] = [v if t < G.NOW.strftime("%Y-%m-%dT%H:%M") else 20.
                                    for t, v in zip(hourly["time"], hourly["precipitation"])]
        second = alt.compute(ECMWF_ID)
        assert get.call_count == 2  # every scheduled run fetches and computes anew
        assert all(c.kwargs["params"]["models"] == "ecmwf_ifs025" for c in get.call_args_list)
        # A compatible shipped variant needs only a registry row.
        third = alt.compute(GFS_ID)
        assert third["model"]["name"] == GFS_ID and get.call_args.kwargs["params"]["models"] == "gfs_seamless"
    assert first["model"]["name"] == ECMWF_ID and first["model"]["alternative"]
    for result in (first, third):
        today = next(day for day in result["predictions"].values() if day["is_today"])
        assert today["_impact_terms"]
    assert len(first["predictions"]) == 6
    assert any(d["live_corrections"]["stage1"] or d["live_corrections"]["groups"] for d in first["predictions"].values())
    for day in first["predictions"].values():
        assert set(day["stage3_zones"]) == {"ocean", "baker_china", "north", "east"}
        assert all(0 <= v <= 1 for v in day["zones"].values())
        assert "plain" in day
    assert any(first["predictions"][d]["zones"] != second["predictions"][d]["zones"] for d in first["predictions"])
    assert ld.METEO_PARAMS == params_before
    assert ld.LIVE.get_snapshot() == before


def snapshot():
    return {"model": {"name": ECMWF_ID, "lineup": candidate(ECMWF_ID)["lineup"], "alternative": True},
            "predictions": {str(day): {"day_offset": day} for day in range(6)}}


def test_registry_lists_only_compatible_enabled_models_without_loading_snapshots():
    from app.wsgi import app
    rows = [{"model_id": key, "lineup": candidate(key)["lineup"]} for key in (ECMWF_ID, GFS_ID)]
    rows.extend([{"model_id": "../invalid"}, {"model_id": served()["name"]},
                 {"model_id": GFS_ID, "lineup": {}}])
    with patch.object(page.sb, "is_configured", return_value=True), patch.object(page.sb, "select", return_value=rows) as get:
        assert [o["id"] for o in options()] == ["", ECMWF_ID, GFS_ID]
        assert get.call_args.args[1] == {"enabled": "eq.true", "promoted": "eq.false",
                                         "select": "model_id,lineup", "order": "model_id.asc"}
        with app.test_request_context("/forecast"):
            html = page._render_page()
        assert "Alternative · ECMWF" in html and "Alternative · GFS" in html
        assert "Recompute ECMWF" not in html and "dispatch_token" not in html
        get.side_effect = RuntimeError("pre-migration")
        assert [o["id"] for o in options()] == [""]


def test_alternative_read_never_computes_or_writes():
    from app.wsgi import app
    now = page._utcnow()
    snap = snapshot()
    row = {"snapshot": snap, "lineup": snap["model"]["lineup"], "generated_at": page._iso(now)}
    with ExitStack() as stack:
        writes = [stack.enter_context(patch.object(page.sb, fn)) for fn in ("update", "rpc", "insert")]
        stack.enter_context(patch.object(page.feed, "read", return_value=None))
        stack.enter_context(patch.object(page.live_policy, "onsets", return_value={}))
        compute = stack.enter_context(patch.object(alt, "compute"))
        get = stack.enter_context(patch.object(page.sb, "select", return_value=[row]))
        client = app.test_client()
        route = "/forecast/api/alternative"
        for query in ("", "?model=../served", f"?model={ECMWF_ID}&model={ECMWF_ID}"):
            assert client.get(route + query).status_code == 400
        assert client.get(route + "?model=" + served()["name"]).status_code == 404
        get.assert_not_called()
        url = route + "?model=" + ECMWF_ID
        response = client.get(url)
        assert response.json["model"]["name"] == ECMWF_ID and response.headers["Cache-Control"] == "no-store"
        filters = get.call_args.args[1]
        assert filters["enabled"] == "eq.true" and filters["promoted"] == "eq.false"
        assert filters["model_id"] == "eq." + ECMWF_ID
        row["generated_at"] = page._iso(now - timedelta(hours=1))
        assert client.get(url).json["stale_note"]
        row["generated_at"] = page._iso(now - timedelta(hours=4))
        expired = client.get(url).json
        assert expired["forecast_expired"] and not expired["predictions"]
        row["snapshot"] = None
        assert client.get(url).status_code == 503
        get.return_value = []
        assert client.get(url).status_code == 404
        compute.assert_not_called()
        for write in writes:
            write.assert_not_called()


def test_dispatch_is_production_only_single_use_and_scoped_to_one_model():
    from app.wsgi import app
    client = app.test_client()
    path = "/forecast/api/refresh-alternative"
    job = {"model": ECMWF_ID, "token": str(uuid4())}
    previous = {"live_corrections": {"version": "live_v3"},
                "_zone_starts": {str(page._utcnow().astimezone(page._PACIFIC).date()): [next(iter(page.live_policy._BY_ID))]}}
    row = {"lineup": candidate(ECMWF_ID)["lineup"], "snapshot": previous}
    with patch.object(page, "_cache_writable", return_value=False) as production, \
         patch.object(page.sb, "update", side_effect=[[row], [row], []]) as update, \
         patch.object(page.sb, "rpc") as rpc, patch.object(alt, "compute", return_value=snapshot()) as compute:
        assert client.post(path, json=job).status_code == 403
        production.return_value = True
        assert client.post(path, json={"model": ECMWF_ID}).status_code == 400
        update.assert_not_called()
        with patch.object(page.live_policy, "onsets", return_value={}):
            assert client.post(path, json=job).json == {"updated": ECMWF_ID}
        claim, publish = update.call_args_list
        assert claim.args[1]["dispatch_token"] == "eq." + job["token"] and claim.args[2]["dispatch_token"] is None
        assert "dispatched_at" in claim.args[1] and "refresh_started_at.lt." in claim.args[1]["or"]
        assert publish.args[1]["refresh_started_at"] == "eq." + claim.args[2]["refresh_started_at"]
        for call in (claim, publish):
            assert call.args[1]["model_id"] == "eq." + ECMWF_ID and call.args[1]["promoted"] == "eq.false"
        saved = publish.args[2]["snapshot"]
        assert saved["model"] == {**snapshot()["model"], "correction_policy": "live_v3"}
        assert saved["_zone_starts"] == previous["_zone_starts"]
        assert len(saved["predictions"]) == 6
        assert client.post(path, json=job).status_code == 403
        compute.assert_called_once_with(ECMWF_ID)
        rpc.assert_not_called()  # checkpoint trigger only, no promoted side effects


def test_failed_run_keeps_previous_forecast_and_releases_only_its_lock():
    body = json.dumps({"model": ECMWF_ID, "token": str(uuid4())}).encode()
    with patch.object(page, "_cache_writable", return_value=True), \
         patch.object(page.sb, "update", return_value=[{"lineup": candidate(ECMWF_ID)["lineup"]}]) as update, \
         patch.object(alt, "compute", side_effect=RuntimeError("private diagnostics")):
        status, _, data = page.handle_refresh_alternative({}, body)
        assert status == 503 and b"private diagnostics" not in data
        claim, release = update.call_args_list
        assert release.args[1]["refresh_started_at"] == "eq." + claim.args[2]["refresh_started_at"]
        assert release.args[2] == {"refresh_started_at": None}


def test_official_publication_reflects_served_and_is_claim_guarded():
    now = page._utcnow()
    snap = {"model": {"name": served()["name"]}}
    with patch.object(page.sb, "update", return_value=[{}]) as update:
        assert page._store_snapshot(snap, now, registry=True)
        _, where, fields = update.call_args.args
        assert where == {"id": "eq.1", "refresh_started_at": "eq." + page._iso(now)}
        assert fields["lineup"] == served()["lineup"] and fields["model_id"] == served()["name"]
        update.return_value = []
        assert not page._store_snapshot(snap, now, registry=True)
        assert not page._store_snapshot(snapshot(), now, registry=True)


def test_previous_official_model_cannot_be_served_under_new_label():
    row = {"model_id": ECMWF_ID, "snapshot": snapshot(), "generated_at": page._iso(page._utcnow())}
    with patch.object(page.sb, "is_configured", return_value=True), patch.object(page.sb, "select", return_value=[row]):
        assert page._read_row()["snapshot"] is None
        assert row["snapshot"] is not None


def test_migration_preserves_official_grades_and_schedules_candidates_separately():
    sql = (ROOT / "db/migrations/20261216000000_live_model_registry.sql").read_text()
    assert "primary key (forecast_date, slot_hour, model_id)" in sql
    assert "from public.forecast_model_checkpoints where was_promoted" in sql
    assert "where excluded.generated_at < fc.generated_at" in sql
    assert "generated always as (id = 1)" in sql
    assert "cron.schedule('bwtf-forecast-alternatives', '5,35 * * * *'" in sql
    staging = (ROOT / "db/staging.sql").read_text()
    assert "cron.schedule('bwtf-forecast-refresh', '5,35 * * * *'" in staging
    assert "cron.schedule('bwtf-forecast-alternatives', '5,35 * * * *'" in staging
    assert "where enabled and not promoted" in sql and "net.http_post" in sql
    assert "bwtf_record_forecast_change" not in sql and "bwtf-forecast-refresh'" not in sql
    assert "security_invoker = true" in sql
    assert "revoke all on function public.bwtf_refresh_alternatives() from public, anon, authenticated" in sql
    for model_id in (ECMWF_ID, GFS_ID):
        weather = candidate(model_id)["lineup"]["s1"]
        assert f"('{model_id}', '{weather}')" in sql
    assert "'bwtf-forecast-gfs'" in staging.split("perform cron.unschedule")[0]
    for script in (sql, staging):
        assert "cron.schedule('bwtf-forecast-gfs'" not in script
        assert script.count("cron.schedule('bwtf-forecast-alternatives'") == 1


def test_incomplete_inputs_and_shared_artifact_drift_fail_closed():
    engine = alt.CandidateForecast(ECMWF_ID)
    response = Mock()
    response.json.return_value = {"hourly": {"time": ["2026-11-23T12:00"], "precipitation": [None],
                                           "temperature_2m": [12], "wind_speed_10m": [1], "wind_direction_10m": [180]}}
    with patch.object(alt.ld.requests, "get", return_value=response):
        try:
            engine._fetch_open_meteo()
            raise AssertionError("null rain was accepted")
        except ValueError:
            pass
        response.json.return_value["hourly"]["precipitation"] = [0.]
        try:
            engine._fetch_open_meteo()
            raise AssertionError("truncated forecast window was accepted")
        except ValueError:
            pass
    with patch.dict(alt.SHARED_ARTIFACTS, {"thresholds.json": "changed"}):
        try:
            alt.CandidateForecast(ECMWF_ID)
            raise AssertionError("changed artifact was accepted")
        except ValueError:
            pass
    with patch.object(alt.CandidateForecast, "refresh"):
        try:
            alt.compute(ECMWF_ID)
            raise AssertionError("empty forecast was accepted")
        except RuntimeError:
            pass


def test_ecmwf_rounding_only_corrects_trace_negative_rain():
    times = alt.pd.date_range("2026-12-10", periods=312, freq="h")
    rain = [0.] * len(times)
    rain[178:184] = [0.03, -0.03, -0.03, -0.03, -0.05, 1.]
    hourly = {"time": times, "precipitation": rain, "temperature_2m": [-1.] * len(times),
              "wind_speed_10m": [1.] * len(times), "wind_direction_10m": [180.] * len(times)}
    engine = alt.CandidateForecast(ECMWF_ID)
    with patch.object(alt.ld, "_now_local", return_value=times[168]), \
         patch.object(alt.ld, "fetch_hourly_weather", return_value={"hourly": hourly}):
        frame = engine._fetch_open_meteo()
        assert frame.precip_mm.iloc[178:184].tolist() == [0.03, 0., 0., 0., 0., 1.]
        assert frame.precip_inches.iloc[179:183].eq(0).all()
        for model, key, bad in [(ECMWF_ID, "precipitation", -0.051),
                                (ECMWF_ID, "wind_speed_10m", -0.01),
                                (GFS_ID, "precipitation", -0.03)]:
            prior = hourly[key][0]
            hourly[key][0] = bad
            try:
                alt.CandidateForecast(model)._fetch_open_meteo()
                raise AssertionError("invalid weather was accepted")
            except ValueError as exc:
                assert "invalid" in str(exc)
            finally:
                hourly[key][0] = prior


def test_browser_loader_regressions():
    for script in ("test_alternative_forecast_ui.mjs", "test_forecast_outage_ui.mjs"):
        subprocess.run(["node", str(ROOT / "tests" / script)], check=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
