"""Offline checks for private sampling through the existing status worker."""
import importlib
from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch


class StreamSampleTests(unittest.TestCase):
    def setUp(self):
        app = Path(__file__).resolve().parents[1] / "app"
        self.db = MagicMock()
        self.db.get_user_token_data.return_value = dict(access_token="test", client_id="test")
        with patch.object(sys, "path", [str(app), *sys.path]), patch.dict(sys.modules, {"db": self.db}):
            sys.modules.pop("stream_samples", None)
            self.samples = importlib.import_module("stream_samples")
            self.status = importlib.import_module("live_status")
        self.status.clear_cache()
        self.addCleanup(self.status.clear_cache)
        self.enterContext(patch.dict(sys.modules, {"db": self.db, "stream_samples": self.samples}))
        self.now = datetime(2026, 1, 1, 1, 2, 59)
        self.start = datetime(2026, 1, 1, 1)
        self.enterContext(patch.object(self.status, "_now", side_effect=lambda: self.now))
        self.metadata = self.enterContext(patch.object(self.status, "_accounting_metadata", return_value={"session_id": 5}))
        self.get = self.enterContext(patch.object(self.status.requests, "get"))
        self.get.return_value.status_code = 200
        self.live = dict(user_id="one", id="stream", viewer_count=0, game_id="42", game_name="Test",
                         started_at="2026-01-01T01:00:00Z")
        self.get.return_value.json.return_value = {"data": [self.live]}

    def test_public_poll_is_private_and_worker_reuses_original_minute_once(self):
        public = self.status.get_status("one")
        self.assertTrue(public["live"])
        for field in ("observation", "viewer_count", "game_id", "game_name"):
            self.assertNotIn(field, public)
        self.db.get_connection.assert_not_called()
        self.now += timedelta(seconds=2)
        self.status.refresh_cycle(["one"])
        self.status.refresh_cycle(["one"])
        self.get.assert_called_once()
        cursor = self.db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.execute.assert_called_once()
        self.assertEqual(cursor.execute.call_args.args[1], (
            datetime(2026, 1, 1, 1, 2), 0, "42", "Test", "one", 5, self.start,
        ))

    def test_invalid_and_unmatched_observations_do_not_create_samples(self):
        for count in (None, -1, True, 1.5, 2**32):
            self.assertFalse(self.samples.save_sample("one", 5, {**self.live, "viewer_count": count}))
        self.assertFalse(self.samples.save_sample("other", 5, self.live))
        self.metadata.return_value = {}
        self.status.refresh_cycle(["one"])
        self.db.get_connection.assert_not_called()

    def test_newer_event_wins_during_fetch_without_sample(self):
        def newer_event(*args, **kwargs):
            self.status.note_event("one", False, self.now)
            return self.get.return_value

        self.get.side_effect = newer_event
        self.status.refresh_cycle(["one"])
        self.db.get_connection.assert_not_called()
        self.assertFalse(self.status.offline_between("one", self.start, self.now - timedelta(seconds=1)))
        self.assertTrue(self.status.offline_between("one", self.start, self.now))
        self.now += timedelta(minutes=20)
        self.assertTrue(self.status.offline_between("one", self.start, self.now))
        self.assertFalse(self.status.offline_between("one", self.now - timedelta(minutes=1), self.now))

    def test_insert_failure_leaves_status_and_accounting_intact(self):
        with patch.object(self.samples, "save_sample", side_effect=RuntimeError("test")), self.assertLogs("live_status", "WARNING"):
            self.status.refresh_cycle(["one"])
        self.assertTrue(self.status.accounting_allowed("one", [{"started_at": self.start}], self.now))
        self.assertTrue(self.status.get_status("one")["live"])
        self.get.assert_called_once()

    def test_only_latest_matching_segment_can_be_labeled_live(self):
        self.status.note_event("one", True, self.now, self.start)
        row = dict(session_id=5, started_at=self.start - timedelta(hours=1), ended_at=None,
                   segment_started_at=self.start, accounting_uncertain=False)
        sessions = [row.copy(), row.copy(), {**row, "ended_at": self.start}]
        self.status.mark_sessions("one", sessions)
        self.assertEqual([s.get("live") for s in sessions], [True, False, None])
        for session in sessions:
            self.assertNotIn("segment_started_at", session)
            self.assertNotIn("accounting_uncertain", session)
        for invalid in ({"accounting_uncertain": True}, {"segment_started_at": row["started_at"]}):
            sessions = [{**row, **invalid}]
            self.status.mark_sessions("one", sessions)
            self.assertFalse(sessions[0]["live"])
        self.get.assert_not_called()
