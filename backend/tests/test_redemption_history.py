"""Exercise the authenticated FastAPI routes without starting MySQL or trackers."""
import importlib
import os
from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


APP = Path(__file__).resolve().parents[1] / "app"
PATH = "/api/redemptions/history"


class HistoryApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict.fromkeys(("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "TWITCH_REDIRECT_URI",
                             "FRONTEND_BASE_URL", "INTERNAL_API_KEY"), "test")
        cls.db, cls.sql = MagicMock(), MagicMock()
        with patch.object(sys, "path", [str(APP), *sys.path]), patch.dict(os.environ, env), \
                patch("dotenv.load_dotenv"), patch.dict(sys.modules, {"db": cls.db, "history_queries": cls.sql}):
            sys.modules.pop("main", None)
            sys.modules.pop("redemption_history", None)
            main = importlib.import_module("main")
        # No lifespan startup, which normally starts background trackers.
        cls.prepare = main.prepare_report = MagicMock()
        cls.client = TestClient(main.app)
        cls.addClassCleanup(cls.client.close)

    def setUp(self):
        self.prepare.reset_mock()
        self.sql.reset_mock()
        self.db.get_session.side_effect = lambda token: {"twitch_user_id": "mine"} if token == "valid" else None
        self.sql.context.return_value = {"timezone": "America/New_York", "now": datetime(2026, 11, 2, 5)}
        self.sql.search.return_value = {"rows": [], "total_events": 0, "unique_viewers": 0}

    def get(self, path="", **params):
        return self.client.get(PATH + path, params=params, headers={"Authorization": "Bearer valid"})

    def test_session_required_for_every_operation(self):
        for path in ("", "?view=names", "/viewers?q=water", "/options"):
            for headers in ({}, {"Authorization": "Bearer expired"}):
                self.assertEqual(self.client.get(PATH + path, headers=headers).status_code, 401)
        self.prepare.assert_not_called()
        self.assertFalse(self.sql.mock_calls)

    def test_combined_filters_and_calendar_days(self):
        for day, start, end in [
            ("2026-03-08", datetime(2026, 3, 8, 5), datetime(2026, 3, 9, 4)),
            ("2026-11-01", datetime(2026, 11, 1, 4), datetime(2026, 11, 2, 5)),
        ]:
            r = self.get(viewer=" Watery_butter ", reward_id="retired", period="custom",
                         from_date=day, to_date=day, browser_timezone="Asia/Tokyo", offset=50)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.headers["cache-control"], "private, no-store")
            self.assertEqual(r.json()["timezone_source"], "channel")
            args, kwargs = self.sql.search.call_args
            self.assertEqual(args[1], "mine")
            self.assertEqual(kwargs, dict(
                start=start, end=end, viewer="Watery_butter", viewer_id=None, reward_id="retired",
                session_id=None, snapshot=self.sql.context.return_value["now"], offset=50, limit=50, view="viewers",
            ))

    def test_copy_preserves_snapshot_and_today_across_midnight(self):
        self.sql.context.return_value["timezone"] = "Invalid/Zone"
        names = [f"user{i}" for i in range(60)]
        self.sql.search.return_value = {"rows": names, "total_events": 61, "unique_viewers": 60}
        result = self.get(view="names", browser_timezone="America/New_York", period="today",
                          snapshot="2026-11-02T04:59:59.123456Z", offset=50).json()
        self.assertEqual(result["rows"], names)
        self.assertEqual(result["timezone_source"], "browser")
        self.assertEqual(result["snapshot"], "2026-11-02T04:59:59.123456Z")
        self.assertEqual(self.sql.search.call_args.args[1], "mine")
        kwargs = self.sql.search.call_args.kwargs
        self.assertEqual(kwargs["start"], datetime(2026, 11, 1, 4))
        self.assertEqual(kwargs["end"], datetime(2026, 11, 2, 5))
        self.assertEqual(kwargs["offset"], 0)

    def test_session_uses_id_without_calendar_cutoff(self):
        self.sql.search.return_value = {
            "rows": [{"redeemed_at": datetime(2026, 1, 2), "status": None}],
            "total_events": 1, "unique_viewers": 1,
        }
        result = self.get(view="redemptions", viewer_id="12", period="session", session_id=5).json()
        self.assertEqual(result["rows"][0], {"redeemed_at": "2026-01-02T00:00:00.000000Z", "status": None})
        kwargs = self.sql.search.call_args.kwargs
        self.assertEqual((kwargs["viewer_id"], kwargs["session_id"]), ("12", 5))
        self.assertIsNone(kwargs["start"])
        self.assertIsNone(kwargs["end"])

    def test_options_and_suggestions_only_use_authenticated_channel(self):
        self.sql.context.return_value["timezone"] = None
        self.sql.options.return_value = {
            "sessions": [{"session_id": 1, "started_at": datetime(2026, 1, 1), "ended_at": None}], "rewards": [],
        }
        self.sql.viewers.return_value = [{"user_id": "1", "user_name": "Watery_butter"}]
        options = self.get("/options", twitch_user_id="theirs", browser_timezone="../invalid").json()
        self.prepare.assert_called_once_with("mine")
        self.assertEqual(options["timezone_source"], "utc")
        self.assertEqual(options["sessions"][0]["started_at"], "2026-01-01T00:00:00.000000Z")
        self.assertEqual(self.sql.context.call_args.args[1], "mine")
        self.assertEqual(self.sql.options.call_args.args[1], "mine")
        result = self.get("/viewers", q="Watery_", twitch_user_id="theirs")
        self.assertEqual(result.json(), self.sql.viewers.return_value)
        self.assertEqual(self.sql.viewers.call_args.args[1:], ("mine", "Watery_"))

    def test_invalid_search_cannot_broaden_scope(self):
        for query in [
            {"twitch_user_id": "theirs"}, {"offset": -1}, {"view": "other"}, {"period": "session"},
            {"session_id": 1}, {"period": "custom"}, {"viewer": "x", "viewer_id": "12"},
            {"viewer": " "}, {"snapshot": "2026-01-01"}, {"snapshot": "2027-01-01T00:00:00Z"},
            {"period": "custom", "from_date": "2026-01-02", "to_date": "2026-01-01"},
            {"period": "custom", "from_date": "2026-01-01", "to_date": "9999-12-31"},
        ]:
            with self.subTest(query=query):
                self.assertEqual(self.get(**query).status_code, 422)
        self.sql.search.assert_not_called()
