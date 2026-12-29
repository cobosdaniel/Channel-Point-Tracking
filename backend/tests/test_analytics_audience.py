"""No network or database. Exercise allocation, weighting and incomplete data."""
import importlib
from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


class AudienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Path(__file__).resolve().parents[1] / "app"
        with patch.object(sys, "path", [str(app), *sys.path]):
            cls.api = importlib.import_module("analytics_audience")

    def test_zero_unknown_and_weighted_intervals(self):
        data = self.api.Audience()
        self.assertIsNone(data.result()["coverage_pct"])
        data.live = 150
        self.assertEqual(data.result()["coverage_pct"], 0)
        self.assertIsNone(data.result()["average_viewers"])
        self.assertIsNone(data.result()["peak_viewers"])
        data.add(dict(observed=30, viewer_seconds=0, peak=0, events=1))
        self.assertEqual(data.result()["average_viewers"], 0)
        self.assertEqual(data.result()["peak_viewers"], 0)
        self.assertIsNone(data.result()["events_per_100_viewer_hours"])
        data.add(dict(observed=60, viewer_seconds=3600, peak=60, events=2))
        self.assertEqual(data.result(), dict(
            observed_seconds=90, viewer_hours=1, average_viewers=40, peak_viewers=60,
            observed_events=3, events_per_100_viewer_hours=300, live_seconds=150, coverage_pct=60,
        ))

    def test_large_legacy_gap_does_not_allocate_years_of_blank_buckets(self):
        first, last = datetime(1001, 1, 1), datetime(2026, 4, 1)
        observed = datetime(2026, 3, 31, 23, 30)
        intervals = [dict(sid=1, begins=first, ends=last)]
        streams = {1: self.api.Audience()}
        trend = self.api._timeline(intervals, streams, [dict(sid=1, bucket=observed)])
        self.assertEqual(len(trend), 3)
        self.assertEqual(trend[1, first].end, observed)
        self.assertEqual(trend[1, observed].audience.live, 900)
        self.assertEqual(sum(b.audience.live for b in trend.values()), (last - first).total_seconds())

    def test_chart_uses_clipped_live_time_without_bridging_a_reconnect(self):
        first = datetime(2026, 4, 1, 23, 45)
        ranges = [
            dict(sid=1, begins=first, ends=first + timedelta(minutes=3)),
            dict(sid=1, begins=first + timedelta(minutes=10), ends=first + timedelta(minutes=17)),
        ]
        streams = {1: self.api.Audience()}
        chart = self.api._timeline(ranges, streams, [])
        self.assertEqual([b.audience.live for b in chart.values()], [480, 120])
        self.assertEqual(streams[1].live, 600)
        self.assertEqual(chart[1, first].end, datetime(2026, 4, 2))

    def test_spend_keeps_unlinked_and_missing_costs_separate(self):
        report = {
            "summary": {"total_events": 5},
            "streams": [dict(session_id=1, total_events=2), dict(session_id=2, total_events=1)],
            "rewards": [dict(reward_id="a", total_events=4), dict(reward_id="b", total_events=1)],
        }
        cur = Mock()
        cur.fetchall.return_value = [
            dict(session_id=1, reward_id="a", points=0, priced=1),
            dict(session_id=None, reward_id="a", points=30, priced=1),
            dict(session_id=999, reward_id="a", points=4, priced=1),
        ]
        result = self.api.spend_report(cur, report, "FROM redemptions r WHERE r.twitch_user_id = %s", ["mine"])
        self.assertEqual((result["known_points"], result["unknown_events"]), (34, 2))
        self.assertEqual(result["streams"], [
            dict(session_id=1, known_points=0, priced_events=1, unknown_events=1),
            dict(session_id=2, known_points=None, priced_events=0, unknown_events=1),
        ])
        self.assertEqual(result["rewards"][0]["known_points"], 34)
        self.assertIsNone(result["rewards"][1]["known_points"])
