"""Private Analytics API tests with no database, OAuth or tracker startup."""
import importlib
import os
from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


APP = Path(__file__).resolve().parents[1] / "app"
PATH = "/api/analytics/summary"
RECAP = "/api/analytics/recap"
SESSION = dict(session_id=5, started_at=datetime(2026, 11, 1, 3), ended_at=None)
METRICS = dict(total_events=3, unique_viewers=2, events_without_viewer_id=0,
               unlinked_events=1, linked_events=2, stream_count=1)


class AnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict.fromkeys(("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "TWITCH_REDIRECT_URI",
                             "FRONTEND_BASE_URL", "INTERNAL_API_KEY"), "test")
        cls.db, cls.history, cls.sql = MagicMock(), MagicMock(), MagicMock()
        mocks = {"db": cls.db, "history_queries": cls.history, "analytics_queries": cls.sql}
        with patch.object(sys, "path", [str(APP), *sys.path]), patch.dict(os.environ, env), \
                patch("dotenv.load_dotenv"), patch.dict(sys.modules, mocks):
            for module in ("main", "analytics_summary", "redemption_history"):
                sys.modules.pop(module, None)
            main = importlib.import_module("main")
        cls.prepare = main.prepare_report = MagicMock()
        cls.client = TestClient(main.app)
        cls.addClassCleanup(cls.client.close)

    def setUp(self):
        self.prepare.reset_mock()
        self.db.get_session.side_effect = lambda token: {"twitch_user_id": "mine"} if token == "valid" else None
        self.sql.reset_mock()
        self.history.reset_mock()
        self.history.context.return_value = {"timezone": "America/New_York", "now": datetime(2026, 11, 2, 4, 55)}
        self.history.options.return_value = {
            "sessions": [SESSION],
            "rewards": [
                dict(reward_id="id", reward_title="New", previous_titles=["Old"]),
                dict(reward_id="other", reward_title="Unredeemed in period", previous_titles=[]),
            ],
        }
        self.sql.metrics.return_value = {**METRICS, "unique_viewers": 1}
        self.sql.breakdown.return_value = {
            "summary": METRICS,
            "streams": [{**SESSION, "total_events": 2, "unique_viewers": 2}],
            "rewards": [dict(reward_id="id", total_events=3, unique_viewers=2, repeat_viewers=1)],
            "community": {
                "first_time": 1, "returning": 1, "checkins": None, "overlap": [],
                "activity": [dict(minute=0, total_events=2, unique_viewers=2)], "excluded_from_activity": 1,
            },
        }
        self.sql.completed.return_value = []
        self.sql.audience_and_spend.return_value = {"audience": {"observed_seconds": 15}, "spend": {"known_points": 0}}

    def get(self, **params):
        return self.client.get(PATH, params=params, headers={"Authorization": "Bearer valid"})

    def test_requires_streamer_session(self):
        for headers in ({}, {"Authorization": "Bearer expired"}):
            self.assertEqual(self.client.get(PATH, headers=headers).status_code, 401)
            self.assertEqual(self.client.get(RECAP, headers=headers).status_code, 401)
        self.assertEqual(self.get(twitch_user_id="theirs").status_code, 422)
        self.prepare.assert_not_called()
        self.assertFalse(self.sql.mock_calls)
        self.history.context.assert_not_called()

    def test_scoped_report_exposes_historical_rewards_and_full_totals(self):
        response = self.get(browser_timezone="Asia/Tokyo")
        self.prepare.assert_called_once_with("mine")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        data = response.json()
        self.assertEqual((data["from_date"], data["to_date"]), ("2026-10-03", "2026-11-01"))
        self.assertEqual(data["snapshot"], "2026-11-02T04:55:00.000000Z")
        self.assertEqual(data["timezone_source"], "channel")
        self.assertEqual(data["summary"], METRICS)
        self.assertEqual(data["previous"]["unique_viewers"], 1)
        self.assertEqual(data["streams"][0]["started_at"], "2026-11-01T03:00:00Z")
        self.assertIsNone(data["sessions"][0]["ended_at"])
        self.assertIsNone(data["recap"])
        self.assertEqual(data["rewards"], [dict(reward_id="id", reward_title="New",
                         previous_titles=["Old"], total_events=3, unique_viewers=2, repeat_viewers=1)])
        self.assertEqual(data["community"], self.sql.breakdown.return_value["community"])
        self.assertEqual(data["spend"], {"known_points": 0})
        self.assertEqual(data["audience"], {"observed_seconds": 15})
        self.assertEqual(self.sql.audience_and_spend.call_args.args[1], "mine")
        self.assertEqual(self.sql.audience_and_spend.call_args.kwargs, self.sql.breakdown.call_args.kwargs)
        for fn in (self.history.context, self.history.options, self.sql.metrics, self.sql.breakdown, self.sql.completed):
            self.assertEqual(fn.call_args.args[1], "mine")
        self.assertEqual(self.sql.metrics.call_args.kwargs["snapshot"], self.sql.breakdown.call_args.kwargs["snapshot"])

    def test_local_day_and_prior_windows_across_dst(self):
        self.history.context.return_value["timezone"] = None
        for period, dates, prior, start, end in [
            ("today", {}, datetime(2026, 10, 31, 4), datetime(2026, 11, 1, 4), datetime(2026, 11, 2, 5)),
            ("7d", {}, datetime(2026, 10, 19, 4), datetime(2026, 10, 26, 4), datetime(2026, 11, 2, 5)),
            ("90d", {}, datetime(2026, 5, 6, 4), datetime(2026, 8, 4, 4), datetime(2026, 11, 2, 5)),
            ("custom", dict(from_date="2026-03-09", to_date="2026-03-09"),
             datetime(2026, 3, 8, 5), datetime(2026, 3, 9, 4), datetime(2026, 3, 10, 4)),
        ]:
            with self.subTest(period=period):
                response = self.get(period=period, browser_timezone="America/New_York", **dates)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["timezone_source"], "browser")
                before = self.sql.metrics.call_args.kwargs
                current = self.sql.breakdown.call_args.kwargs
                self.assertEqual((before["start"], before["end"]), (prior, start))
                self.assertEqual((current["start"], current["end"]), (start, end))

    def test_all_time_and_whole_stream_do_not_compare_calendar_ranges(self):
        for query in (dict(period="all"), dict(period="session", session_id=5)):
            data = self.get(**query).json()
            self.assertIsNone(data["previous"])
            self.assertIsNone(data["from_date"])
            self.assertIsNone(data["to_date"])
            args = self.sql.breakdown.call_args.kwargs
            self.assertEqual((args["start"], args["end"], args["session_id"]), (None, None, query.get("session_id")))
        self.sql.metrics.assert_not_called()

    def test_invalid_filter_or_foreign_session_cannot_broaden_scope(self):
        for query in [
            dict(period="session", session_id=99), dict(period="session"), dict(period="all", session_id=5),
            dict(period="custom"), dict(period="custom", from_date="2026-01-02", to_date="2026-01-01"),
            dict(period="custom", from_date="2026-02-29", to_date="2026-03-01"),
            dict(period="today", from_date="2026-02-01"), dict(period="week"),
        ]:
            self.assertEqual(self.get(**query).status_code, 422, query)
        self.assertFalse(self.sql.mock_calls)

    def test_completed_recap_uses_only_prior_streams_in_median(self):
        rows = [dict(session_id=10-i, started_at=datetime(2026, 10, 15-i, 3), ended_at=datetime(2026, 10, 15-i, 4),
                     total_events=n, unique_viewers=n//2) for i, n in enumerate([100, 8, 6, 2, 4, 100])]
        for size, events, viewers in ((1, None, None), (3, 7, 3.5), (6, 6, 3)):
            self.sql.completed.return_value = rows[:size]
            recap = self.get().json()["recap"]
            self.assertEqual(recap["stream"]["ended_at"], "2026-10-15T04:00:00Z")
            self.assertEqual(recap["sample_size"], size - 1)
            self.assertEqual((recap["median_events"], recap["median_unique_viewers"]), (events, viewers))

    def test_overview_recap_only_queries_latest(self):
        for row in (None, {**SESSION, "unique_checkins": None, "total_events": 2, "unique_viewers": 1}):
            self.sql.latest.return_value = row
            response = self.client.get(RECAP, headers={"Authorization": "Bearer valid"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            self.assertEqual(self.sql.latest.call_args.args[1], "mine")
            self.assertEqual(response.json(), {**row, "started_at": "2026-11-01T03:00:00Z"} if row else None)
        self.sql.breakdown.assert_not_called()
        self.history.options.assert_not_called()


class CommunityTests(unittest.TestCase):
    """Exercise the real report assembly with aggregate results in place of MySQL."""

    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(APP), *sys.path]):
            cls.queries = importlib.import_module("analytics_queries")

    def test_returning_boundary_and_exclusions_follow_the_selected_report(self):
        snapshot = datetime(2026, 11, 2, 4, 55)
        start = datetime(2026, 11, 1, 4)
        for sid, first, cutoff in [(5, None, SESSION["started_at"]), (None, start, start), (None, None, None)]:
            with self.subTest(session=sid, first=first):
                cur = MagicMock()
                cur.fetchone.side_effect = [dict(total_events=4, unique_viewers=2, events_without_viewer_id=0), None]
                cur.fetchall.side_effect = [
                    [{**SESSION, "total_events": 3, "unique_viewers": 2}],
                    [dict(reward_id="id", total_events=4, unique_viewers=2, repeat_viewers=2)],
                    [dict(minute=0, total_events=2, unique_viewers=2)],
                ]
                with patch.object(self.queries, "_returning", return_value=1) as returning:
                    report = self.queries.breakdown(cur, "mine", start=first, end=snapshot if first else None,
                                                    session_id=sid, snapshot=snapshot)
                if cutoff:
                    self.assertEqual(returning.call_args.args[-3:], ("mine", snapshot, cutoff))
                else:
                    returning.assert_not_called()
                community = report["community"]
                self.assertEqual(community["returning"], int(bool(cutoff)))
                self.assertEqual(community["first_time"], 2 - community["returning"])
                self.assertIsNone(community["checkins"])
                self.assertEqual(community["overlap"], [])
                # One unlinked and one linked but outside a live interval.
                self.assertEqual(community["excluded_from_activity"], 2)

    def test_no_events_with_configured_checkin_preserves_zero_counts(self):
        cur = MagicMock()
        checkins = dict(participants=0, repeat_participants=0, also_redeemed=0)
        cur.fetchone.side_effect = [dict(total_events=0, unique_viewers=0, events_without_viewer_id=0),
                                    dict(reward_title="check"), checkins]
        cur.fetchall.side_effect = [[], []]
        result = self.queries.breakdown(cur, "mine", start=None, end=None, session_id=None,
                                        snapshot=datetime(2026, 11, 2))
        self.assertEqual(result["community"], dict(
            first_time=0, returning=0, checkins={"reward_id": "check", **checkins},
            overlap=[], activity=[], excluded_from_activity=0,
        ))
