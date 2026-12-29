"""Two real processes importing db.py against a disposable legacy MySQL schema."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


APP = Path(__file__).resolve().parents[1] / 'app'


@unittest.skipUnless(os.getenv('STREAK_TEST_MYSQL_PORT'), 'Set STREAK_TEST_MYSQL_PORT for local MySQL')
class ConcurrentSchemaStartupTests(unittest.TestCase):
    def test_two_processes_wait_then_upgrade_without_replaying_totals(self):
        import mysql.connector
        from cryptography.fernet import Fernet

        database = 'streak_startup_' + uuid.uuid4().hex
        settings = dict(host='127.0.0.1', port=int(os.environ['STREAK_TEST_MYSQL_PORT']),
                        user=os.getenv('STREAK_TEST_MYSQL_USER', 'root'),
                        password=os.getenv('STREAK_TEST_MYSQL_PASSWORD', ''))
        admin = mysql.connector.connect(**settings)
        children = []
        lock_name = None
        try:
            with admin.cursor() as cursor:
                cursor.execute('CREATE DATABASE ' + database)
                cursor.execute('USE ' + database)
                schema = (APP.parent / 'schema.sql').read_text()
                schema = schema[:schema.index('CREATE TABLE IF NOT EXISTS stream_segments')]
                for statement in schema.split(';'):
                    if statement.strip():
                        cursor.execute(statement)
                for table, columns in {
                    'stream_sessions': ('accounting_uncertain', 'rules_version', 'finalized_at'),
                    'redemptions': ('recorded_at', 'reward_cost'),
                    'viewer_streaks': ('lost_at', 'lost_session_id', 'recovery_used',
                        'free_recovery_closed', 'recovery_reserved', 'free_recovery_pending',
                        'free_recovery_baseline'),
                    'streak_recovery_attempts': ('baseline_streak',),
                }.items():
                    for column in columns:
                        cursor.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
                cursor.execute('ALTER TABLE redemptions DROP INDEX idx_redemptions_channel_viewer')
                cursor.execute("INSERT INTO streamers (twitch_user_id,login,client_id) VALUES ('legacy','legacy','test')")
                cursor.execute("""INSERT INTO redemptions
                    (event_id,twitch_user_id,user_id,user_name,reward_id,reward_title,redeemed_at,status)
                    VALUES ('before','legacy','v','Viewer','check','Check','2026-01-01 12:30:00','unfulfilled')""")
                cursor.execute("""INSERT INTO viewer_streaks
                    (twitch_user_id,viewer_twitch_id,user_name,reward_title,current_streak,longest_streak)
                    VALUES ('legacy','viewer','Viewer','__streak__',8,12)""")
                cursor.execute("""INSERT INTO stream_sessions (twitch_user_id,started_at,ended_at)
                    VALUES ('legacy','2026-01-01 12:00:00','2026-01-01 13:00:00')""")
                admin.commit()
                cursor.execute("SELECT CONCAT('fwitz-schema-', LEFT(SHA2(DATABASE(), 256), 40))")
                lock_name = cursor.fetchone()[0]
                cursor.execute('SELECT GET_LOCK(%s, 0)', (lock_name,))
                self.assertEqual(cursor.fetchone()[0], 1)

            env = {**os.environ, 'DB_HOST': '127.0.0.1', 'DB_PORT': str(settings['port']),
                   'DB_USER': settings['user'], 'DB_PASSWORD': settings['password'] or 'test-empty',
                   'DB_NAME': database, 'TOKEN_ENCRYPTION_KEY': Fernet.generate_key().decode(),
                   'PYTHONPATH': str(APP)}
            # Do not discover any real db.env; credentials go only through the environment.
            with tempfile.TemporaryDirectory(prefix='streak-startup-') as cwd:
                code = 'import db; print("schema initialized")'
                if not settings['password']:
                    code = ("import mysql.connector.pooling as p; original=p.MySQLConnectionPool; "
                            "p.MySQLConnectionPool=lambda **kw: original(**{**kw,'password':''}); " + code)
                for _ in range(2):
                    children.append(subprocess.Popen([sys.executable, '-c', code], cwd=cwd, env=env,
                                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
                deadline = time.monotonic() + 15
                waiting = 0
                while time.monotonic() < deadline:
                    with admin.cursor() as cursor:
                        cursor.execute("""SELECT COUNT(*) FROM information_schema.PROCESSLIST
                            WHERE DB=%s AND INFO LIKE 'SELECT GET_LOCK%%'""", (database,))
                        waiting = cursor.fetchone()[0]
                    if waiting == 2 or any(child.poll() is not None for child in children):
                        break
                    time.sleep(0.025)
                self.assertEqual(waiting, 2, 'Both service imports must wait on the same schema lock')
                with admin.cursor() as cursor:
                    cursor.execute('SELECT RELEASE_LOCK(%s)', (lock_name,))
                    self.assertEqual(cursor.fetchone()[0], 1)
                for child in children:
                    stdout, stderr = child.communicate(timeout=30)
                    self.assertEqual(child.returncode, 0, stderr)
                    self.assertIn('schema initialized', stdout)

            with admin.cursor() as cursor:
                cursor.execute('SELECT current_streak,longest_streak FROM viewer_streaks')
                self.assertEqual(cursor.fetchone(), (8, 12))
                cursor.execute('SELECT rules_version,finalized_at,accounting_uncertain FROM stream_sessions')
                self.assertEqual(cursor.fetchone(), (1, None, 0))
                cursor.execute('SELECT COUNT(*) FROM stream_segments')
                self.assertEqual(cursor.fetchone()[0], 0)
                cursor.execute('SELECT COUNT(*) FROM stream_samples')
                self.assertEqual(cursor.fetchone()[0], 0)
                cursor.execute("SELECT reward_cost FROM redemptions WHERE event_id='before'")
                self.assertIsNone(cursor.fetchone()[0])
                cursor.execute("""SELECT event_id, redeemed_at, recorded_at <= UTC_TIMESTAMP(6)
                    FROM redemptions FORCE INDEX (idx_redemptions_channel_viewer)
                    WHERE twitch_user_id='legacy' AND user_id='v'""")
                event, redeemed_at, included = cursor.fetchone()
                self.assertEqual((event, str(redeemed_at), included), ('before', '2026-01-01 12:30:00', 1))
                cursor.execute('SELECT IS_FREE_LOCK(%s)', (lock_name,))
                self.assertEqual(cursor.fetchone()[0], 1)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=10)
            with admin.cursor() as cursor:
                if lock_name:
                    cursor.execute('SELECT RELEASE_LOCK(%s)', (lock_name,))
                    cursor.fetchone()
                cursor.execute('DROP DATABASE IF EXISTS ' + database)
            admin.close()
