"""Opt-in disposable MySQL integration tests. Set STREAK_TEST_MYSQL_PORT.
Always uses loopback and a fresh randomly named database; never reads db.env.
"""
import importlib
import os
from pathlib import Path
import sys
import unittest
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(APP))


@unittest.skipUnless(os.getenv('STREAK_TEST_MYSQL_PORT'), 'Set STREAK_TEST_MYSQL_PORT for disposable local MySQL')
class BroadcastIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mysql.connector
        from cryptography.fernet import Fernet
        cls.database = 'streak_test_' + uuid.uuid4().hex
        cls.admin = mysql.connector.connect(host='127.0.0.1', port=int(os.environ['STREAK_TEST_MYSQL_PORT']), user=os.getenv('STREAK_TEST_MYSQL_USER', 'root'), password=os.getenv('STREAK_TEST_MYSQL_PASSWORD', ''))
        c = cls.admin.cursor()
        c.execute('CREATE DATABASE ' + cls.database)
        c.execute('USE ' + cls.database)
        schema = (APP.parent / 'schema.sql').read_text()
        # Exercise the real upgrade path, not only fresh CREATE definitions.
        schema = schema[:schema.index('CREATE TABLE IF NOT EXISTS stream_segments')]
        schema = '\n'.join(line for line in schema.splitlines() if not any(
            field in line for field in ('accounting_uncertain', 'rules_version', 'finalized_at', 'recovery_used',
            'free_recovery_closed', 'recovery_reserved', 'free_recovery_pending', 'free_recovery_baseline', 'baseline_streak')))
        for statement in schema.split(';'):
            if statement.strip():
                c.execute(statement)
        c.execute("INSERT INTO streamers (twitch_user_id,login,client_id) VALUES ('legacy','legacy','test')")
        c.execute("INSERT INTO viewer_streaks (twitch_user_id,viewer_twitch_id,user_name,reward_title,current_streak,longest_streak) VALUES ('legacy','v','v','__streak__',8,12)")
        c.execute("INSERT INTO stream_sessions (twitch_user_id,started_at,ended_at) VALUES ('legacy','2026-01-01 12:00:00','2026-01-01 13:00:00')")
        cls.admin.commit()
        c.close()
        env = dict(DB_HOST='127.0.0.1', DB_PORT=os.environ['STREAK_TEST_MYSQL_PORT'], DB_USER=os.getenv('STREAK_TEST_MYSQL_USER', 'root'),
                   DB_PASSWORD='unused', DB_NAME=cls.database, TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode())
        # Empty local password is explicit; satisfy db.py's nonempty config assertion.
        original = mysql.connector.pooling.MySQLConnectionPool
        class pool(original):
            def __init__(self, **kwargs):
                kwargs['password'] = os.getenv('STREAK_TEST_MYSQL_PASSWORD', '')
                kwargs['pool_name'] = cls.database
                super().__init__(**kwargs)
        with patch.dict(os.environ, env), patch('dotenv.load_dotenv'), patch('mysql.connector.pooling.MySQLConnectionPool', pool):
            cls.db = importlib.import_module('db')
        cls.status_patch = patch('live_status.accounting_allowed', return_value=True)
        cls.status_patch.start()
        cls.logic = importlib.import_module('broadcast_streaks')
        cls.recovery = importlib.import_module('streak_recovery')

    @classmethod
    def tearDownClass(cls):
        cls.status_patch.stop()
        c = cls.admin.cursor()
        c.execute('DROP DATABASE ' + cls.database)
        c.close()
        cls.admin.close()

    def setUp(self):
        self.channel = uuid.uuid4().hex
        self.t = datetime(2026, 1, 5, 12)  # Monday
        self.sql('INSERT INTO streamers (twitch_user_id,login,client_id) VALUES (%s,%s,%s)', (self.channel,self.channel,'test'))
        self.sql("INSERT INTO streak_schedules (twitch_user_id,scheduled_days,reward_title) VALUES (%s,'[]','check')", (self.channel,))

    def sql(self, query, args=()):
        with self.db.get_connection() as conn, conn.cursor(dictionary=True) as c:
            c.execute(query,args)
            rows = c.fetchall() if c.with_rows else []
            conn.commit()
            return rows

    def start(self, at):
        return self.logic.start(self.channel,at,'Mon',True,True)

    def check(self, sid, at, viewer='v'):
        self.sql('INSERT INTO redemptions (event_id,twitch_user_id,user_id,user_name,reward_id,reward_title,redeemed_at,status,session_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)', (uuid.uuid4().hex,self.channel,viewer,viewer,'check','Check',at,'unfulfilled',sid))

    def seed(self, current=8):
        self.sql("INSERT INTO viewer_streaks (twitch_user_id,viewer_twitch_id,user_name,reward_title,current_streak,longest_streak) VALUES (%s,'v','v','__streak__',%s,%s)", (self.channel,current,current))

    def streak(self):
        rows=self.sql("SELECT * FROM viewer_streaks WHERE twitch_user_id=%s AND viewer_twitch_id='v'", (self.channel,))
        return rows[0] if rows else None

    def finish(self, at, minutes=10):
        self.logic.end(self.channel,at+timedelta(minutes=minutes))
        self.logic.process_channel(self.channel,at+timedelta(minutes=minutes+30))

    def lose(self):
        self.seed()
        sid=self.start(self.t)
        self.finish(self.t)
        self.assertEqual(self.streak()['current_streak'],0)
        return sid

    def queue(self, at, event='points'):
        self.recovery.queue_attempt(self.channel,'reward',{'id':event,'user_id':'v','redeemed_at':at.isoformat()+'Z'})
        return self.sql('SELECT * FROM streak_recovery_attempts WHERE event_id=%s',(event,))[0]

    def complete(self, attempt, result):
        with self.db.get_connection() as conn, conn.cursor(dictionary=True) as c:
            self.recovery._complete_attempt(c,attempt,result)
            conn.commit()

    def test_qualification_reconnect_downtime_and_one_credit(self):
        sid=self.start(self.t)
        self.check(sid,self.t+timedelta(minutes=1))
        self.logic.end(self.channel,self.t+timedelta(minutes=4))
        self.assertIsNone(self.streak())
        sid2=self.start(self.t+timedelta(minutes=33))
        self.assertEqual(sid,sid2)
        self.check(sid2,self.t+timedelta(minutes=34))
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=38,seconds=59))
        self.assertIsNone(self.streak())
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=39))
        self.assertEqual(self.streak()['current_streak'],1)
        self.logic.end(self.channel,self.t+timedelta(minutes=39))
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=69))
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=70))
        self.assertEqual(self.streak()['current_streak'],1)
        self.assertEqual(self.start(self.t+timedelta(minutes=33)),sid)

    def test_exact_30_minutes_separate_broadcasts_same_day(self):
        sid=self.start(self.t);self.check(sid,self.t+timedelta(minutes=1))
        self.logic.end(self.channel,self.t+timedelta(minutes=10))
        sid2=self.start(self.t+timedelta(minutes=40))
        self.assertNotEqual(sid,sid2)
        self.check(sid2,self.t+timedelta(minutes=41));self.finish(self.t+timedelta(minutes=40))
        self.assertEqual(self.streak()['current_streak'],2)

    def test_miss_waits_until_window_closes_and_free_recovers(self):
        self.seed();self.start(self.t);self.logic.end(self.channel,self.t+timedelta(minutes=10))
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=39,seconds=59))
        self.assertEqual(self.streak()['current_streak'],8)
        self.logic.process_channel(self.channel,self.t+timedelta(minutes=40))
        self.assertEqual(self.streak()['current_streak'],0)
        at=self.t+timedelta(days=1);sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        self.assertEqual(self.streak()['current_streak'],9)
        self.assertTrue(self.streak()['recovery_used'])
        self.assertEqual(self.queue(at+timedelta(hours=1),uuid.uuid4().hex)['restore_count'],0)

    def test_missing_next_scheduled_closes_free_not_points_or_clock(self):
        self.lose();loss=self.streak()['lost_at']
        at=self.t+timedelta(days=1);self.start(at);self.finish(at)
        self.assertTrue(self.streak()['free_recovery_closed']);self.assertEqual(self.streak()['lost_at'],loss)
        attempt=self.queue(at+timedelta(hours=1),uuid.uuid4().hex)
        self.assertEqual(attempt['restore_count'],8)
        self.complete(attempt,'FULFILLED');self.complete(attempt,'FULFILLED')
        self.assertEqual(self.streak()['current_streak'],8)

    def test_bonus_attendance_and_absence_have_no_penalty(self):
        self.sql("UPDATE streak_schedules SET scheduled_days='[{\"day\":\"Tue\"}]' WHERE twitch_user_id=%s",(self.channel,))
        self.seed();sid=self.start(self.t);self.finish(self.t)
        self.assertEqual(self.streak()['current_streak'],8)
        at=self.t+timedelta(hours=2);sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        self.assertEqual(self.streak()['current_streak'],9)

    def test_exact_seven_days_expires(self):
        self.lose();loss=self.streak()['lost_at']
        attempt=self.queue(loss+timedelta(days=7),uuid.uuid4().hex)
        self.assertEqual(attempt['restore_count'],0)

    def test_pending_points_refund_preserves_next_checkin_free_recovery(self):
        self.lose();at=self.t+timedelta(days=1)
        attempt=self.queue(at-timedelta(hours=1),uuid.uuid4().hex)
        sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        self.assertTrue(self.streak()['free_recovery_pending'])
        self.complete(attempt,'CANCELED')
        self.assertEqual(self.streak()['current_streak'],9)
        self.assertTrue(self.streak()['recovery_used'])

    def test_legacy_total_not_replayed(self):
        self.seed()
        self.sql('INSERT INTO stream_sessions (twitch_user_id,started_at,ended_at) VALUES (%s,%s,%s)',(self.channel,self.t,self.t+timedelta(hours=1)))
        self.logic.process_channel(self.channel,self.t+timedelta(days=1))
        self.assertEqual(self.streak()['current_streak'],8)

    def test_migration_is_additive_and_repeatable(self):
        self.db._ensure_broadcast_rules()
        self.db._ensure_broadcast_rules()
        self.logic.process_channel('legacy',self.t)
        row=self.sql("SELECT current_streak,longest_streak FROM viewer_streaks WHERE twitch_user_id='legacy'")[0]
        self.assertEqual(row,dict(current_streak=8,longest_streak=12))
        self.assertEqual(self.sql("SELECT rules_version FROM stream_sessions WHERE twitch_user_id='legacy'")[0]['rules_version'],1)

    def test_pending_points_keeps_checkin_earned_before_remote_fulfillment(self):
        self.lose();at=self.t+timedelta(days=1)
        attempt=self.queue(at-timedelta(hours=1),uuid.uuid4().hex)
        sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        self.complete(attempt,'FULFILLED');self.complete(attempt,'FULFILLED')
        self.assertEqual(self.streak()['current_streak'],9)

    def test_later_scheduled_miss_clears_deferred_free_recovery(self):
        self.lose();at=self.t+timedelta(days=1)
        attempt=self.queue(at-timedelta(hours=1),uuid.uuid4().hex)
        sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        later=at+timedelta(days=1);self.start(later);self.finish(later)
        self.complete(attempt,'CANCELED')
        self.assertEqual(self.streak()['current_streak'],0)

    def test_concurrent_point_attempts_reserve_only_once(self):
        from concurrent.futures import ThreadPoolExecutor
        self.lose();at=self.t+timedelta(hours=1)
        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts=list(executor.map(lambda _:self.queue(at,uuid.uuid4().hex),range(2)))
        self.assertEqual(sorted(a['restore_count'] for a in attempts),[0,8])

    def test_free_deadline_uses_checkin_before_qualification(self):
        self.lose();deadline=self.streak()['lost_at']+timedelta(days=7)
        at=deadline-timedelta(minutes=5);sid=self.start(at)
        self.check(sid,deadline-timedelta(seconds=1));self.finish(at)
        self.assertEqual(self.streak()['current_streak'],9)

    def test_refund_preserves_bonus_after_deferred_free_checkin(self):
        self.lose();at=self.t+timedelta(days=1)
        attempt=self.queue(at-timedelta(hours=1),uuid.uuid4().hex)
        sid=self.start(at);self.check(sid,at+timedelta(minutes=1));self.finish(at)
        later=at+timedelta(hours=2);sid=self.start(later);self.check(sid,later+timedelta(minutes=1));self.finish(later)
        self.complete(attempt,'CANCELED')
        self.assertEqual(self.streak()['current_streak'],10)

    def test_live_legacy_broadcast_retains_attendance_without_replay(self):
        self.seed()
        self.sql('INSERT INTO stream_sessions (twitch_user_id,started_at) VALUES (%s,%s)',(self.channel,self.t))
        sid=self.sql('SELECT id FROM stream_sessions WHERE twitch_user_id=%s',(self.channel,))[0]['id']
        self.db.update_viewer_streak_on_redemption(self.channel,'v','v',sid)
        self.db.update_viewer_streak_on_redemption(self.channel,'v','v',sid)
        self.assertEqual(self.streak()['current_streak'],9)

    def test_correction_consumes_incorrect_loss_entitlement(self):
        from types import SimpleNamespace
        import stream_corrections
        self.lose()
        with self.db.get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            stream_corrections._correct_viewer_streak(cursor,self.channel,SimpleNamespace(
                viewer_id='v',expected_current=0,expected_last_session_id=None,corrected_current=8))
            conn.commit()
        self.assertEqual(self.streak()['current_streak'],8)
        self.assertTrue(self.streak()['recovery_used'])
        self.assertEqual(self.queue(self.t+timedelta(hours=1),uuid.uuid4().hex)['restore_count'],0)
