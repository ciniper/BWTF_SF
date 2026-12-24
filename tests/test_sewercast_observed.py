"""Station evidence stays local in SewerCast and Water Quality Forecast."""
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
        self.assertEqual(corrected['stage3_zones'], dict(corrected['plain']['stage3_zones'], baker_china=1.))
        self.assertEqual(corrected['zones']['ocean'], corrected['plain']['zones']['ocean'])
        self.assertGreater(corrected['zones']['baker_china'], corrected['plain']['zones']['baker_china'])
        self.assertLess(corrected['zones']['baker_china'], 1.)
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

    def with_stations(self, events, idx):
        self.eng._fetch_observed_cso = lambda start, stations: events
        observed, stations = self.eng._observations(self.dates, self.day)
        live = self.eng._live_context(self.frames, self.probs, self.vols, self.dates, observed,
                                      self.day, stations=stations)
        return self.eng._day_payload(self.frames, idx, self.feats, self.probs, self.vols,
                                     self.dates, observed, live)

    def test_baker_does_not_change_ocean_rain_anchor_or_lingering(self):
        # Extend the test through the entire seven-day persistence window.
        self.dates = self.dates + [self.day + timedelta(days=i) for i in range(3, 8)]
        self.frames['avg'] = pd.DataFrame({'precip_inches': [0.] * len(self.dates)})
        self.frames['avg'].iloc[6, 0] = .4
        self.probs[6]['westside'] = .38
        self.probs += [dict(self.probs[-1]) for _ in range(5)]
        self.vols += [dict(self.vols[-1]) for _ in range(5)]
        self.feats += [self.feats[-1]] * 5
        for idx in range(6, len(self.dates)):
            with self.subTest(idx=idx):
                day = self.with_stations({self.day: {'4608'}}, idx)
                self.assertEqual(day['zones']['ocean'], day['plain']['zones']['ocean'])
                self.assertEqual(day['stage3_zones']['ocean'], day['plain']['stage3_zones']['ocean'])
                self.assertEqual(day['live_corrections']['stage1_by_zone']['ocean'], {})
                self.assertEqual(day['predictions']['westside'],
                                 max(day['zones']['ocean'], day['zones']['baker_china']))
                if idx == 6:
                    self.assertEqual(day['live_corrections']['stage1']['westside']['rule'], 'cso_anchor_prev_day')
                if idx != 7:
                    self.assertEqual(day['stage3_zones'], day['plain']['stage3_zones'])

    def test_separate_local_events_preserve_each_zones_own_history(self):
        ocean = {self.dates[5]: {'4605'}}
        baker = {self.day: {'4608'}}
        for idx in (7, 8, 9):
            both = self.with_stations({**ocean, **baker}, idx)
            for z, local in [('ocean', ocean), ('baker_china', baker)]:
                control = self.with_stations(local, idx)
                self.assertEqual(both['zones'][z], control['zones'][z])
                self.assertEqual(both['stage3_zones'][z], control['stage3_zones'][z])
            if idx == 7:
                self.assertGreater(both['zones']['ocean'], both['plain']['zones']['ocean'])
                self.assertEqual(set(both['stage3_observations']), {'baker_china'})
        simultaneous = self.with_stations({self.day: {'4605', '4608'}}, 7)
        self.assertEqual(set(simultaneous['stage3_observations']), {'ocean', 'baker_china'})
        self.assertEqual(simultaneous['stage3_zones'],
                         dict(simultaneous['plain']['stage3_zones'], ocean=1., baker_china=1.))

    def test_next_pacific_day_keeps_status_but_needs_another_onset(self):
        yesterday = self.dates[6]
        today = self.with_stations({yesterday: {'4608'}}, 7)
        self.assertEqual(today['stage3_zones'], today['plain']['stage3_zones'])
        self.assertEqual(today['stage3_observations'], {})
        self.assertGreater(today['zones']['baker_china'], today['plain']['zones']['baker_china'])
        self.assertEqual(today['zones']['ocean'], today['plain']['zones']['ocean'])

    def test_station_event_parser_keeps_location_and_pacific_date(self):
        rows = [{'created_at': '2026-11-30T01:00:00Z', 'station_ids': ['4608', '4605'],
                 'results': {'transitions': [{'station_id': '4608', 'to': 'cso'},
                                              {'station_id': '4605', 'to': 'posted'},
                                              {'station_id': '4603', 'from': 'cso', 'to': 'cso'},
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
