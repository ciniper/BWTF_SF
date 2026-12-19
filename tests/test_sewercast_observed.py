"""Local discharge evidence overrides only SewerCast on the event day."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))
import copy
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
import pandas as pd
import test_live_rules as R
from features.forecast import live_dashboard as ld

class ObservedDischargeTests(unittest.TestCase):
    def setUp(self):
        self.eng = ld.LiveData.__new__(ld.LiveData)
        self.eng.stage2, self.eng.split, self.eng.impact_table = R._stage2_v2()
        self.eng.specs = self.eng._load_specs()
        self.dates = R.DATES
        self.day = self.dates[7]
        self.frames = {'avg': pd.DataFrame({'precip_inches': [0.] * len(self.dates)})}
        self.feats = [{'avg': {'precip_avg': 0., 'rain_2d_cum': 0., 'rain_3d_cum': 0.}} for _ in self.dates]
        self.probs = [{b: .1 for b in R.BASINS} for _ in self.dates]
        self.vols = [{b: .5 for b in R.BASINS} for _ in self.dates]
        self.eng._live_corrections_enabled = lambda: (True, 'test')
        self.eng._watcher_health = lambda: {'ok': True, 'mode': 'live'}
        self.eng._cso_flag_days = lambda *args: {self.day: {'westside'}}
        self.eng._sample_flags = lambda *args: {}
        self.eng._feed_sample_flags = lambda *args: {}
        self.eng._fetch_observed_cso = lambda *args, **kwargs: {self.day: {'4608'}, self.day + timedelta(days=1): {'4605'}}
        self.eng.beach_status = [{'source': 'OCEAN#16_SL', 'has_cso': True}]
        self.observed = {self.day: {'westside'}}
        self.live = self.eng._live_context(self.frames, self.probs, self.vols, self.dates, self.observed, self.day)

    def payload(self, idx=7, live=None):
        return self.eng._day_payload(self.frames, idx, self.feats, self.probs, self.vols,
                                     self.dates, self.observed, self.live if live is None else live)

    def test_baker_onset_sets_only_baker_sewercast_to_one(self):
        baseline = self.payload(live={**self.live, 'stations': {}})
        corrected = self.payload()
        self.assertEqual(corrected['stage3_zones']['baker_china'], 1.)
        self.assertLess(baseline['stage3_zones']['baker_china'], 1.)
        for zone in ('ocean', 'north', 'east'):
            self.assertEqual(corrected['stage3_zones'][zone], baseline['stage3_zones'][zone])
        for field in ('zones', 'impact_groups', 'predictions', 'plain'):
            self.assertEqual(corrected[field], baseline[field], field)
        self.assertEqual(corrected['stage3_observations']['baker_china'][0]['station_id'], '4608')
        self.assertEqual(corrected['stage3_observations']['baker_china'][0]['date'], str(self.day))
        self.assertNotIn('ocean', corrected['stage3_observations'])

    def test_persistent_sign_and_future_station_do_not_create_new_event(self):
        for idx in (6, 8, 9):
            out = self.payload(idx)
            self.assertEqual(out['stage3_observations'], {})
            self.assertLess(out['stage3_zones']['baker_china'], 1.)
            self.assertLess(out['stage3_zones']['ocean'], 1.)
        # No station history / unknown station: don't infer the local event
        # from the basin onset or the current sign alone.
        for stations in ({}, {self.day: {'unknown'}}):
            out = self.payload(live={**self.live, 'stations': stations})
            self.assertEqual(out['stage3_observations'], {})
            self.assertLess(out['stage3_zones']['baker_china'], 1.)
        off = self.payload(live={'enabled': False, 'source': 'test'})
        self.assertEqual(off['stage3_zones'], off['plain']['stage3_zones'])
        self.assertEqual(off['stage3_observations'], {})

    def test_station_event_parser_keeps_location_and_pacific_date(self):
        rows = [{'created_at': '2026-11-30T01:00:00Z', 'station_ids': ['4608', '4605'],
                 'results': {'transitions': [{'station_id': '4608', 'to': 'cso'},
                                              {'station_id': '4605', 'to': 'posted'},
                                              {'station_id': '4604', 'to': 'cso', 'simulated': True}]}},
                {'created_at': '2026-11-30T02:00:00Z', 'station_ids': ['4605'],
                 'results': {'transitions': [{'station_id': '4605', 'to': 'posted'}]}}]
        db = SimpleNamespace(is_configured=lambda: True, select=lambda *args: rows)
        from datetime import date
        with patch.object(ld, '_supabase', db):
            events = ld.LiveData.__new__(ld.LiveData)._fetch_observed_cso(date(2026, 11, 29), stations=True)
        self.assertEqual(events, {date(2026, 11, 29): {'4608'}})

    def test_current_status_retains_zone_and_cso_flag(self):
        station = SimpleNamespace(station_name='Baker Beach West', has_cso=True, sample_date=None)
        with patch('shared.sfpuc_api.SFPUCRealTimeAPI.fetch_stations', return_value=[station]):
            out = self.eng._fetch_sfpuc()[0]
        self.assertEqual(out['zone'], 'baker_china')
        self.assertEqual(out['status'], 'cso')
        self.assertTrue(out['has_cso'])

if __name__ == '__main__': unittest.main()
