"""Zone-first Stage 5 compared with direct post-split model composition."""
import json
import sys
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import landing
from features.forecast import live_dashboard as ld, live_policy as policy, page, public_engine
from shared.clock import PACIFIC
from shared.zones import ZONES

DAY = date(2026, 11, 24)
ONE = timedelta(days=1)
NOW = datetime(2026, 11, 24, 23, 58, tzinfo=PACIFIC)


def history(day, active=()):
    return [{"day": str(day), "station_id": sid, "status_max": "cso" if sid in active else "posted"}
            for sid in policy.ZONE_OF_STATION]


def test_recorded_november_zone_days_and_real_transitions():
    # Pacific feed_station_days CSO maxima and alert_log transitions, Nov 2026.
    # A fresh station at Ocean or East on the 18th was inside a continuing zone posting.
    d = date(2026, 11, 18)
    rows = history(d-ONE, {"4601", "4603", "4605", "4619"})
    starts = policy.zone_starts({d: {"4608", "4601", "4603", "4605", "4618", "4620", "4615",
                                    "4613", "4617", "4612", "4614"}}, rows)
    assert starts == {str(d): ["4608", "4612", "4613", "4614"]}
    # West remained posted through Nov 27. A zone-clear day on Nov 28 permits a new start.
    rows = history(DAY-ONE) + history(DAY, {"4608", "4612", "4614"})
    rows += history(DAY+4*ONE, {"4619"})
    assert policy.zone_starts({DAY: {"4608", "4612", "4614"}, DAY+ONE: {"4619", "4620"},
                               DAY+5*ONE: {"4608"}}, rows) == {
        "2026-11-24": ["4608", "4612", "4614"], "2026-11-25": ["4619", "4620"],
        "2026-11-29": ["4608"]}


def test_continuation_station_changes_clear_day_and_incomplete_coverage():
    rows = history(DAY-ONE) + history(DAY, {"4608"}) + history(DAY+ONE, {"4609"})
    transitions = {DAY: {"4608"}, DAY+ONE: {"4609", "4602"}, DAY+2*ONE: {"4610"}}
    assert policy.zone_starts(transitions, rows) == {str(DAY): ["4608"], str(DAY+ONE): ["4602"]}
    missing = [r for r in history(DAY-ONE) if r["station_id"] != "4610"]
    assert policy.zone_starts({DAY: {"4608", "4603"}}, missing) == {str(DAY): ["4603"]}
    assert policy.zone_starts({DAY: {"4608"}}, []) == {}
    assert policy.zone_starts({}, history(DAY, {"4608"})) == {}


def test_ocean_restarts_after_december_28_morning_clearance():
    old, new = date(2026, 12, 26), date(2026, 12, 29)
    stations = {"4601", "4603", "4605"}
    prior = history(new-ONE, stations)
    for row in prior:
        row["status_last"] = "ok"
    rows = history(old-ONE) + prior
    log = [{"created_at": stamp, "results": {"transitions": [
        {"station_id": sid, "from": "posted", "to": "cso"} for sid in stations]}}
           for stamp in ("2026-12-26T19:31:00Z", "2026-12-30T04:05:00Z")]
    now = datetime(2026, 12, 29, 22, tzinfo=PACIFIC)
    with patch.object(policy.sb, "is_configured", return_value=True), \
         patch.object(policy.sb, "select", side_effect=[log, rows]) as select:
        starts = policy.onsets(now)
    assert starts == {str(old): sorted(stations), str(new): sorted(stations)}
    assert "status_last" in select.call_args.args[1]["select"]

    engine, dates, probs, vols = model_case()
    raw = snapshot(engine, [new + (d - DAY) for d in dates], probs, vols)
    with patch.object(policy, "onsets", return_value=starts):
        days = policy.public_snapshot(raw, now, live=True)["predictions"]
    today = days[str(new)]
    assert today["zones"]["ocean"] == today["stage3_zones"]["ocean"] == 1.
    assert today["water_quality_advisories"]["ocean"]["dates"] == [str(new)]
    assert str(new) in days[str(new+ONE)]["water_quality_advisories"]["ocean"]["dates"]

    # One continuing sign anywhere in the zone still blocks the restart.
    next(r for r in prior if r["station_id"] == "4601")["status_last"] = "cso"
    assert policy.zone_starts({new: stations}, rows) == {}


def test_previous_day_onset_must_have_evidence_of_clearance():
    rows = history(DAY, {"4603"})
    transitions = {DAY: {"4603"}, DAY+ONE: {"4605"}}
    station = next(r for r in rows if r["station_id"] == "4603")
    assert policy.zone_starts(transitions, rows) == {}
    station["status_last"] = "posted"  # Routine bacteria posting remains.
    assert policy.zone_starts(transitions, rows) == {str(DAY+ONE): ["4605"]}
    station["status_max"] = "posted"  # Summary missed the logged flag entirely.
    assert policy.zone_starts(transitions, rows) == {}


def test_dogpatch_carrier_blocks_east_not_north():
    rows = history(DAY-ONE, {"4613"})
    next(r for r in rows if r["station_id"] == "4613")["last_cso"] = "BAY#211_SL"
    assert policy.zone_starts({DAY: {"4612", "4619"}}, rows) == {str(DAY): ["4612"]}


@pytest.mark.parametrize("day", [date(2026, 3, 8), date(2026, 11, 1)])
def test_pacific_report_day_across_dst(day):
    start = datetime.combine(day, datetime.min.time(), PACIFIC)
    now = start + ONE - timedelta(seconds=1)
    stamps = [start-timedelta(seconds=1), start, now, now+timedelta(seconds=1)]
    log = [{"created_at": dt.astimezone(timezone.utc).isoformat(),
            "results": {"transitions": [{"station_id": str(4607+i), "to": "cso"}]}}
           for i, dt in enumerate(stamps)]
    assert policy._transitions(log, start, now) == {day: {"4608", "4609"}}


def model_case():
    engine = public_engine.LIVE
    dates = [DAY+i*ONE for i in range(-7, 6)]
    probs = [dict.fromkeys(ld._GEO.keys, 0.) for d in dates]
    vols = deepcopy(probs)
    probs[7]["westside"], vols[7]["westside"] = .8, 5.
    return engine, dates, probs, vols


def snapshot(engine, dates, probs, vols):
    comp = engine._compose_run(probs, vols, dates)
    terms = public_engine.impact_terms(engine, probs, vols, dates)
    data = {}
    for i, d in enumerate(dates[7:]):
        stamp = pd.Timestamp(d)
        plain = ld._C.payload_blocks(ld._GEO, engine.specs["s4"], comp, stamp)
        plain.update(stage3_zones=comp.s3.zone_p.loc[stamp].to_dict(), discharge_probs=probs[7+i])
        data[str(d)] = dict(date=str(d), is_today=i == 0, day_offset=i, plain=plain, **plain)
    data[str(dates[7])]["_impact_terms"] = terms
    return {"predictions": data, "live_corrections": {"enabled": True}}


def test_first_day_linger_midnight_outages_today_and_fixed_checkpoint():
    raw = snapshot(*model_case())
    saved = deepcopy(raw)
    with patch.object(policy, "onsets", return_value={str(DAY): ["4608"]}):
        snap = json.loads(json.dumps(policy.checkpoint(raw, NOW)))
    assert raw == saved
    assert "_impact_terms" in snap
    expected = deepcopy(snap)
    with patch.object(policy, "onsets", return_value={}), patch.object(page.feed, "read", return_value=None), \
         patch.object(page.sample_evidence, "read", return_value=None), patch.object(page, "_utcnow") as clock, \
         patch.object(page, "_read_row", return_value={"snapshot": snap, "generated_at": NOW.isoformat()}):
        clock.return_value = NOW
        live = page._with_meta(snap, NOW)
        assert not {"experimental", "_zone_starts", "_impact_terms"} & live.keys()
        d = live["predictions"][str(DAY)]
        assert d["plain"]["zones"]["baker_china"] == .643
        assert d["zones"]["baker_china"] == d["stage3_zones"]["baker_china"] == 1
        assert d["zones"]["ocean"] == d["plain"]["zones"]["ocean"] == .617
        assert d["stage3_zones"]["ocean"] == d["plain"]["stage3_zones"]["ocean"]
        assert landing._forecast_risks()["zones"]["baker_china"] == 100
        assert landing._forecast_risks()["advisories"] == {"baker_china": "New Sewage Discharge"}
        clock.return_value = NOW+timedelta(minutes=4)
        d = page._with_meta(snap, NOW)["predictions"][str(DAY+ONE)]
        assert d["is_today"] and d["stage3_zones"]["baker_china"] == 0
        assert d["zones"]["baker_china"] == .299 and d["plain"]["zones"]["baker_china"] == .192
        assert d["zones"]["ocean"] == d["plain"]["zones"]["ocean"] == .316
        assert d["water_quality_advisories"]["baker_china"]["dates"] == ["2026-11-24"]
        assert landing._forecast_risks()["zones"]["baker_china"] == 30
        assert "Lingering Sewage Discharge Effect" == landing._forecast_risks()["advisories"]["baker_china"]
        clock.return_value = NOW+timedelta(hours=4)
        assert not landing._forecast_risks()
    assert snap == expected


@pytest.mark.parametrize("ids", [["4608"], ["4603"], ["4614"], ["4612"], ["4618"], ["4620"],
                                 ["4608", "4609", "4612", "4614", "4618", "4620"]])
def test_exact_impact_composition_and_zone_isolation(ids):
    engine, dates, p, v = model_case()
    for i in range(len(dates)):
        p[i] = dict.fromkeys(ld._GEO.keys, .27 if i % 2 else .05)
        v[i] = dict.fromkeys(ld._GEO.keys, 1.25 if i % 3 else 35.)
    raw = snapshot(engine, dates, p, v)
    starts = {str(dates[i]): ids for i in [0, 4, 7]}
    with patch.object(policy, "onsets", return_value=starts):
        actual = policy.checkpoint(raw, NOW)["predictions"]
    comp = engine._compose_run(p, v, dates)
    hist = comp.s3.history(engine.specs["s4"])
    moved = hist.p.copy()
    for link in ld._GEO.links:
        if set(link.stations).intersection(ids):
            moved.loc[pd.to_datetime(list(starts)), link.id] = 1.
    expected = ld._C.out(ld._GEO, engine.specs["s4"], ld._C.History(moved, hist.v))
    affected = {policy.ZONE_OF_STATION[s] for s in ids}
    for key, day in actual.items():
        assert day["zones"] == expected.zone.loc[key].to_dict()
        for link in ld._GEO.links:
            assert day["impact_groups"][link.legacy_group] == expected.unit.at[pd.Timestamp(key), link.id]
        for z in set(ZONES) - affected:
            assert day["zones"][z] == day["plain"]["zones"][z]
        if key != str(DAY):
            assert day["stage3_zones"] == day["plain"]["stage3_zones"]
            assert not day["stage3_observations"]
        assert day["predictions"]["citywide"] == max(day["zones"].values())
        assert day["discharge_probs"] == day["plain"]["discharge_probs"]


def test_live_after_checkpoint_then_expiry_and_disabled_switch():
    snap = snapshot(*model_case())
    with patch.object(policy, "onsets", return_value={}):
        stored = policy.checkpoint(snap, NOW)
    with patch.object(policy, "onsets", return_value={str(DAY): ["4608"]}):
        late = policy.public_snapshot(stored, NOW, live=True)
    assert stored["predictions"][str(DAY)]["zones"]["baker_china"] == .643
    assert late["predictions"][str(DAY)]["zones"]["baker_china"] == 1.
    assert late["predictions"][str(DAY+ONE)]["zones"]["baker_china"] == .299
    stored["live_corrections"]["enabled"] = False
    with patch.object(policy, "onsets", side_effect=AssertionError("disabled")):
        off = policy.public_snapshot(stored, NOW, live=True)
    assert all(d["zones"] == d["plain"]["zones"] for d in off["predictions"].values())
    stored["live_corrections"]["enabled"] = True
    with patch.object(policy, "onsets", return_value={str(DAY-8*ONE): ["4608"]}):
        old = policy.public_snapshot(stored, NOW, live=True)
    assert all(d["zones"] == d["plain"]["zones"] for d in old["predictions"].values())


def test_refresh_keeps_verified_dates_during_outage_and_partial_history():
    raw = snapshot(*model_case())
    with patch.object(policy, "onsets", return_value={str(DAY): ["4608"]}):
        first = policy.checkpoint(raw, NOW)
    with patch.object(policy.sb, "is_configured", return_value=True), \
         patch.object(policy.sb, "select", side_effect=TimeoutError):
        refreshed = policy.checkpoint(raw, NOW+timedelta(minutes=5), previous=first)
    tomorrow = refreshed["predictions"][str(DAY+ONE)]
    assert tomorrow["zones"]["baker_china"] == .299
    assert tomorrow["stage3_zones"] == tomorrow["plain"]["stage3_zones"]
    with patch.object(policy, "onsets", return_value={str(DAY): ["4603"]}):
        partial = policy.checkpoint(raw, NOW, previous=first)
        first["live_corrections"]["version"] = "earlier"
        upgraded = policy.checkpoint(raw, NOW, previous=first)
    assert partial["_zone_starts"] == {str(DAY): ["4603", "4608"]}
    assert upgraded["_zone_starts"] == {str(DAY): ["4603"]}


def test_old_cache_can_show_new_sign_but_never_invents_a_lag():
    raw = snapshot(*model_case())
    raw["predictions"][str(DAY)].pop("_impact_terms")
    with patch.object(policy, "onsets", return_value={str(DAY): ["4608"]}):
        days = policy.public_snapshot(raw, NOW, live=True)["predictions"]
    assert days[str(DAY)]["zones"]["baker_china"] == 1.
    tomorrow = days[str(DAY+ONE)]
    assert tomorrow["zones"] == tomorrow["plain"]["zones"]
    assert tomorrow["water_quality_advisories"] == {}


def test_cleared_carrier_with_no_outfall_code_cannot_prove_zone_clear():
    rows = history(DAY-ONE, {"4613"})
    assert policy.zone_starts({DAY: {"4612", "4619", "4608"}}, rows) == {str(DAY): ["4608"]}


def test_first_refresh_upgrades_the_old_cache_without_relabeling_the_benchmark():
    raw = snapshot(*model_case())
    raw["live_corrections"]["version"] = "live_v2"
    previous = deepcopy(raw)
    previous["predictions"][str(DAY)].pop("_impact_terms")
    row = {"id": 1, "generated_at": NOW.isoformat(), "snapshot": previous}

    def update(table, filters, values):
        assert table == "forecast_predictions" and filters["id"] == "eq.1"
        row.update(deepcopy(values))
        return [row]

    def read_tomorrow(response):
        assert response[0] == 200
        doc = json.loads(response[2])
        assert not {"_impact_terms", "_zone_starts", "experimental"} & doc.keys()
        assert doc["live_corrections"]["version"] == doc["model"]["correction_policy"] == "live_v3"
        assert doc["predictions"][str(DAY)]["zones"]["baker_china"] == 1.
        day = doc["predictions"][str(DAY+ONE)]
        assert day["zones"]["ocean"] == day["plain"]["zones"]["ocean"] == .316
        assert day["stage3_zones"]["baker_china"] == 0.
        return day["zones"]["baker_china"]

    with patch.object(page, "_engine") as engine, patch.object(page, "_utcnow", return_value=NOW), \
         patch.object(page, "_read_row", side_effect=lambda: deepcopy(row)), \
         patch.object(page, "_cache_writable", return_value=True), patch.object(page.sb, "update", side_effect=update), \
         patch.object(page.sb, "rpc"), patch.object(page, "_mirror_samples"), patch.object(page, "_poll_deliveries"), \
         patch.object(page.feed, "read", return_value=None), patch.object(page.sample_evidence, "read", return_value=None), \
         patch.object(policy, "onsets", return_value={str(DAY): ["4608"]}):
        engine.LIVE.get_snapshot.return_value = raw
        assert read_tomorrow(page.handle_data({}, None)) == .192
        assert read_tomorrow(page.handle_refresh({}, None)) == .299
        assert read_tomorrow(page.handle_data({}, None)) == .299
        engine.LIVE.refresh.assert_called_once()
        assert row["snapshot"]["experimental"]["policy"] == "live_v2"
        assert row["snapshot"]["_impact_terms"]
        assert row["snapshot"]["_zone_starts"] == {str(DAY): ["4608"]}
        assert landing._forecast_risks()["zones"]["baker_china"] == 100
