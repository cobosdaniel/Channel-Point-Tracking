"""Isolated local API/EventSub harness; never imported by the production app.
Run: python backend/tests/e2e_server.py
Uses the local compose MySQL credentials, a unique disposable schema, and fake Twitch.
"""
import atexit
from contextlib import ExitStack
from datetime import datetime, timezone
import importlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import uuid
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend' / 'app'))


def local_mysql_settings():
    # Credentials stay inside this process; only the documented local service is used.
    compose = (ROOT / 'docker-compose.yml').read_text()
    password = os.getenv('STREAK_TEST_MYSQL_PASSWORD')
    if password is None:
        password = re.search(r'^\s+MYSQL_ROOT_PASSWORD:\s*(\S+)', compose, re.M).group(1)
    return dict(host='127.0.0.1', port=int(os.getenv('STREAK_TEST_MYSQL_PORT', '3307')),
                user=os.getenv('STREAK_TEST_MYSQL_USER', 'root'), password=password)


class Harness:
    def __init__(self):
        import mysql.connector
        from cryptography.fernet import Fernet
        self.stack = ExitStack()
        self.settings = local_mysql_settings()
        self.database = 'streak_e2e_' + uuid.uuid4().hex
        self.admin = mysql.connector.connect(**self.settings)
        with self.admin.cursor() as c:
            c.execute('CREATE DATABASE ' + self.database)
            c.execute('USE ' + self.database)
            for statement in (ROOT / 'backend' / 'schema.sql').read_text().split(';'):
                if statement.strip():
                    c.execute(statement)
        self.admin.commit()
        self.stack.enter_context(patch('dotenv.load_dotenv'))
        self.stack.enter_context(patch.dict(os.environ, dict(
            DB_HOST='127.0.0.1', DB_PORT=str(self.settings['port']), DB_USER=self.settings['user'],
            DB_PASSWORD=self.settings['password'], DB_NAME=self.database,
            TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(), TWITCH_CLIENT_ID='e2e-client',
            TWITCH_CLIENT_SECRET='e2e-secret', TWITCH_REDIRECT_URI='http://127.0.0.1:18000/auth/twitch/callback',
            FRONTEND_BASE_URL='http://127.0.0.1:15173', INTERNAL_API_KEY='e2e-internal',
            BACKEND_INTERNAL_URL='http://127.0.0.1:18000')))
        self.db = importlib.import_module('db')
        self.main = importlib.import_module('main')
        self.tracker = importlib.import_module('track_redemption')
        self.logic = importlib.import_module('broadcast_streaks')
        self.recovery = importlib.import_module('streak_recovery')
        self.live_status = importlib.import_module('live_status')
        self.app = self.main.app
        # Test harness owns deterministic ticking; never connect a real EventSub worker.
        self.app.router.on_startup.clear()
        self.app.router.on_shutdown.clear()
        self.main.limiter.enabled = False
        self.stack.enter_context(patch.object(self.main, 'start_tracker'))
        self.now = datetime(2026, 1, 5, 12)
        harness = self
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return harness.now.replace(tzinfo=timezone.utc).astimezone(tz) if tz else harness.now
        for module in (self.tracker, self.logic, self.recovery, self.live_status):
            self.stack.enter_context(patch.object(module, 'datetime', Clock))
        self.outbound = []
        self.notifications = []
        self.rewards = []
        self.redemptions = []
        self.twitch_result_override = None
        import requests
        original_request = requests.sessions.Session.request
        def guarded(session, method, url, **kwargs):
            if url.startswith('http://127.0.0.1:18000/'):
                return original_request(session, method, url, **kwargs)
            raise AssertionError('External network blocked in E2E harness: ' + url.split('?')[0])
        self.stack.enter_context(patch('requests.sessions.Session.request', guarded))
        self.stack.enter_context(patch.object(self.recovery, 'twitch_request', self.twitch))
        self.real_fetch_stream = self.live_status.fetch_stream
        self.stack.enter_context(patch.object(self.live_status, 'fetch_stream', self.fetch_stream))
        self.stack.enter_context(patch.object(self.main, 'fetch_custom_rewards', self.custom_rewards))
        self.sink = None
        for module in (self.tracker, self.main):
            self.stack.enter_context(patch.object(module, 'notify_backend', self.notify))
        self.reset()
        self.routes()
        self.closed = False
        atexit.register(self.close)

    def close(self):
        if getattr(self, 'closed', False):
            return
        self.closed = True
        with self.admin.cursor() as c:
            c.execute('DROP DATABASE ' + self.database)
        self.admin.close()
        self.stack.close()

    def sql(self, query, args=()):
        with self.db.get_connection() as conn, conn.cursor(dictionary=True) as c:
            c.execute(query, args)
            result = c.fetchall() if c.with_rows else []
            conn.commit()
            return result

    def reset(self, current_streak=8):
        self.now = datetime(2026,1,5,12)
        self.twitch_live = False
        self.twitch_started_at = None
        self.twitch_stream_id = 'fake-current-stream'
        self.twitch_sample = {}
        self.live_status.clear_cache()
        self.db.delete_streamer_account('9001')
        self.db.upsert_streamer('9001','e2e_streamer','e2e-client')
        self.db.save_tokens('9001','fake-access','fake-refresh',3600,['channel:manage:redemptions','channel:read:redemptions'])
        self.db.save_session('local-e2e-token','9001')
        self.db.save_streak_reward('9001','check')
        self.db.save_streak_schedule('9001',[],'UTC')
        self.sql("INSERT INTO viewer_streaks (twitch_user_id,viewer_twitch_id,user_name,reward_title,current_streak,longest_streak) VALUES ('9001','1001','Viewer','__streak__',%s,%s)", (current_streak,current_streak))
        self.main.user_tokens.clear()
        self.notifications.clear()
        self.rewards.clear()
        self.redemptions.clear()
        self.outbound.clear()
        self.twitch_result_override = None
        stop = threading.Event()
        socket = Mock()
        socket.run_forever.side_effect = stop.set
        with patch.object(self.tracker.websocket,'WebSocketApp',return_value=socket) as factory:
            self.tracker.run_tracker_for_streamer(dict(twitch_user_id='9001',access_token='fake',client_id='e2e-client'),stop,self.recovery.record_recovery_event)
        stop.clear()
        self.callback = factory.call_args.kwargs['on_message']
        return dict(token='local-e2e-token',login='e2e_streamer',broadcaster_id='9001',now=self.iso())

    def iso(self):
        return self.now.isoformat()+'Z'

    def time(self, at):
        self.now = datetime.fromisoformat(at.replace('Z','+00:00')).astimezone(timezone.utc).replace(tzinfo=None)

    def notify(self, broadcaster_id, event_type, data):
        payload=dict(broadcaster_id=broadcaster_id,event_type=event_type,data=data)
        self.notifications.append(payload)
        if self.sink:
            self.sink(payload)

    async def custom_rewards(self, user_id):
        return [dict(id='check',title='Check in',cost=1),*self.rewards]

    def twitch(self, method, url, streamer_id, params=None, body=None):
        params, body = params or {}, body or {}
        self.outbound.append(dict(method=method,url=url,params=params,body=body))
        if url == self.recovery.REDEMPTION_PATH:
            rows=[r for r in self.redemptions if (not params.get('id') or r['id']==params['id']) and (not params.get('status') or r['status']==params['status'])]
            if method=='PATCH':
                for row in rows:
                    row['status']=self.twitch_result_override or body['status']
            return dict(data=rows,pagination={})
        if method=='POST':
            reward=dict(id='recovery',title=body['title'],cost=body['cost'],is_enabled=body['is_enabled'],is_paused=False)
            self.rewards.append(reward)
            return dict(data=[reward])
        rows=[r for r in self.rewards if not params.get('id') or r['id']==params['id']]
        if method=='PATCH':
            for row in rows:
                row.update(body)
        return dict(data=rows)

    def event(self, payload):
        self.time(payload.get('received_at',payload['at']))
        event_at=payload['at']
        kind=payload['kind']
        event_id=payload.get('event_id') or uuid.uuid4().hex
        if kind in ('online','offline'):
            duplicate_offline = (kind == 'offline' and self.twitch_live and self.twitch_started_at is not None
                                 and datetime.fromisoformat(event_at.replace('Z','+00:00')).replace(tzinfo=None) <= self.twitch_started_at)
            if not payload.get('received_at') and not duplicate_offline:
                self.twitch_live = kind == 'online'
                if self.twitch_live:
                    self.twitch_started_at = datetime.fromisoformat(event_at.replace('Z','+00:00')).replace(tzinfo=None)
            typ='stream.'+kind
            event=dict(id=event_id,broadcaster_user_id='9001',started_at=event_at)
        else:
            typ='channel.channel_points_custom_reward_redemption.add'
            event=dict(id=event_id,user_id=payload.get('viewer_id','1001'),user_name=payload.get('user_name','Viewer'),
                       reward=(dict(id='recovery',title='Recovery') if kind=='recovery' else
                               dict(id=payload.get('reward_id','check'),title=payload.get('reward_title','Check in'))),
                       redeemed_at=event_at,status='unfulfilled')
            if 'cost' in payload:
                event['reward']['cost'] = payload['cost']
            if kind=='recovery' and not any(r['id']==event_id for r in self.redemptions):
                self.redemptions.append({**event,'status':'UNFULFILLED'})
        self.callback(Mock(),json.dumps(dict(metadata=dict(message_type='notification',subscription_type=typ,message_timestamp=event_at),payload=dict(event=event))))
        return dict(event_id=event_id,now=self.iso())

    def advance(self, at):
        self.time(at)
        self.live_status.refresh_cycle(['9001'])
        self.logic.cycle(self.notify)
        self.recovery.recovery_cycle(self.notify)
        return dict(now=self.iso())

    def state(self):
        return dict(now=self.iso(),streaks=self.sql("SELECT * FROM viewer_streaks WHERE twitch_user_id='9001'"),
                    sessions=self.sql("SELECT * FROM stream_sessions WHERE twitch_user_id='9001'"),
                    attempts=self.sql("SELECT * FROM streak_recovery_attempts WHERE twitch_user_id='9001'"),
                    notifications=self.notifications,redemptions=self.redemptions)

    def fetch_stream(self, channel):
        if self.twitch_live is None:
            raise ValueError('Simulated Twitch unavailable')
        if not self.twitch_live:
            return None
        return dict(stream_id=self.twitch_stream_id, started_at=self.twitch_started_at,
                    user_id=channel, **self.twitch_sample)

    def set_twitch_status(self, payload):
        self.twitch_live = payload['live']
        if payload.get('started_at'):
            self.twitch_started_at = datetime.fromisoformat(payload['started_at'].replace('Z','+00:00')).replace(tzinfo=None)
        self.twitch_stream_id = payload.get('stream_id',self.twitch_stream_id)
        self.live_status.invalidate('9001')
        return {'ok': True}

    def routes(self):
        @self.app.post('/__test/twitch-status')
        def twitch_status(payload: dict):
            return self.set_twitch_status(payload)
        @self.app.post('/__test/expire-status')
        def expire_status():
            self.live_status.invalidate('9001')
            return {'ok': True}
        @self.app.post('/__test/reset')
        def reset(payload: dict):
            return self.reset(payload.get('current_streak',8))
        @self.app.post('/__test/event')
        def event(payload: dict):
            return self.event(payload)
        @self.app.post('/__test/advance')
        def advance(payload: dict):
            return self.advance(payload['at'])
        @self.app.get('/__test/state')
        def state():
            return self.state()


if __name__=='__main__':
    import requests
    import uvicorn
    harness=Harness()
    harness.sink=lambda payload: requests.post('http://127.0.0.1:18000/internal/event',json=payload,headers={'Authorization':'Bearer e2e-internal'},timeout=10).raise_for_status()
    server=uvicorn.Server(uvicorn.Config(harness.app,host='127.0.0.1',port=18000,log_level='warning'))
    @harness.app.post('/__test/shutdown')
    def shutdown():
        server.should_exit=True
        return {'ok': True}
    try:
        server.run()
    finally:
        harness.close()
