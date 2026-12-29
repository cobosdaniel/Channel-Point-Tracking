"""Offline regressions: no database, Twitch, or backend HTTP requests.

Run with: python -m unittest discover -s backend/tests -v
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, MagicMock, patch

from cryptography.fernet import Fernet


APP = Path(__file__).resolve().parents[1] / "app"


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, APP / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RedemptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(APP))
        cls.addClassCleanup(sys.path.remove, str(APP))
        # db.py initializes a pool and checks schema at import time. Substitute
        # the pool before importing so tests cannot touch a real database.
        env = dict(DB_HOST="test", DB_PORT="3306", DB_USER="test",
                   DB_PASSWORD="test", DB_NAME="test",
                   TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   INTERNAL_API_KEY="test")
        pool = MagicMock()
        connection = pool.get_connection.return_value
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value
        cursor.__enter__.return_value = cursor
        def schema_query(query, params=None):
            cursor.fetchone.return_value = (1,) if 'GET_LOCK' in query else ("text",)
        cursor.execute.side_effect = schema_query
        with patch.dict(os.environ, env), patch("dotenv.load_dotenv"), patch(
            "mysql.connector.pooling.MySQLConnectionPool", return_value=pool
        ):
            cls.db = load_module("redemption_test_db", "db.py")
            with patch.dict(sys.modules, {"db": cls.db}):
                cls.tracker = load_module("redemption_test_tracker", "track_redemption.py")

    def setUp(self):
        self.conn = Mock()
        self.cursor = self.conn.cursor.return_value
        self.cursor.rowcount = 1
        self.connection_patch = patch.object(self.db, "get_connection", return_value=self.conn)
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.args = ("event-1", "streamer", "viewer", "Viewer", "reward",
                     "Check in", "2026-12-02T12:00:00Z", "unfulfilled")

    def callback(self):
        stop = threading.Event()
        socket = Mock()
        socket.run_forever.side_effect = stop.set
        with patch.object(self.tracker.websocket, "WebSocketApp", return_value=socket) as factory:
            self.tracker.run_tracker_for_streamer(
                dict(twitch_user_id="streamer", access_token="test", client_id="test"), stop
            )
        stop.clear()
        return factory.call_args.kwargs["on_message"]

    def message(self, event_id="event-1"):
        return json.dumps({
            "metadata": {"message_type": "notification", "subscription_type":
                         "channel.channel_points_custom_reward_redemption.add"},
            "payload": {"event": {
                "id": event_id, "user_id": "viewer", "user_name": "Viewer",
                "reward": {"id": "reward", "title": "Check in"},
                "redeemed_at": self.args[6], "status": "unfulfilled",
            }},
        })

    def test_save_returns_insert_status_after_commit(self):
        for count, expected in [(1, True), (0, False)]:
            with self.subTest(rowcount=count):
                self.conn.reset_mock()
                self.cursor.rowcount = count
                self.assertIs(self.db.save_redemption(*self.args), expected)
                self.conn.commit.assert_called_once_with()
                self.conn.rollback.assert_not_called()
                self.cursor.close.assert_called_once_with()
                self.conn.close.assert_called_once_with()

    def test_database_failures_propagate_and_release_connection(self):
        for operation in (self.cursor.execute, self.conn.commit):
            with self.subTest(operation=operation):
                self.conn.reset_mock()
                operation.side_effect = RuntimeError("persistence failed")
                with self.assertRaisesRegex(RuntimeError, "persistence failed"):
                    self.db.save_redemption(*self.args)
                self.conn.rollback.assert_called_once_with()
                self.cursor.close.assert_called_once_with()
                self.conn.close.assert_called_once_with()
                operation.side_effect = None

    def test_repeated_delivery_only_notifies_and_updates_streak_once(self):
        callback = self.callback()
        # Model MySQL's affected-row result for the same event's unique key.
        with patch.object(
            self.tracker, "get_active_session", side_effect=[{"id": 7}, {"id": 8}]
        ), patch.object(self.tracker, "get_streak_reward", return_value="reward") as reward, patch.object(
            self.tracker, "update_viewer_streak_on_redemption",
            return_value={"current_streak": 2, "longest_streak": 3}
        ) as streak, patch.object(self.tracker, "notify_backend") as notify:
            callback(Mock(), self.message())
            self.cursor.rowcount = 0
            callback(Mock(), self.message())
        self.assertEqual([call.args[1] for call in notify.call_args_list],
                         ["redemption", "streak_update"])
        self.assertEqual(notify.call_args_list[0].args[2]["user_id"], "viewer")
        streak.assert_called_once_with("streamer", "viewer", "Viewer", 7)
        reward.assert_called_once_with("streamer")
        self.assertEqual(self.conn.commit.call_count, 2)

    def test_failed_persistence_has_no_redemption_side_effects(self):
        callback = self.callback()
        for operation in (self.cursor.execute, self.conn.commit):
            with self.subTest(operation=operation), patch.object(
                self.tracker, "get_active_session", return_value={"id": 7}
            ), patch.object(self.tracker, "get_streak_reward") as reward, patch.object(
                self.tracker, "update_viewer_streak_on_redemption"
            ) as streak, patch.object(self.tracker, "notify_backend") as notify:
                operation.side_effect = RuntimeError("persistence failed")
                with self.assertRaisesRegex(RuntimeError, "persistence failed"):
                    callback(Mock(), self.message())
                notify.assert_not_called()
                reward.assert_not_called()
                streak.assert_not_called()
                operation.side_effect = None

    def test_schema_lock_released_if_initializer_fails(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value
        cursor.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [('schema-lock',), (1,), (1,)]
        with patch.object(self.db, 'get_connection', return_value=connection), patch.object(
            self.db, '_ensure_token_columns_are_text', side_effect=RuntimeError('DDL failed')
        ):
            with self.assertRaisesRegex(RuntimeError, 'DDL failed'):
                self.db._initialize_schema()
        cursor.execute.assert_called_with('SELECT RELEASE_LOCK(%s)', ('schema-lock',))

    def test_schema_lock_timeout_does_not_run_initializers(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value
        cursor.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [('schema-lock',), (0,)]
        with patch.object(self.db, 'get_connection', return_value=connection), patch.object(
            self.db, '_ensure_token_columns_are_text'
        ) as initialize:
            with self.assertRaisesRegex(RuntimeError, 'schema initialization lock'):
                self.db._initialize_schema()
        initialize.assert_not_called()

    def test_pool_contention_waits_for_a_released_connection(self):
        from mysql.connector.errors import PoolError
        # Call the real function despite this class's normal persistence mock.
        self.connection_patch.stop()
        with patch.object(self.db._pool,'get_connection',side_effect=[PoolError('busy'),self.conn]), patch.object(self.db.time,'sleep') as sleep:
            self.assertIs(self.db.get_connection(),self.conn)
            sleep.assert_called_once_with(0.025)
        self.connection_patch.start()

    def test_pool_contention_timeout_and_non_pool_errors_propagate(self):
        from mysql.connector.errors import PoolError, OperationalError
        self.connection_patch.stop()
        try:
            with patch.object(self.db._pool,'get_connection',side_effect=PoolError('busy')), patch.object(self.db.time,'monotonic',side_effect=[0,6]), patch.object(self.db.time,'sleep') as sleep:
                with self.assertRaises(PoolError):
                    self.db.get_connection()
                sleep.assert_not_called()
            with patch.object(self.db._pool,'get_connection',side_effect=OperationalError('offline')), patch.object(self.db.time,'sleep') as sleep:
                with self.assertRaises(OperationalError):
                    self.db.get_connection()
                sleep.assert_not_called()
        finally:
            self.connection_patch.start()


if __name__ == "__main__":
    unittest.main()
