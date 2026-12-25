"""Replay independent station evidence alongside the cached forecast."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from features.forecast import sample_evidence as E
from shared import sfpuc_live as L

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/nov20_getcsv_batches.json').read_text())
SOURCES = E.ZONES['ocean'].source_ids
NOW = datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc)  # Nov 20, 4 PM Pacific


def early_at(now=NOW):
    values = {}
    for row in FIXTURE['observations']:
        at = datetime.fromisoformat(row['observed_at'])
        if at <= now:
            values[json.dumps([row['source_code'], row['sample_date'], row['analyte']])] = row['value_raw']
    runtime = {'enabled': True, 'last_success_at': now.isoformat(), 'previous_values': values}
    with patch.object(L, '_read_runtime', return_value=runtime):
        return L.read_evidence_snapshot(now)


def beaches():
    return [{'source': s, 'sample_date_iso': '2026-11-19', 'status': 'safe', 'has_cso': False} for s in SOURCES]


def passing():
    early = early_at()
    for row in early['records']:
        row['data'] = '10'
    return early


def ocean(early, now=NOW, datasf=None):
    return E.build_evidence(datasf or [], early, beaches(), now)["zones"]["ocean"]


def station(early, datasf=None):
    return next(s for s in ocean(early, datasf=datasf)["stations"] if s["source"] == "OCEAN#19_SL")


class RecordedBatchTests(unittest.TestCase):
    def test_original_recorder_snapshots_keep_new_partial_panels_pending(self):
        snapshots = sorted((Path(__file__).resolve().parents[1] / 'docs/discharge-observations/feed').glob('*-getCSV.json'))
        partials = 0
        for path in snapshots:
            recording = json.loads(path.read_text())
            now = datetime.fromisoformat(recording['read_at'])
            values = {}
            for source, days in recording['stations'].items():
                for day in days:
                    collected = datetime.strptime(day['sample_date'], '%m/%d/%y').date().isoformat()
                    for code in L.CODES:
                        values[json.dumps([source, collected, code])] = day.get(code)
            runtime = {'enabled': True, 'last_success_at': now.isoformat(), 'previous_values': values}
            with patch.object(L, '_read_runtime', return_value=runtime):
                early = L.read_evidence_snapshot(now)
            result = E.build_evidence([], early, [], now)
            for zone in result["zones"].values():
                for site in zone["stations"]:
                    if site["pending"] and site["date"]:
                        partials += 1
                        self.assertNotEqual(site["state"], "below_limits", path.name)
        self.assertEqual(len(snapshots), 16)
        self.assertGreater(partials, 0)

    def test_four_observed_batches_are_progressive(self):
        for minute, complete, elevated, pending in [(32, 0, 0, 6), (33, 0, 2, 4), (43, 0, 2, 4), (59, 6, 2, 0)]:
            now = datetime(2026, 11, 20, 23, minute, 1, tzinfo=timezone.utc)
            group = ocean(early_at(now), now)
            self.assertEqual(sum(p["complete"] for p in group["stations"]), complete)
            self.assertEqual(group["counts"], dict(elevated=elevated, partial=pending,
                                                  below_limits=6-elevated-pending, unavailable=0))

    def test_datasf_precedence_is_per_indicator_and_preserves_duplicates(self):
        record = {"source": "OCEAN#19_SL", "sample_date": "2026-11-19", "analyte": "ENTERO", "data": "10"}
        site = station(early_at(), [record])
        self.assertEqual(site["indicators"]["ENTERO"], [{"raw": "10", "source": "datasf"}])
        self.assertEqual(site["indicators"]["COLI_FECAL"][0]["source"], "getcsv")
        self.assertEqual(site["state"], "elevated")  # fecal and total still exceed independently
        self.assertEqual(station(passing(), [record])["state"], "below_limits")
        duplicate = station(passing(), [record, dict(record, data="800")])
        self.assertEqual(duplicate["state"], "elevated")
        self.assertEqual(len(duplicate["indicators"]["ENTERO"]), 2)
        self.assertEqual(station(early_at(), [dict(record, data="NaN")])["indicators"]["ENTERO"][0]["source"], "getcsv")

    def test_revisions_withdrawals_and_expiry_do_not_resurrect_old_passes(self):
        early = passing()
        self.assertEqual(ocean(early)["counts"]["below_limits"], 6)
        value = next(r for r in early["records"] if r["source"] == "OCEAN#19_SL" and r["analyte"] == "ENTERO")
        value["data"] = "500"
        self.assertEqual(station(early)["state"], "elevated")
        early["records"].remove(value)
        self.assertEqual(station(early)["state"], "partial")
        self.assertEqual(ocean(early, NOW + L.MAX_AGE)["counts"]["below_limits"], 5)
        self.assertEqual(ocean(early, NOW + L.MAX_AGE + timedelta(microseconds=1))["counts"]["partial"], 6)
        for state in ("paused", "unavailable", "stale"):
            site = station(dict(early, state=state))
            self.assertFalse(site["indicators"])
            self.assertEqual(site["state"], "partial")
        early["checked_at"] = (NOW + timedelta(seconds=1)).isoformat()
        self.assertFalse(station(early)["indicators"])

    def test_blank_or_newer_collection_prevents_cross_date_fill(self):
        runtime = {"enabled": True, "last_success_at": NOW.isoformat(), "previous_values": {
            json.dumps(["OCEAN#19_SL", "2026-11-20", "ENTERO"]): None}}
        with patch.object(L, "_read_runtime", return_value=runtime):
            evidence = L.read_evidence_snapshot(NOW)
        self.assertEqual(evidence["records"], [])
        site = station(evidence, [{**r, "early": False} for r in passing()["records"]])
        self.assertEqual(site["date"], "2026-11-20")
        self.assertEqual(site["state"], "partial")
        early = early_at()
        early["known_dates"]["OCEAN#19_SL"] = "2026-11-20"
        self.assertEqual(station(early)["previous_elevated"], "2026-11-19")

    def test_ratio_qualifiers_and_duplicate_results(self):
        def rows(total='1200', fecal='200', entero='10'):
            return [{'analyte': c, 'data': v} for c, v in [('COLI_TOTAL', total), ('COLI_FECAL', fecal), ('ENTERO', entero)]]
        self.assertEqual(E.station_panel(rows())['state'], 'elevated')
        self.assertEqual(E.station_panel(rows(fecal='50'))['state'], 'below_limits')
        self.assertEqual(E.station_panel(rows(fecal='>50'))['state'], 'partial')
        self.assertEqual(E.station_panel(rows(fecal='50', entero='>104'))['state'], 'elevated')
        self.assertEqual(E.station_panel(rows(fecal='<50', entero='<10'))['state'], 'below_limits')
        self.assertEqual(E.station_panel(rows(fecal='50')+[{'analyte': 'ENTERO', 'data': '600'}])['state'], 'elevated')

    def test_tab_expiry_removes_only_early_readings(self):
        record = {"source": "OCEAN#19_SL", "sample_date": "2026-11-19", "analyte": "ENTERO", "data": "123"}
        early = early_at()
        with patch.object(E, "published_rows", return_value=[record]), patch.object(E, "now_utc", return_value=NOW), \
             patch.object(L, "read_evidence_snapshot", return_value=early):
            labs = E.read(beaches())
        self.assertEqual(labs["expires_in"], 360)
        fallback = labs["published_only"]
        self.assertEqual(fallback["state"], "stale")
        self.assertEqual(fallback["zones"]["ocean"]["counts"]["elevated"], 1)
        self.assertNotIn('"source": "getcsv"', json.dumps(fallback))

    def test_published_data_cached_with_short_failure_retry(self):
        from unittest.mock import Mock
        response = Mock()
        response.json.return_value = [{"data": "10"}, {"data": "500"}]
        with patch.object(E, "_UNTIL", 0), patch.object(E, "_DATASF", None), \
             patch.object(E.requests, "get", return_value=response) as get, patch.object(E.time, "monotonic", return_value=1) as clock:
            self.assertEqual(len(E.published_rows(NOW.date())), 2)
            self.assertEqual(E.published_rows(NOW.date()), response.json.return_value)
            get.assert_called_once()
            get.side_effect = E.requests.Timeout()
            clock.return_value = 181
            self.assertIsNone(E.published_rows(NOW.date()))
            self.assertEqual(E._UNTIL, 211)

    def test_api_today_and_forecast_share_model_through_every_batch(self):
        from app import landing
        from features.forecast import page
        day = {"is_today": True, "date": "2026-11-20", "day_offset": 0, "zones": {"ocean": .45},
               "plain": {"zones": {"ocean": .784, "baker_china": .32}, "stage3_zones": {"baker_china": .32, "ocean": .42}}}
        row = {"snapshot": {"predictions": {day["date"]: day}}, "generated_at": (NOW - timedelta(minutes=30)).isoformat()}
        original = copy.deepcopy(row)
        batches = [early_at(), passing(), dict(passing(), state="paused"), dict(passing(), state="unavailable"),
                   dict(passing(), checked_at=(NOW-timedelta(minutes=7)).isoformat())]
        with patch.object(page, "_read_row", return_value=row), patch.object(page.feed, "read", return_value=None), \
             patch.object(page.live_policy, "onsets", return_value={"2026-11-20": ["4608"]}), patch.object(page, "_utcnow", return_value=NOW), \
             patch.object(E, "now_utc", return_value=NOW), patch.object(E, "published_rows", return_value=[]), \
             patch.object(L, "read_evidence_snapshot") as read:
            for i, batch in enumerate(batches):
                read.return_value = batch
                body = json.loads(page.handle_data({}, b"")[2])
                result = body["predictions"][day["date"]]
                self.assertEqual(result["stage3_zones"], {"baker_china": 1, "ocean": .42})
                self.assertEqual(result["zones"], {"ocean": .784, "baker_china": 1.})
                self.assertEqual(landing._forecast_risks()["zones"], {"ocean": 78, "baker_china": 100})
                labs = body["lab_evidence"]
                self.assertEqual(labs["zones"]["ocean"]["counts"]["elevated"], 2 if i == 0 else 0)
                self.assertEqual(row, original)
            read.side_effect = TimeoutError
            body = json.loads(page.handle_data({}, b"")[2])
            self.assertEqual(body["lab_evidence"]["state"], "unavailable")
            self.assertEqual(body["predictions"][day["date"]]["zones"]["ocean"], .784)


if __name__ == "__main__":
    unittest.main()
