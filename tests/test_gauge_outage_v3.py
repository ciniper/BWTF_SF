"""gauge_outage_v3: a dead SF Oceanside day reads SFPUC's own SMR total for the same gauge (data/raw/sfpuc_osp_daily.csv),
then MRMS, then the other gauge (SFPUC_GAUGES_PLAN.md §4; the file comes from collectors/csd_ciwqs/smr_rain.py)."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "features" / "forecast" / "src" / "models"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import rain_features as RF  # noqa: E402
import stages_entries as E  # noqa: E402
import train_v4 as T  # noqa: E402
from shared import lineup as LU  # noqa: E402

V1, V2, V3 = RF.GAUGE_OUTAGE_RULE["name"], RF.GAUGE_OUTAGE_V2["name"], RF.GAUGE_OUTAGE_V3["name"]


def _smr() -> pd.Series:
    s = pd.read_csv(T.SMR_OSP_CSV, parse_dates=["date"])
    assert list(s.columns) == ["date", "precip_inches", "source_file", "page", "attachment_id", "method"], list(s.columns)
    assert s.date.is_monotonic_increasing and s.date.is_unique
    return s.set_index("date")["precip_inches"]


def test_the_file_is_the_gauges_own_record():
    """Outside NOAA's dead runs the SMR column and NOAA's SF Oceanside are the same instrument: identical on all but a
    few dozen days (a day booked late, a reading SFPUC zeroed), and the report never has a gap of its own."""
    smr = _smr()
    assert smr.index.min() == pd.Timestamp("2018-01-01") and len(smr) >= 3100 and smr.between(0, 10).all()
    noaa = pd.read_csv(T.RAW_DIR / "historical_rain.csv", parse_dates=["date"]).pivot_table(index="date", columns="rain_station_name", values="precip_inches")
    runs = [r for r in RF.find_gauge_outages(noaa.reset_index()) if r["gauge"] == T.SMR_GAUGE]
    assert len(runs) >= 8
    dead = pd.Series(False, index=noaa.index)
    for r in runs:
        dead.loc[r["start"]:r["end"]] = True
    both = noaa[T.SMR_GAUGE].to_frame("noaa").join(smr.rename("smr"), how="inner").dropna()   # NOAA's own gaps aside
    alive = both[~dead.reindex(both.index)]
    same = ((alive.noaa - alive.smr).abs() <= 0.005).mean()
    assert same > 0.95, same
    # inside the dead runs NOAA reads 0.00 and the report has the rain (Jan 2019: 5.19 in)
    assert noaa.loc["2019-01", T.SMR_GAUGE].sum() == 0 and abs(smr.loc["2019-01"].sum() - 5.19) < 0.01
    assert abs(smr.loc["2026-02"].sum() - 4.39) < 0.01 and abs(smr.loc["2018-02"].sum() - 0.45) < 0.01   # the hand-read month


def test_the_rule_fills_from_the_report_first():
    assert V3 in RF.INPUT_RULES_KNOWN and RF.masks_outages([V3]) and RF.GAUGE_OUTAGE_V3["runs"] == V1
    assert RF.INPUT_RULES_LIVE == [V1] and RF.INPUT_RULES_SERVABLE == (V1, V3)       # the live page applies v1; v3 may be promoted
    import promote as PR
    PR.check_servable({"name": "x", "input_rules": [V3]})                            # accepted
    try:
        PR.check_servable({"name": "x", "input_rules": [V2]})
    except SystemExit:
        pass
    else:
        raise AssertionError("v2 accepted")
    assert E._rules([V3]) == (V3,)
    for bad in ([V1, V3], [V2, V3]):
        try:
            E._rules(bad)
        except (KeyError, ValueError):
            continue
        raise AssertionError(f"{bad} accepted")
    raw, _ = T.rain_series(T.SMR_GAUGE, None)
    v1, _ = T.rain_series(T.SMR_GAUGE, [V1])
    v3, note = T.rain_series(T.SMR_GAUGE, [V3])
    smr = _smr()
    jan = pd.date_range("2018-12-25", "2019-01-31")
    assert (raw.loc[jan] == 0).all() and (v1.loc[jan] == T.rain_series("SF Downtown")[0].loc[jan]).all()
    assert (v3.loc[jan] == smr.loc[jan]).all()
    assert note["filled_from_smr"] > 300 and note["filled_from_other_gauge"] < 20
    # days outside the runs are untouched: v3 equals the raw record wherever NOAA had a value
    have = raw.index[pd.read_csv(T.RAW_DIR / "historical_rain.csv", parse_dates=["date"]).pivot_table(
        index="date", columns="rain_station_name", values="precip_inches")[T.SMR_GAUGE].notna()]
    untouched = [d for d in have if d not in set(jan)]
    assert (v3.loc[untouched].sub(v1.loc[untouched]).abs() <= 1e-9).mean() > 0.85   # v1's other masked runs differ, nothing else
    # the mean the Westside and Southeast models read: Jan 6 2019 (a 39 MG discharge day) with its rain back
    avg_raw, _ = T.rain_series("avg", None)
    avg_v3, _ = T.rain_series("avg", [V3])
    assert round(float(avg_raw.loc["2019-01-06"]), 2) == 0.64 and round(float(avg_v3.loc["2019-01-06"]), 2) == 1.36


def test_the_rule_is_stage_ones_part():
    assert LU.s1_part("icon_seamless", V3) == "icon_seamless_smrfill" and LU.rain_rule_of("icon_seamless_smrfill") == V3
    assert LU.weather_of("icon_seamless_smrfill") == "icon_seamless" and LU.code("s1", "icon_seamless_smrfill") == "iconsmr"
    import train_terms as TT
    assert TT.FILLS["smrfill"] == V3 and "smrfill" in TT.FILL_WORDS
    assert TT.set_name(8, "s2v2d10", "max3h", "smrfill") == "iconsmr-t9wind3h-osplit-lt2more-bflags"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
