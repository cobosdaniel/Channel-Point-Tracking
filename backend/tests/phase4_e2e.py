"""Exercise the actual advanced reports with simulated Twitch and local MySQL.

Run separately with python backend/tests/phase4_e2e.py. No production credentials.
"""
from datetime import datetime, timedelta
import unittest

from fastapi.testclient import TestClient
from e2e_server import Harness


class AdvancedReports(unittest.TestCase):
    path = "/api/analytics/summary"

    @classmethod
    def setUpClass(cls):
        cls.h = Harness()
        cls.addClassCleanup(cls.h.close)
        cls.client = TestClient(cls.h.app)
        cls.addClassCleanup(cls.client.close)

    def setUp(self):
        self.headers = {"Authorization": "Bearer " + self.h.reset()["token"]}

    def report(self, period="all", **filters):
        res = self.client.get(self.path, params=dict(period=period, **filters), headers=self.headers)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["cache-control"], "private, no-store")
        return res.json()

    def session(self, start, end, owner="9001"):
        self.h.sql("INSERT INTO stream_sessions (twitch_user_id,started_at,ended_at) VALUES (%s,%s,%s)",
                   (owner, start, end))
        return self.h.sql("SELECT MAX(id) AS id FROM stream_sessions WHERE twitch_user_id=%s",
                          (owner,))[0]["id"]

    def sample(self, sid, at, count, game):
        self.h.sql("INSERT INTO stream_samples (session_id,sampled_at,viewer_count,game_id,game_name)"
                   " VALUES (%s,%s,%s,%s,%s)", (sid, at, count, game, game))

    def test_midnight_reconnect_partial_minutes_and_ownership(self):
        # Local midnight divides the first segment in two. Two disconnected
        # minutes, one missing observation and a measured zero are distinct.
        midnight = datetime(2026, 2, 1, 7)

        def at(seconds):
            return midnight + timedelta(seconds=seconds)

        self.h.db.save_streak_schedule("9001", [], "America/Phoenix")
        sid = self.session(at(-30), at(330))
        self.h.sql("INSERT INTO stream_segments (session_id,started_at,ended_at)"
                   " VALUES (%s,%s,%s),(%s,%s,%s)", (sid, at(-30), at(120), sid, at(240), at(330)))
        for second, count, game in [(-60, 120, "A"), (0, 60, "A"), (120, 999, "Gap"),
                                    (240, 0, "B"), (300, 240, None)]:
            self.sample(sid, at(second), count, game)

        for index, (second, price) in enumerate([
            (-25, 10), (0, 20), (61, None), (180, 5), (260, 0), (315, 90), (330, 2), (331, 4)
        ]):
            self.h.db.save_redemption(f"local-{index}", "9001", "v", "Sim", "reward", "Reward",
                                      at(second), "unfulfilled", sid if second != 331 else None, price)

        self.h.db.upsert_streamer("9002", "other_sim", "fake")
        self.addCleanup(self.h.db.delete_streamer_account, "9002")
        foreign = self.session(at(0), at(60), "9002")
        self.sample(foreign, at(0), 9999, "Other")
        self.h.db.save_redemption("foreign", "9002", "w", "Other", "reward", "Other",
                                  at(5), "unfulfilled", sid, 9999)
        self.assertEqual(self.client.get(self.path).status_code, 401)
        res = self.client.get(self.path, headers=self.headers,
                              params={"period": "session", "session_id": foreign})
        self.assertEqual(res.status_code, 422)

        report = self.report()
        a, spend = report["audience"], report["spend"]
        # 30s x 120 + 60s x 60 + 60s x 0 + 30s x 240 = 14,400 viewer-seconds.
        self.assertEqual((a["live_seconds"], a["observed_seconds"], a["coverage_pct"]), (240, 180, 75))
        self.assertEqual((a["average_viewers"], a["peak_viewers"], a["viewer_hours"]), (80, 240, 4))
        self.assertEqual((a["observed_events"], a["unobserved_events"]), (4, 4))
        self.assertEqual(a["events_per_100_viewer_hours"], 100)
        games = {g["game_id"]: g for g in a["categories"]}
        self.assertEqual(set(games), {"A", "B", None})
        self.assertEqual(games["B"]["peak_viewers"], 0)
        self.assertIsNone(games["B"]["events_per_100_viewer_hours"])
        self.assertEqual(games["A"]["observed_events"], 2)
        self.assertEqual(games[None]["observed_seconds"], 30)
        self.assertEqual((spend["known_points"], spend["priced_events"], spend["unknown_events"]), (131, 7, 1))
        self.assertEqual(spend["rewards"][0]["known_points"], 131)
        self.assertEqual(spend["streams"][0]["known_points"], 127)
        self.assertEqual(self.report("session", session_id=sid)["spend"]["known_points"], 127)
        day = self.report("custom", from_date="2026-02-01", to_date="2026-02-01")
        self.assertEqual(day["spend"]["known_points"], 121)
        self.assertEqual(day["audience"]["average_viewers"], 72)
        self.assertEqual(day["audience"]["observed_seconds"], 150)
        self.assertEqual(day["audience"]["live_seconds"], 210)
        self.assertEqual(day["audience"]["observed_events"], 3)

    def test_fractional_redemption_matches_its_minute(self):
        # Some installations retain fractional timestamps. A redemption just
        # before the minute boundary belongs to the preceding sample.
        self.h.sql("ALTER TABLE redemptions MODIFY redeemed_at DATETIME(6) NOT NULL")
        self.addCleanup(self.h.sql, "ALTER TABLE redemptions MODIFY redeemed_at DATETIME NOT NULL")
        start = datetime(2026, 2, 1, 12)
        sid = self.session(start, start + timedelta(minutes=2))
        self.sample(sid, start, 5, "First")
        self.sample(sid, start + timedelta(minutes=1), 7, "Second")
        self.h.db.save_redemption("fraction", "9001", "a", "Sim", "r", "Toy",
                                  start + timedelta(seconds=59), "unfulfilled", sid, 1)
        self.h.sql("UPDATE redemptions SET redeemed_at=redeemed_at+INTERVAL 999999 MICROSECOND")
        rows = self.report()["audience"]["categories"]
        self.assertEqual({row["game_id"]: row["observed_events"] for row in rows},
                         {"First": 1, "Second": 0})

    def test_unpriced_and_free_redemptions_are_distinct(self):
        start = datetime(2026, 2, 2)
        for i, cost in enumerate([None, 0]):
            at = start + timedelta(hours=i)
            sid = self.session(at, at + timedelta(minutes=10))
            self.h.db.save_redemption("evt" + str(i), "9001", "a", "Sim", "r", "Toy",
                                      at, "unfulfilled", sid, cost)
            result = self.report("session", session_id=sid)
            self.assertIsNone(result["audience"]["peak_viewers"])
            self.assertIsNone(result["audience"]["average_viewers"])
            self.assertIsNone(result["audience"]["events_per_100_viewer_hours"])
            self.assertEqual(result["spend"]["known_points"], cost)
            self.assertEqual(result["spend"]["unknown_events"], int(cost is None))

    def test_simulated_reports_against_raw_records(self):
        from phase4_simulator import seed
        seed(self.h)
        # Independent SQL over raw observations. The simulator uses whole
        # minutes, so no interval clipping is needed for these full sessions.
        report = self.report()
        self.assertGreater(len(report["streams"]), len(self.report("7d")["streams"]))
        self.assertGreater(len(self.report("7d")["streams"]), 0)
        self.assertEqual(len(self.report("90d")["streams"]), len(report["streams"]))
        raw = self.h.sql("SELECT COUNT(*) AS n, SUM(viewer_count) AS viewers,"
                         " MAX(viewer_count) AS peak FROM stream_samples")[0]
        self.assertGreater(raw["n"], 0)
        audience = report["audience"]
        self.assertEqual(audience["peak_viewers"], raw["peak"])
        self.assertEqual(audience["observed_seconds"], raw["n"] * 60)
        self.assertAlmostEqual(audience["average_viewers"], float(raw["viewers"]) / raw["n"], delta=.05)
        self.assertAlmostEqual(audience["viewer_hours"], float(raw["viewers"]) / 60, delta=.01)
        matched = self.h.sql("""SELECT COUNT(*) AS n FROM redemptions r JOIN stream_samples s
            ON r.session_id=s.session_id AND s.sampled_at<=r.redeemed_at
            AND r.redeemed_at<s.sampled_at+INTERVAL 1 MINUTE""")[0]["n"]
        self.assertEqual(matched, audience["observed_events"])
        self.assertAlmostEqual(audience["events_per_100_viewer_hours"],
                               6000 * matched / float(raw["viewers"]), delta=.05)
        self.assertEqual(sum(c["observed_events"] for c in audience["categories"]), matched)
        self.assertGreaterEqual(len(audience["categories"]), 2)
        all_costs = self.h.sql("SELECT SUM(reward_cost) AS points, COUNT(*)-COUNT(reward_cost) AS missing"
                               " FROM redemptions")[0]
        self.assertEqual(report["spend"]["known_points"], all_costs["points"])
        self.assertEqual(report["spend"]["unknown_events"], all_costs["missing"])
        for row in report["streams"]:
            sid = row["session_id"]
            stream = self.report("session", session_id=sid)
            billed = self.h.sql("SELECT SUM(reward_cost) AS points FROM redemptions WHERE session_id=%s", (sid,))
            self.assertEqual(stream["spend"]["known_points"], billed[0]["points"])
            for key in ("observed_events", "live_seconds", "observed_seconds"):
                self.assertEqual(sum(i[key] for i in stream["audience"]["trend"]), stream["audience"][key])
        self.assertFalse(self.client.get("/api/public/e2e_streamer/status").json()["live"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
