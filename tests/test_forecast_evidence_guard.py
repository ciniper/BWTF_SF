"""The same unmodified model score survives old caches, rollovers and feed outages."""
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import landing
from features.forecast import live_policy, page

NOW = datetime(2026, 11, 21, 7, 58, tzinfo=timezone.utc)
FIXTURE = json.loads((Path(__file__).parent / 'fixtures/nov20_getcsv_batches.json').read_text())


@pytest.fixture(autouse=True)
def no_lab_network():
    with patch.object(page.sample_evidence, "read", return_value=None):
        yield


def row():
    predictions = {}
    for i, key in enumerate(("2026-11-20", "2026-11-21")):
        predictions[key] = dict(date=key, is_today=i == 0, day_offset=i, zones={"ocean": .45, "east": .8},
            live_corrections={"groups": {"Ocean Beach": {"rule": "sample_clean_cap"}}},
            stage3_zones={"ocean": .73, "baker_china": .74}, observed_cso=["westside"],
            plain={"zones": {"ocean": .78 - i * .3, "east": .15}, "stage3_zones": {"ocean": .3, "baker_china": .2}})
    return {"generated_at": NOW.isoformat(), "snapshot": {"predictions": predictions,
            "beach_status": [{"source": "OCEAN#19_SL", "has_cso": True}]}}


def test_fresh_expired_and_missing_status_are_independent_of_both_scores():
    cache = row()
    original = copy.deepcopy(cache)
    stations = [SimpleNamespace(station_id=x["station_id"], station_name=x["raw_last"]["stationname"],
                                status="posted", has_cso=False) for x in FIXTURE["map_days"]]
    with patch.object(page, "_read_row", return_value=cache), patch.object(page, "_utcnow", return_value=NOW), \
         patch.object(live_policy, "onsets", return_value={"2026-11-20": ["4608"]}), patch.object(page.feed, "read") as read:
        for age in (0, 899, 900, -1, None):
            read.return_value = None if age is None else SimpleNamespace(
                stations=stations, checked_at=NOW - timedelta(seconds=age))
            out = page._with_meta(cache["snapshot"], NOW)
            assert bool(out["beach_status"]) == (age in (0, 899))
            today = out["predictions"]["2026-11-20"]
            assert today["stage3_zones"] == {"ocean": .3, "baker_china": 1.}
            assert today["zones"] == {"ocean": .78, "east": .15}
            assert landing._forecast_risks()["zones"] == {"ocean": 78, "east": 15}
            assert "groups" not in today["live_corrections"]
            assert page._fingerprint(out) != page._fingerprint(cache["snapshot"])
    assert cache == original


def test_pacific_midnight_and_expiry_are_consistent():
    cache = row()
    with patch.object(page, "_read_row", return_value=cache), patch.object(page.feed, "read", return_value=None), \
         patch.object(live_policy, "onsets", return_value={}), patch.object(page, "_utcnow") as clock:
        clock.return_value = NOW + timedelta(minutes=2)
        out = page._with_meta(cache["snapshot"], NOW)
        assert list(out["predictions"]) == ["2026-11-21"]
        assert out["predictions"]["2026-11-21"]["stage3_zones"]["baker_china"] == .2
        assert landing._forecast_risks()["zones"]["ocean"] == 48
        assert "48%" in landing._fact_forecast()
        clock.return_value = NOW + timedelta(hours=4)
        assert page._with_meta(cache["snapshot"], NOW)["forecast_expired"]
        assert not landing._forecast_risks() and not landing._fact_forecast()


def test_refresh_records_a_fixed_comparison_but_re_reads_only_change_the_display():
    raw = row()["snapshot"]
    raw["live_corrections"] = {"enabled": True, "version": "live_v2"}
    for model in ("icon", "ecmwf"):
        raw["model"] = {"name": model, "weather_model": model}
        engine = SimpleNamespace(LIVE=SimpleNamespace(refresh=lambda: None, get_snapshot=lambda: raw))
        with patch.object(page, "_engine", engine), patch.object(page, "_cache_writable", return_value=True), \
             patch.object(page, "_store_snapshot", return_value=True) as write, patch.object(page, "_record_history") as history, \
             patch.object(page, "_record_change"), patch.object(page, "_mirror_samples"), patch.object(page, "_poll_deliveries"), \
             patch.object(page, "_utcnow", return_value=NOW), patch.object(page.feed, "read", side_effect=TimeoutError), \
             patch.object(live_policy, "onsets", side_effect=[{}, {"2026-11-20": ["4608"]}]):
            body = json.loads(page._compute_and_store({}, NOW)[2])
        frozen = history.call_args.args[0]
        assert frozen == write.call_args.args[0]
        assert frozen["model"]["weather_model"] == model
        key = "2026-11-20"
        assert frozen["experimental"]["days"][key]["zones"]["ocean"] == .45
        assert frozen["predictions"][key]["zones"]["ocean"] == body["predictions"][key]["zones"]["ocean"] == .78
        assert frozen["predictions"][key]["stage3_zones"]["baker_china"] == .2
        assert body["predictions"][key]["stage3_zones"] == {"ocean": .3, "baker_china": 1.}
        assert "experimental" not in body and not body["beach_status"]
        assert raw["predictions"][key]["zones"]["ocean"] == .45
