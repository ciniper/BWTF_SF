"""Station evidence stays local in SewerCast and Water Quality Forecast."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))
from threading import Lock
from datetime import datetime, timezone
from features.forecast import live_policy as policy, public_engine
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
import pandas as pd
import test_live_rules as R
from features.forecast import live_dashboard as ld

class ObservedDischargeTests(unittest.TestCase):
    def setUp(self):
        self.eng = public_engine.PublicLiveData.__new__(public_engine.PublicLiveData)
        self.eng.stage2, self.eng.split, self.eng.impact_table = R._stage2_v2()
        self.eng.specs = self.eng._load_specs()
        self.dates = R.DATES
        self.day = self.dates[7]
        self.frames = {'avg': pd.DataFrame({'precip_inches': [0.] * len(self.dates)})}
        self.feats = [{'avg': {'precip_avg': 0., 'rain_2d_cum': 0., 'rain_3d_cum': 0.}} for _ in self.dates]
        self.probs = [{b: .1 for b in R.BASINS} for _ in self.dates]
        self.vols = [{b: .5 for b in R.BASINS} for _ in self.dates]
        self.eng._live_corrections_enabled = lambda: (True, 'test')
        self.eng._sample_flags = lambda *args: {("Ocean Beach", self.day): False, ("East", self.day): True}
        self.eng._daily_frames = lambda *_: self.frames
        self.eng._score_frames = lambda *_: (self.feats, self.probs, self.vols, self.dates)
        self.eng._fetch_sfpuc = lambda: [{"source": "OCEAN#16_SL", "has_cso": True}]
        self.eng._fetch_open_meteo = lambda: pd.DataFrame({"timestamp": [self.now]})
        self.eng._overlay_observed_rain = lambda frame: frame
        self.eng.lock = Lock()
        self.now = datetime.combine(self.day, datetime.min.time())
        self.eng._watcher_health = lambda: {"ok": True, "mode": "live"}
        self.eng._feed_sample_flags = lambda *_: {("Ocean Beach", self.day): False}
        self.eng._cso_flag_days = lambda *_: {d: {"westside"} for d in self.dates if d >= self.day}
        self.eng._fetch_observed_cso = lambda *_: {self.day: {"westside"}}
        self.eng.thresholds = {}
        self.eng.model_stamp = lambda: {"name": "fixture", "live_corrections": "live_v2"}

    def run_forecast(self, stations):
        with patch.object(ld, "_now_local", return_value=self.now):
            self.eng.refresh()
        self.assertIsNone(self.eng.error)
        now = self.now.replace(tzinfo=ld.LOCAL_TZ)
        starts = stations if isinstance(stations, dict) else {str(self.now.date()): sorted(stations & set(policy.ZONE_OF_STATION))}
        with patch.object(policy, "onsets", return_value=starts):
            stored = policy.checkpoint(self.eng.get_snapshot(), now)
            self.assertIn("experimental", stored)
            if stored["live_corrections"]["enabled"]:
                self.assertIn(str(self.now.date()), stored["_impact_terms"])
            self.assertEqual(stored["model"]["correction_policy"], policy.VERSION)
            response = policy.public_snapshot(stored, now, live=True)
            self.assertNotIn("experimental", response)
            return response["predictions"]

    def test_one_and_multiple_onsets_are_local(self):
        for events, affected in [({"4608"}, {"baker_china"}), ({"4601"}, {"ocean"}),
                                 ({"4601", "4608", "4609"}, {"ocean", "baker_china"}),
                                 ({"unknown"}, set()), (set(), set())]:
            for key, day in self.run_forecast(events).items():
                observed = affected if key == str(self.day) else set()
                self.assertEqual(set(day["stage3_observations"]), observed)
                self.assertEqual(day["stage3_zones"], {**day["plain"]["stage3_zones"], **dict.fromkeys(observed, 1.)})
                self.assertLess(max(day["plain"]["stage3_zones"].values()), 1.)
                self.assertEqual(day["discharge_probs"], day["plain"]["discharge_probs"])
                for zone, score in day["zones"].items():
                    if zone in observed:
                        self.assertEqual(score, 1.)
                    elif zone not in affected:
                        self.assertEqual(score, day["plain"]["zones"][zone])
                    else:
                        self.assertGreaterEqual(score, day["plain"]["zones"][zone])
                self.assertEqual(day["live_corrections"]["version"], policy.VERSION)
                self.assertIsNone(day["discharge_probs_live"])
                self.assertFalse(day["observed_cso"])

    def test_persistent_advisory_next_day_and_independent_new_onset(self):
        self.probs[7]["westside"] = .8
        self.vols[7]["westside"] = 5.
        self.probs[8]["westside"] = 0.
        first = self.run_forecast({"4608"})
        self.assertEqual(first[str(self.day)]["stage3_observations"]["baker_china"][0]["name"], "Baker Beach West")
        self.now += timedelta(days=1)
        key = str(self.now.date())
        second = self.run_forecast({str(self.day): ["4608"]})[key]
        self.assertTrue(self.eng.beach_status[0]["has_cso"])
        self.assertEqual(second["stage3_zones"]["baker_china"], 0.)
        self.assertGreater(second["zones"]["ocean"], 0.)
        self.assertEqual(first[key]["zones"], second["zones"])
        # Heavy rain can independently elevate the model on day two.
        self.probs[8]["westside"] = .95
        rainy = self.run_forecast(set())[key]
        self.assertGreater(rainy["stage3_zones"]["baker_china"], 0.)
        self.assertEqual(rainy["stage3_observations"], {})
        fresh = self.run_forecast({"4608"})[key]
        self.assertEqual(fresh["stage3_zones"]["baker_china"], 1.)
        self.assertEqual(fresh["zones"], {**rainy["zones"], "baker_china": 1.})
        self.eng._live_corrections_enabled = lambda: (False, "env")
        off = self.run_forecast({"4608"})[key]
        self.assertEqual(off["stage3_zones"], rainy["stage3_zones"])
        self.assertEqual(off["stage3_observations"], {})

    def test_no_anchor_volume_hold_quiet_discount_or_sample_rules_across_seven_days(self):
        self.probs[6]["westside"] = .38
        self.frames["avg"].iloc[6, 0] = .4
        for i in range(3, 8):
            self.dates = self.dates + [self.day + timedelta(days=i)]
            self.frames["avg"].loc[len(self.frames["avg"])] = 0.
            self.probs.append(dict(self.probs[-1]))
            self.vols.append(dict(self.vols[-1]))
            self.feats.append(self.feats[-1])
        for offset in range(8):
            self.now = datetime.combine(self.day + timedelta(days=offset), datetime.min.time())
            day = self.run_forecast({"4608"} if offset == 0 else set())[str(self.now.date())]
            self.assertEqual(day["zones"], {**day["plain"]["zones"], **({"baker_china": 1.} if offset == 0 else {})})
            self.assertEqual(day["discharge_probs"], self.probs[7 + offset])
            self.assertEqual(day["stage3_zones"]["ocean"], day["plain"]["stage3_zones"]["ocean"])

    def test_station_event_parser_keeps_location_and_pacific_date(self):
        rows = [{'created_at': '2026-11-30T01:00:00Z', 'station_ids': ['4608', '4605'],
                 'results': {'transitions': [{'station_id': '4608', 'to': 'cso'},
                                              {'station_id': '4605', 'to': 'posted'},
                                              {'station_id': '4603', 'from': 'cso', 'to': 'cso'},
                                              {'station_id': '4604', 'to': 'cso', 'simulated': True}]}},
                {'created_at': '2026-11-30T02:00:00Z', 'station_ids': ['4605'],
                 'results': {'transitions': [{'station_id': '4605', 'to': 'posted'}]}}]
        rows += [{"created_at": ts, "results": {"transitions": [{"station_id": "4601", "to": "cso"}]}}
                 for ts in ("2026-11-29T07:59:59Z", "2026-11-30T05:00:00Z", "invalid")]
        now = datetime(2026, 11, 30, 3, tzinfo=timezone.utc)
        prior = [{"day": "2026-11-28", "station_id": sid, "status_max": "ok"}
                 for sid in policy.ZONES["baker_china"].station_ids]
        with patch.object(policy.sb, "is_configured", return_value=True), patch.object(policy.sb, "select", side_effect=[rows, prior]) as read:
            self.assertEqual(policy.onsets(now), {"2026-11-29": ["4608"]})
            query = read.call_args_list[0].args[1]
            self.assertEqual(query["simulated"], "eq.false")
            self.assertNotIn("manual", query["source"])
            read.side_effect = TimeoutError
            self.assertEqual(policy.onsets(now), {})

    def test_current_status_retains_zone_and_cso_flag(self):
        station = SimpleNamespace(station_name='Baker Beach West', has_cso=True, sample_date=None)
        out = policy.beach_rows([station])[0]
        self.assertEqual(out['zone'], 'baker_china')
        self.assertEqual(out['status'], 'cso')
        self.assertTrue(out['has_cso'])

if __name__ == '__main__': unittest.main()
