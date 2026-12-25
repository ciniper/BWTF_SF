"""Rebuild the Water Quality replay offline, with no writes or remote services."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "features/forecast/src/models"))
import live_comparison as study  # noqa: E402


def test_published_comparison_reproduces_on_matched_zone_days():
    doc = json.loads(study.OUT.read_text())
    model, start, end, rows = study.replay()
    assert doc["model"] == model
    assert doc["policy"] == study.live_policy.VERSION
    assert doc["threshold"] == study.risk_levels.LEVELS[1].lo
    assert [doc["start"], doc["end"]] == [str(start.date()), str(end.date())]
    assert rows.date.between(start, end).all()
    assert set(rows.zone) == set(study.ZONES)
    assert not rows.duplicated(["date", "zone"]).any()
    assert rows.groupby("group").size().to_dict() == {"start": 60, "later": 162, "neighbor": 3}
    assert (rows.v3 >= rows.model).all()
    neighbors = rows[rows.group == "neighbor"]
    assert neighbors.model.equals(neighbors.v3)
    assert (neighbors.v2 != neighbors.model).any()
    assert study.summarize(rows) == doc["groups"]
    assert study.summarize(rows[rows.tier == "T1"])["later"] == doc["post"]
    assert doc["post"]["n"] == 38


def test_cutoff_and_denominators():
    df = study.pd.DataFrame([
        {"date": "2025-10-01", "zone": "ocean", "group": "later", "elevated": 0, "model": .204, "v2": .205, "v3": .205},
        {"date": "2025-10-02", "zone": "ocean", "group": "later", "elevated": 1, "model": .204, "v2": .205, "v3": 1.},
    ])
    result = study.summarize(df)
    assert result["neighbor"]["v3"]["brier"] is None
    assert result["later"]["model"]["under"] == 1 and result["later"]["model"]["over"] == 0
    assert result["later"]["v2"]["under"] == 0 and result["later"]["v2"]["over"] == 1
    assert result["later"]["v3"]["brier"] == round(.205 ** 2 / 2, 4)
    for bad in (study.pd.concat([df, df]), df.assign(v2=None), df.assign(v3=1.1)):
        try:
            study.summarize(bad)
        except ValueError:
            continue
        raise AssertionError("Accepted an invalid matched case")


if __name__ == "__main__":
    test_published_comparison_reproduces_on_matched_zone_days()
    test_cutoff_and_denominators()
    print("PASS Water Quality replay and matched score checks")
