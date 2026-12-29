"""Offline regressions for the Today board's two sources and hard expiry."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Thread
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import landing
from app.wsgi import app
from features.today import feed as F, page
from shared.stations import STATIONS
from shared import sfpuc_live


NOW = datetime(2026, 12, 22, 8, 1, tzinfo=timezone.utc)


def items(posted=False):
    rows = [dict(stationid=s.sfpuc_id, stationname=s.sfpuc_name, posted=None,
                 s_color=None, p_color="G", cso=None) for s in STATIONS.values()]
    if posted:
        rows[0].update(posted="OCEAN#22_SL", p_color="R")
    return rows


def sample(age, posted=False):
    return [{"last_seen_at": (NOW - timedelta(seconds=age)).isoformat(), "raw_last": row}
            for row in items(posted)]


class TodayFeedTests(TestCase):
    def setUp(self):
        self.clock = NOW
        self.feed = F.TodayFeed()
        self.client = app.test_client()
        self.rows = []
        self.patch(landing, "feed", self.feed)
        self.patch(page, "feed", self.feed)
        for module in (F, landing, page):
            self.patch(module, "now_utc", lambda: self.clock)
        self.patch(landing, "_live_facts", lambda *a: {"_forecast": {"zones": {"ocean": 3}}})
        self.patch(landing, "now_pacific", lambda: self.clock.astimezone(landing.PACIFIC))
        self.patch(F.sb, "is_configured", lambda: True)
        self.patch(sfpuc_live, "read_snapshot", lambda: ([], "unavailable"))
        self.select = self.patch(F.sb, "select", side_effect=lambda *a, **k: self.rows)
        self.update = self.patch(F.sb, "update")
        self.live = self.patch(F.SFPUCRealTimeAPI, "fetch_items", return_value=[])

    def patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def board(self):
        return landing.board_context(fact_keys=landing.BOARD_FACTS)["board"]

    def test_forecasts_share_complete_checks_and_discard_expired_fallback(self):
        from features.forecast.public_engine import LIVE
        from features.forecast.alternative_forecast import CandidateForecast
        from shared import clock

        self.patch(clock, "now_utc", lambda: self.clock)
        self.patch(F, "feed", self.feed)
        self.rows = sample(30)
        statuses = LIVE._fetch_sfpuc()
        assert len(statuses) == len(STATIONS)
        self.live.assert_not_called()
        self.rows = []
        self.clock += F.EXPIRE
        self.live.return_value = items(posted=True)
        candidate = object.__new__(CandidateForecast)
        fresh = candidate._fetch_sfpuc()
        assert len(fresh) == len(statuses) and fresh != statuses
        assert len(LIVE._fetch_sfpuc()) == len(STATIONS)
        self.live.assert_called_once_with(timeout=3)
        self.clock += F.EXPIRE
        self.live.return_value = []
        assert LIVE._fetch_sfpuc() == []
        assert candidate._fetch_sfpuc() == []
        assert self.live.call_count == 2

    def test_fresh_watcher_and_actual_check_time_across_midnight(self):
        self.rows = sample(179, True)
        for path in ("/", "/today", "/index.html"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn("SFPUC map last checked Dec 21, 11:58 PM PST", html)
            self.assertIn('data-feed-refresh="1.0"', html)
            self.assertIn("Posted at 1 beach.", html)
        self.assertTrue(self.client.post("/api/today/refresh").json["fresh"])
        self.live.assert_not_called()
        self.update.assert_not_called()
        self.assertEqual(self.select.call_args.args[0], "feed_station_days")
        self.assertEqual(self.select.call_args.args[1]["day"], "gte.2026-12-21")
        self.assertEqual(self.select.call_args.kwargs["timeout"], 1.5)

    def test_background_only_then_live_result_wins_without_touching_watcher(self):
        self.rows = sample(180)
        self.live.return_value = items(True)
        html = self.client.get("/today").get_data(as_text=True)
        self.assertIn('data-feed-refresh="0"', html)
        self.assertIn("No warnings posted", html)
        self.assertNotIn("Beach status is unavailable", html)
        self.live.assert_not_called()
        self.assertEqual(self.client.get("/api/today/refresh").status_code, 405)
        self.assertTrue(self.client.post("/api/today/refresh").json["fresh"])
        self.live.assert_called_once_with(timeout=3)
        self.update.assert_not_called()
        self.assertEqual(self.board()["posted"], ["Fort Funston"])
        self.assertEqual(self.live.call_count, 1)
        self.clock += timedelta(minutes=1)
        self.rows = sample(-60)
        self.assertEqual(self.board()["posted"], [])

    def test_expiry_keeps_forecast_and_never_uses_summary_or_retimes_failures(self):
        self.rows = sample(899, True)
        board = self.board()
        self.assertTrue(board["feed_ok"])
        self.assertEqual(board["expires_in"], 1)
        self.live.assert_not_called()
        self.clock += timedelta(seconds=1)
        board = self.board()
        self.assertFalse(board["feed_ok"])
        self.assertIn("unavailable", board["headline"])
        self.assertIn("Dec 21", board["checked"])
        self.assertTrue(board["risk_lead"])
        self.assertTrue(all(t["status_text"] == "Unavailable" for t in board["tiles"]))
        self.assertTrue(all(s["status"] == "unknown" for t in board["tiles"] for s in t["stations"]))
        self.assertFalse(self.client.post("/api/today/refresh").json["fresh"])
        self.live.assert_called_once_with(timeout=3)
        self.update.assert_not_called()
        self.clock += timedelta(seconds=31)
        self.live.return_value = items()
        self.assertTrue(self.board()["feed_ok"])

    def test_duplicate_or_incomplete_or_future_data_cannot_extend_freshness(self):
        self.rows = sample(600)
        original = self.feed.read()
        bad = sample(1)
        bad[0] = bad[1]
        self.live.return_value = items()[:-1]
        for self.rows in (bad, sample(-1), [{"last_seen_at": "bad"}], sample(1)[:-1] + sample(10)[-1:]):
            self.assertIs(self.feed.read(refresh=True), original)
        self.assertEqual(original.checked_at, NOW - timedelta(seconds=600))
        self.update.assert_not_called()

    def test_unconfigured_or_unreachable_supabase(self):
        self.select.side_effect = TimeoutError
        self.live.return_value = items()
        self.assertTrue(self.board()["feed_ok"])
        self.patch(F.sb, "is_configured", lambda: False)
        self.assertTrue(self.board()["feed_ok"])
        self.assertEqual(self.live.call_count, 1)
        self.update.assert_not_called()

    def test_live_checks_sustain_a_long_watcher_outage(self):
        self.rows = sample(14 * 60)
        self.live.return_value = items(True)
        self.assertTrue(self.client.post("/api/today/refresh").json["fresh"])
        for interval in (14, 1, 15, 30):
            self.clock += timedelta(minutes=interval)
            board = self.board()
            self.assertTrue(board["feed_ok"])
            self.assertEqual(board["posted"], ["Fort Funston"])
            self.assertEqual(board["expires_in"], 60 if interval == 14 else 900)
        self.assertEqual(self.live.call_count, 4)
        self.update.assert_not_called()

    def test_cold_instance_with_dead_watcher_gets_live_status_before_render(self):
        self.rows = sample(3600)
        self.live.return_value = items(True)
        html = self.client.get("/today").get_data(as_text=True)
        self.assertIn("Posted at 1 beach.", html)
        self.assertIn("SFPUC map last checked 12:01 AM PST", html)
        self.assertNotIn("Beach status is unavailable", html)
        self.live.assert_called_once_with(timeout=3)

    def test_two_instances_share_watcher_but_only_one_has_live_result(self):
        self.rows = sample(480)
        self.live.return_value = items(True)
        self.assertEqual(self.feed.read(refresh=True).checked_at, NOW)
        self.assertEqual(F.TodayFeed().read().checked_at, NOW - timedelta(seconds=480))
        self.assertEqual(self.feed.read().checked_at, NOW)

    def test_concurrent_readers_do_not_duplicate_live_check(self):
        start, finish = Event(), Event()

        def slow(**kw):
            start.set()
            finish.wait(timeout=3)
            return items(True)

        self.rows = sample(300)
        self.live.side_effect = slow
        worker = Thread(target=self.feed.read, kwargs={"refresh": True})
        worker.start()
        try:
            self.assertTrue(start.wait(timeout=2))
            self.assertEqual(self.feed.read(refresh=True).checked_at, NOW - timedelta(seconds=300))
            self.live.assert_called_once()
        finally:
            finish.set()
            worker.join()
        self.assertEqual(self.feed.read().checked_at, NOW)

    def test_missing_both_sources(self):
        board = self.board()
        self.assertFalse(board["feed_ok"])
        self.assertIsNone(board["checked"])
        self.live.assert_called_once_with(timeout=3)


if __name__ == "__main__":
    main()
