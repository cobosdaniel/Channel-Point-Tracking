"""Exercise real history filters and queries against disposable loopback MySQL."""
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid


APP = Path(__file__).resolve().parents[1] / "app"


@unittest.skipUnless(os.getenv("STREAK_TEST_MYSQL_PORT"), "Set STREAK_TEST_MYSQL_PORT for local MySQL")
class HistoryIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mysql.connector

        settings = dict(host="127.0.0.1", port=int(os.environ["STREAK_TEST_MYSQL_PORT"]),
                        user=os.getenv("STREAK_TEST_MYSQL_USER", "root"),
                        password=os.getenv("STREAK_TEST_MYSQL_PASSWORD", ""))
        database = "history_test_" + uuid.uuid4().hex
        cls.admin = mysql.connector.connect(**settings, autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        cls.cur = cls.admin.cursor()
        cls.addClassCleanup(cls.cur.close)
        cls.cur.execute("CREATE DATABASE " + database)
        cls.addClassCleanup(cls.cur.execute, "DROP DATABASE " + database)
        cls.cur.execute("USE " + database)
        for statement in (APP.parent / "schema.sql").read_text().split(";"):
            if statement.strip():
                cls.cur.execute(statement)
        # The original tracker allowed rows without a recorded Twitch viewer ID.
        cls.cur.execute("ALTER TABLE redemptions MODIFY user_id VARCHAR(64) NULL")

        # Run the real service without importing the app's db.env or global pool.
        def connection():
            return mysql.connector.connect(**settings, database=database)

        spec = importlib.util.spec_from_file_location("test_history", APP / "redemption_history.py")
        cls.api = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", [str(APP), *sys.path]), patch.dict(
            sys.modules, {"db": SimpleNamespace(get_connection=connection)}
        ):
            spec.loader.exec_module(cls.api)

    def setUp(self):
        self.cur.execute("DELETE FROM streamers")
        self.cur.execute("""INSERT INTO streamers (twitch_user_id,login,client_id)
            VALUES ('one','first','test'),('two','second','test')""")
        self.cur.execute("""INSERT INTO streak_schedules (twitch_user_id, timezone)
            VALUES ('one','America/New_York')""")
        self.cur.execute("""INSERT INTO stream_sessions (id, twitch_user_id, started_at, ended_at)
            VALUES (1,'one','2026-03-08 04:00:00','2026-03-08 07:30:00'),
                   (2,'one','2026-03-09 01:00:00',NULL),
                   (3,'two','2026-03-08 04:00:00',NULL)""")

    def seed(self, *rows):
        self.cur.executemany("""INSERT INTO redemptions
            (event_id,twitch_user_id,user_id,user_name,reward_id,reward_title,redeemed_at,session_id,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'unfulfilled')""", rows)

    def search(self, **filters):
        return self.api.search("one", self.api.HistoryFilter(**filters))

    def test_name_only_events_do_not_create_or_merge_viewer_identities(self):
        self.seed(
            ("a", "one", None, "First", "c", "Check", "2026-03-08 04:00:00", 1),
            ("b", "one", "", "Second", "c", "Check", "2026-03-08 04:01:00", 1),
            ("c", "one", "v", "First", "c", "Check", "2026-03-08 04:02:00", 1),
        )
        result = self.search()
        self.assertEqual((result["total_events"], result["unique_viewers"], result["events_without_viewer_id"]), (3, 1, 2))
        self.assertEqual([row["count"] for row in result["rows"]], [1])
        self.assertEqual(self.search(view="names")["rows"], ["First"])
        self.assertEqual(self.api.viewers("one", "Second"), [])
        self.assertEqual(self.search(viewer_id="v")["total_events"], 1)
        self.assertEqual(self.search(view="redemptions", viewer="first")["total_events"], 2)
        self.assertEqual(self.search(viewer="second")["rows"], [])

    def test_channel_scoping_literal_names_and_renames(self):
        self.seed(
            ("a", "one", "v", "Watery_Butter", "c", "Old Check", "2026-03-08 04:59:59", 1),
            ("b", "one", "v", "NewName", "c", "Daily Check", "2026-03-08 05:00:00", 1),
            ("c", "one", "w", "wateryXbutter", "c", "Daily Check", "2026-03-08 05:01:00", 1),
            ("d", "one", "v", "NewName", "x", "Retired", "2026-03-09 02:00:00", 2),
            ("e", "two", "v", "Watery_Butter", "c", "Secret", "2026-03-09 03:00:00", 3),
            ("f", "two", "z", "Watery_Butter", "z", "Private", "2026-03-09 03:30:00", 3),
            # The FK only checks that the session exists. Neither direction
            # of a bad legacy link should affect a channel's session results.
            ("g", "one", "w", "wateryXbutter", "x", "Retired", "2026-03-08 04:21:00", 3),
            ("h", "two", "v", "Watery_Butter", "c", "Secret", "2026-03-08 04:20:00", 1),
        )
        options = self.api.options("one", "UTC")
        self.assertEqual(options["timezone"], "America/New_York")
        self.assertEqual([s["session_id"] for s in options["sessions"]], [2, 1])
        self.assertIsNone(options["sessions"][0]["ended_at"])
        self.assertCountEqual(options["rewards"], [
            dict(reward_id="c", reward_title="Daily Check", previous_titles=["Old Check"]),
            dict(reward_id="x", reward_title="Retired", previous_titles=[]),
        ])
        self.assertEqual(self.api.viewers("one", "WATERY_b"), [dict(user_id="v", user_name="Watery_Butter")])
        self.assertEqual(self.api.viewers("one", "%"), [])
        for invalid in [dict(viewer="%"), dict(viewer_id="z"), dict(reward_id="z"),
                        dict(period="session", session_id=3)]:
            with self.subTest(invalid=invalid):
                r = self.search(**invalid)
                self.assertEqual((r["total_events"], r["unique_viewers"], r["rows"]), (0, 0, []))
        self.assertEqual(self.search(viewer="watery_")["total_events"], 1)
        self.assertEqual(self.search(viewer_id="v")["total_events"], 3)
        filtered = dict(viewer_id="v", reward_id="c", period="session", session_id=1)
        r = self.search(**filtered)
        self.assertEqual((r["total_events"], r["unique_viewers"]), (2, 1))
        self.assertEqual(r["rows"][0]["user_name"], "NewName")
        self.assertEqual(r["rows"][0]["count"], 2)
        self.assertEqual(self.search(view="names", **filtered)["rows"], ["NewName"])
        events = self.search(view="redemptions", **filtered)["rows"]
        self.assertEqual([row["event_id"] for row in events], ["b", "a"])
        self.assertEqual(events[0]["status"], "unfulfilled")

    def test_cross_midnight_session_and_dst_day_including_unlinked_events(self):
        self.seed(
            ("a", "one", "v", "Viewer", "c", "Check", "2026-03-08 04:59:59", 1),
            ("b", "one", "v", "Viewer", "c", "Check", "2026-03-08 05:00:00", 1),
            ("c", "one", "v", "Viewer", "c", "Check", "2026-03-09 03:59:59", None),
            ("d", "one", "v", "Viewer", "c", "Check", "2026-03-09 04:00:00", None),
        )
        def ids(**filters):
            return [row["event_id"] for row in self.search(view="redemptions", **filters)["rows"]]

        self.assertEqual(ids(period="session", session_id=1), ["b", "a"])
        day = dict(period="custom", from_date="2026-03-08", to_date="2026-03-08", browser_timezone="UTC")
        self.assertEqual(ids(**day), ["c", "b"])
        self.assertEqual(ids(), ["d", "c", "b", "a"])
        self.cur.execute("DELETE FROM streak_schedules WHERE twitch_user_id='one'")
        self.assertEqual(ids(**day), ["b", "a"])
        self.assertEqual(self.search(**day)["timezone_source"], "browser")

    def test_exact_historical_name_survives_suggestion_limit(self):
        self.seed(("old", "one", "v0", "Watery_Butter", "c", "Check", "2026-03-08 04:00:00", 1))
        self.seed(*[
            (f"new{i}", "one", f"v{i}", f"watery_butter_{i}", "c", "Check", f"2026-03-08 05:{i:02}:00", 1)
            for i in range(12)
        ])
        suggestions = self.api.viewers("one", "watery_butter")
        self.assertEqual(suggestions[0], dict(user_id="v0", user_name="Watery_Butter"))
        self.assertEqual(len({row["user_id"] for row in suggestions}), len(suggestions))

    def test_tied_pages_copy_and_late_arrival_share_one_snapshot(self):
        self.seed(*[
            (f"id{i:03}", "one", f"v{i:03}", f"user{i:03}", "c", "Check", "2026-03-08 05:00:00", 1)
            for i in range(63)
        ])
        self.seed(("zzz", "one", "v000", "Latest", "c", "Check", "2026-03-08 05:00:00", 1))
        first = self.search()
        self.assertEqual((first["total_events"], first["unique_viewers"], len(first["rows"])), (64, 63, 50))
        snapshot = first["snapshot"]
        self.seed(("zzzz", "one", "new", "NewUser", "c", "Check", "2026-03-08 05:00:00", 1))
        second = self.search(snapshot=snapshot, offset=50)
        viewers = first["rows"] + second["rows"]
        self.assertEqual(len(viewers), 63)
        self.assertEqual(len({v["user_id"] for v in viewers}), 63)
        names = self.search(snapshot=snapshot, view="names", offset=50)["rows"]
        self.assertEqual(names, [v["user_name"] for v in viewers])
        self.assertIn("Latest", names)
        self.assertNotIn("NewUser", names)
        events = [e["event_id"] for offset in (0, 50)
                  for e in self.search(snapshot=snapshot, view="redemptions", offset=offset)["rows"]]
        self.assertEqual(events, ["zzz", *[f"id{i:03}" for i in reversed(range(63))]])
        self.assertEqual(self.search()["total_events"], 65)
