"""T0 grader input (grade_prospective.py, STAGES_DESIGN.md P10 / Part B 28): a start-of-day snapshot (forecast_checkpoints
slot 0) becomes one row per lead × zone, the committed file is checked on read, and the export never runs unconfigured.
No test reads Supabase: scripts/check.sh blanks the keys and everything here uses synthetic snapshots.
Run: venv/bin/python tests/test_grade_prospective.py
"""
from __future__ import annotations

import csv
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "features" / "forecast" / "src" / "models"
for p in (str(ROOT), str(MODELS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import grade_prospective as GP  # noqa: E402

ZONES = ("baker_china", "east", "north", "ocean")


def _snapshot(issue: date, past_day: bool = True) -> dict:
    preds = {}
    for k in range(-1 if past_day else 0, 6):
        d = (issue + timedelta(days=k)).isoformat()
        preds[d] = {"date": d, "day_offset": k, "is_today": k == 0, "zones": {z: round(0.1 * (i + 1) + 0.01 * k, 3) for i, z in enumerate(ZONES)}}
    return {"predictions": preds, "model": {"name": "logit_v1_s2v2", "live_corrections": "live_v2"}, "last_refresh": "x"}


def _write(path: Path, rows: list[dict]) -> Path:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=GP.COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def raises(fn, words: str) -> None:
    try:
        fn()
    except (ValueError, SystemExit) as e:
        assert words in str(e), f"raised {e!r}, expected to mention {words!r}"
        return
    raise AssertionError(f"did not raise ({words})")


def test_t0_starts_the_day_after_the_freeze():
    assert GP.t0_start() == (GP.X.freeze_date() + GP.pd.Timedelta(days=1)).date() == date(2026, 10, 3)


def test_a_first_snapshot_becomes_lead_by_zone_rows():
    issue = GP.t0_start() + timedelta(days=4)
    rows = GP.snapshot_rows(issue.isoformat(), _snapshot(issue), "2026-10-07T07:01:00+00:00")
    assert len(rows) == 6 * len(ZONES)                       # the cached past day is dropped
    assert {r["lead"] for r in rows} == set(range(6)) and {r["zone"] for r in rows} == set(ZONES)
    for r in rows:
        assert r["target_date"] == (issue + timedelta(days=r["lead"])).isoformat()
        assert r["model"] == "icon-w38-osplit-lt2-bflags" and r["corrections"] == "live_v2" and r["issue_date"] == issue.isoformat()
    east_l2 = next(r for r in rows if r["zone"] == "east" and r["lead"] == 2)
    assert abs(east_l2["p"] - 0.22) < 1e-12


def test_public_policy_is_independent_of_the_original_lineup():
    from datetime import datetime, timezone
    from unittest.mock import patch
    from features.forecast import page

    issue = date(2026, 12, 1)
    snap = _snapshot(issue)
    snap["model"].update(stage1="logit_v1", stage2="v2", weather_model="ecmwf_ifs025")
    assert page._grading_snapshot(snap) == snap
    snap["model"]["correction_policy"] = "live_v3"
    snap["live_corrections"] = {"version": "live_v3", "enabled": True}
    for enabled, policy in [(True, "live_v3"), (False, "off")]:
        snap["live_corrections"]["enabled"] = enabled
        with patch.object(page.sb, "rpc") as rpc:
            assert page._record_history(snap, datetime(2026, 12, 1, 8, 5, tzinfo=timezone.utc))
        stored = rpc.call_args.args[1]["p_snapshot"]
        assert stored["model"]["engine"] == snap["model"]
        assert stored["predictions"] == snap["predictions"]
        rows = GP.snapshot_rows(str(issue), stored, "2026-12-01T08:05:00Z")
        assert {r["corrections"] for r in rows} == {policy}
        assert {r["model"] for r in rows} == {"ecmwf-w38-osplit-lt2-bflags"}
    assert snap["model"]["live_corrections"] == "live_v2"


def test_a_row_names_the_lineup_its_stamp_records():
    """Part B 36: a stamp holding its parts names the lineup that made it (the ECMWF days before 2026-09-30 are not
    ICON's set); one holding only a name from before the rename names that set's id."""
    stamp = {"name": "logit_v1_s2v2", "stage1": "logit_v1", "stage2": "v2", "live_corrections": "live_v2"}
    assert GP.stamp_set(stamp) == "icon-w38-osplit-lt2-bflags"                      # no weather model: by its name
    assert GP.stamp_set({**stamp, "weather_model": "ecmwf_ifs025"}) == "ecmwf-w38-osplit-lt2-bflags"
    assert GP.stamp_set({**stamp, "weather_model": "icon_seamless", "live_corrections": "link_zone_v1"}) \
        == "icon-w38-osplit-lt2-lzflags"
    assert GP.stamp_set({"name": "gb_v1"}) == "icon-trees-nosplit-lt1-bflags" and GP.stamp_set({}) is None
    try:
        GP.stamp_set({**stamp, "weather_model": "nam_conus"})
        raise AssertionError("an unknown weather model has no code")
    except KeyError:
        pass


def test_a_day_dated_off_its_lead_raises():
    issue = GP.t0_start()
    snap = _snapshot(issue, past_day=False)
    d1 = (issue + timedelta(days=1)).isoformat()
    snap["predictions"][d1]["date"] = (issue + timedelta(days=2)).isoformat()
    raises(lambda: GP.snapshot_rows(issue.isoformat(), snap, "t"), "lead-1 day is dated")


def test_the_committed_file_is_checked_on_read():
    issue = GP.t0_start() + timedelta(days=1)
    good = GP.snapshot_rows(issue.isoformat(), _snapshot(issue), "t")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        assert GP.rows(tmp / "missing.csv") is None
        df = GP.rows(_write(tmp / "ok.csv", good))
        assert len(df) == len(good) and df["p"].between(0, 1).all()
        early = [dict(r, issue_date=(GP.t0_start() - timedelta(days=1)).isoformat(),
                      target_date=(GP.t0_start() - timedelta(days=1) + timedelta(days=r["lead"])).isoformat()) for r in good]
        raises(lambda: GP.rows(_write(tmp / "early.csv", early)), "on or before the freeze")
        raises(lambda: GP.rows(_write(tmp / "dup.csv", good + good[:1])), "repeated issue day")
        raises(lambda: GP.rows(_write(tmp / "p.csv", [dict(good[0], p=1.5)] + good[1:])), "p outside")
        raises(lambda: GP.rows(_write(tmp / "lead.csv", [dict(good[0], lead=6)] + good[1:])), "lead outside")


def test_the_export_refuses_without_supabase():
    from shared import supabase as sb
    assert not sb.is_configured(), "run through scripts/check.sh, which blanks the Supabase keys"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "t0.csv"
        raises(lambda: GP.export(out), "not configured")
        assert not out.exists()


def test_the_export_reads_the_start_of_day_checkpoint():
    """forecast_checkpoints (023/024): the export asks for slot 0 only, from T0's first day, and writes each
    snapshot's rows stamped with its generation time."""
    from shared import supabase as sb
    issue = GP.t0_start() + timedelta(days=2)
    seen = []

    def fake_select(table, params):
        seen.append((table, params))
        return [{"forecast_date": issue.isoformat(), "generated_at": "2026-10-05T07:05:00+00:00",
                 "snapshot": _snapshot(issue)}]
    orig = sb.is_configured, sb.select
    sb.is_configured, sb.select = (lambda: True), fake_select
    try:
        with tempfile.TemporaryDirectory() as tmp:
            df = GP.rows(GP.export(Path(tmp) / "t0.csv"))
    finally:
        sb.is_configured, sb.select = orig
    table, params = seen[0]
    assert table == "forecast_checkpoints" and params["slot_hour"] == "eq.0"
    assert params["select"] == "forecast_date,generated_at,snapshot"
    assert params["forecast_date"] == f"gte.{GP.t0_start().isoformat()}"
    assert len(df) == 6 * len(ZONES) and set(df["generated_at"]) == {"2026-10-05T07:05:00+00:00"}


def test_comparison_export_separates_models_and_preserves_role_at_issue():
    import export_live_checkpoints as compare
    from unittest.mock import patch
    issue = GP.t0_start()
    ids = ["ecmwf-t9wind3h-osplit-lt2more-bflags", "icon-t9wind3h-osplit-lt2more-bflags"]
    records = []
    for i, model in enumerate(ids):
        snap = _snapshot(issue)
        snap["model"]["name"] = model
        records.append({"forecast_date": issue.isoformat(), "model_id": model, "was_promoted": bool(i),
                        "generated_at": "2026-10-05T13:05:00Z", "snapshot": snap})
    with tempfile.TemporaryDirectory() as tmp, patch.object(compare.sb, "is_configured", return_value=True), \
         patch.object(compare.sb, "select", return_value=records) as read:
        dest = compare.export(Path(tmp), 6)
        table, filters = read.call_args.args
        assert table == "forecast_model_checkpoints" and filters["slot_hour"] == "eq.6"
        for model in ids:
            df = GP.rows(dest / (model + ".csv"))
            assert set(df["model"]) == {model} and len(df) == 6 * len(ZONES)
        with (dest / "_roles.csv").open() as f:
            assert [r["was_promoted"] for r in csv.DictReader(f)] == ["False", "True"]


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
                traceback.print_exc()
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
