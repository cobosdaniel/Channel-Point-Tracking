"""ASGI/TestClient API + EventSub callback + MySQL integration. Run separately: python backend/tests/api_e2e.py.
Twitch HTTP and websocket boundaries are simulated; no external calls are allowed.
"""
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
import unittest
from fastapi.testclient import TestClient
from e2e_server import Harness


class ApiE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h=Harness()
        import logging
        logging.getLogger().setLevel(logging.WARNING)
        cls.client=TestClient(cls.h.app)
        cls.h.sink=lambda payload: cls.client.post('/internal/event',json=payload,headers={'Authorization':'Bearer e2e-internal'}).raise_for_status()

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.h.close()

    def setUp(self):
        self.h.reset()
        self.headers={'Authorization':'Bearer local-e2e-token'}
        self.t=datetime(2026,1,5,12)

    def request(self,method,path,expected=200,**kwargs):
        result=self.client.request(method,path,headers=self.headers,**kwargs)
        self.assertEqual(result.status_code,expected,result.text)
        return result.json()

    def event(self,kind,at,**kw):
        return self.request('POST','/__test/event',json=dict(kind=kind,at=at.isoformat()+'Z',**kw))

    def advance(self,at):
        self.request('POST','/__test/advance',json=dict(at=at.isoformat()+'Z'))

    def total(self):
        rows=self.request('GET','/api/streaks')
        row=next((r for r in rows if r['user_name']=='Viewer'),None)
        return row['streak'] if row else 0

    def finish(self,at,minutes=10):
        self.event('offline',at+timedelta(minutes=minutes))
        self.advance(at+timedelta(minutes=minutes+30))

    def lose(self):
        self.event('online',self.t)
        self.finish(self.t)
        self.assertEqual(self.total(),0)

    def reward(self):
        return self.request('PUT','/api/streak-recovery',json=dict(cost=500,enabled=True))

    def test_api_auth_configuration_validation_and_reward_boundaries(self):
        self.assertEqual(self.client.get('/api/streaks').status_code,401)
        self.assertEqual(self.request('GET','/api/me')['login'],'e2e_streamer')
        self.assertEqual(self.request('POST','/api/streak-reward',json={'reward_id':'check'})['reward_id'],'check')
        self.request('POST','/api/streak-schedule',json={'scheduled_days':[{'day':'Mon','start':'12:00','end':'13:00'}],'timezone':'UTC'})
        self.assertEqual(self.request('GET','/api/streak-schedule')['scheduled_days'][0]['start'],'12:00')
        self.assertTrue(self.reward()['enabled'])
        self.request('PUT','/api/streak-recovery',expected=422,json=dict(cost=0,enabled=True))
        self.request('POST','/api/streak-reward',expected=422,json={'reward_id':'recovery'})
        self.assertNotIn('recovery',[r['id'] for r in self.request('GET','/api/rewards')])
        self.assertEqual(self.client.post('/internal/event',json={}).status_code,401)

    def analytics_session(self, start, end, channel='9001', version=1):
        self.h.sql("""INSERT INTO stream_sessions (twitch_user_id, started_at, ended_at, rules_version)
            VALUES (%s,%s,%s,%s)""", (channel, start, end, version))
        return self.h.sql("SELECT MAX(id) AS id FROM stream_sessions WHERE twitch_user_id=%s", (channel,))[0]['id']

    def test_analytics_calendar_stream_and_history_agree(self):
        report = '/api/analytics/summary'
        recap = '/api/analytics/recap'
        self.assertIsNone(self.request('GET', recap))
        self.h.db.save_streak_schedule('9001', [], 'America/New_York')
        self.h.db.upsert_streamer('9002', 'second_streamer', 'e2e-client')
        self.addCleanup(self.h.db.delete_streamer_account, '9002')
        # New York spring-forward day runs from 05:00 UTC through 03:59:59 the next day.
        midnight = datetime(2026, 3, 8, 5)
        overnight = self.analytics_session(midnight - timedelta(hours=1), midnight + timedelta(hours=2))
        live = self.analytics_session(midnight + timedelta(hours=21), None)
        self.h.now = midnight + timedelta(hours=22)
        self.h.set_twitch_status(dict(live=True, started_at=(midnight + timedelta(hours=21)).isoformat() + 'Z'))
        self.h.live_status.refresh_cycle(['9001'])
        foreign = self.analytics_session(midnight, None, channel='9002')
        for event, channel, viewer, title, hours, sid in [
            ('old', '9001', 'x', 'Old name', -1, overnight),
            ('a', '9001', 'x', 'Daily', 0, overnight),
            ('b', '9001', 'x', 'Daily', 21, live),
            ('c', '9001', 'x', 'Daily', 21, live),
            ('d', '9001', '', 'Daily', 22, live),
            ('unlinked', '9001', 'z', 'Retired', 22, None),
            ('after', '9001', 'q', 'Daily', 23, None),
            ('other', '9002', 'p', 'Private', 1, foreign),
            ('badlink', '9002', 'p', 'Private', 1, overnight),
            ('wrongsession', '9001', 'z', 'Retired', 1, foreign),
        ]:
            self.h.db.save_redemption(event, channel, viewer, 'Alias' + event,
                                      'retired' if title == 'Retired' else 'check', title,
                                      midnight + timedelta(hours=hours), 'unfulfilled', sid)
        params = dict(period='custom', from_date='2026-03-08', to_date='2026-03-08', browser_timezone='UTC')
        result = self.request('GET', report, params=params)
        self.assertEqual(result['timezone'], 'America/New_York')
        self.assertEqual(result['summary'], dict(total_events=6, unique_viewers=2, events_without_viewer_id=1,
                                                 unlinked_events=2, stream_count=2, linked_events=4))
        self.assertEqual(result['previous']['total_events'], 1)
        legacy = self.request('GET', '/api/analytics/redemptions-per-stream')
        self.assertEqual([s['redemption_count'] for s in legacy['streams']], [2, 3])
        self.assertEqual([(s['session_id'], s['total_events'], s['unique_viewers']) for s in result['streams']],
                         [(live, 3, 1), (overnight, 1, 1)])
        self.assertEqual([s['session_id'] for s in result['sessions']], [live, overnight])
        self.assertNotIn('Private', str(result))
        self.assertEqual(result['rewards'], [
            dict(reward_id='check', reward_title='Daily', previous_titles=['Old name'], total_events=4, unique_viewers=1, repeat_viewers=1),
            dict(reward_id='retired', reward_title='Retired', previous_titles=[], total_events=2, unique_viewers=1, repeat_viewers=1),
        ])
        community = result['community']
        self.assertEqual((community['first_time'], community['returning']), (1, 1))
        self.assertEqual(community['checkins'], dict(reward_id='check', participants=1,
                                                    repeat_participants=1, also_redeemed=0))
        self.assertEqual(community['excluded_from_activity'], 2)
        self.assertEqual(community['overlap'], [])
        # A later delivery must not move the drilldown off the displayed report.
        self.h.db.save_redemption('late', '9001', 'other', 'New', 'check', 'Daily', midnight, 'unfulfilled', overnight)
        history = self.request('GET', '/api/redemptions/history', params={
            **params, 'reward_id': 'check', 'snapshot': result['snapshot']})
        self.assertEqual(history['total_events'], result['rewards'][0]['total_events'])
        self.request('GET', report, expected=422, params=dict(period='session', session_id=foreign))
        whole = self.request('GET', report, params=dict(period='session', session_id=overnight))
        self.assertEqual((whole['summary']['total_events'], whole['summary']['unique_viewers']), (3, 2))
        self.assertEqual(whole['summary']['stream_count'], 1)
        self.assertIsNone(whole['previous'])
        latest = self.request('GET', recap)
        self.assertEqual((latest['session_id'], latest['total_events'], latest['unique_viewers'],
                          latest['unique_checkins']), (live, 3, 1, 1))
        self.h.db.save_streak_reward('9001', None)
        self.assertIsNone(self.request('GET', recap)['unique_checkins'])
        self.assertIsNone(self.request('GET', report, params=params)['community']['checkins'])

    def test_community_distinct_ids_reward_pairs_and_elapsed_time(self):
        self.h.db.upsert_streamer('9002', 'second_streamer', 'e2e-client')
        self.addCleanup(self.h.db.delete_streamer_account, '9002')
        def at(minutes):
            return self.t + timedelta(minutes=minutes)

        earlier = self.analytics_session(at(-120), at(-60))
        other = self.analytics_session(at(-120), at(-60), channel='9002')
        stream = self.analytics_session(self.t, at(60), version=2)
        self.h.sql("""INSERT INTO stream_segments (session_id,started_at,ended_at)
            VALUES (%s,%s,%s),(%s,%s,%s)""", (stream, self.t, at(10), stream, at(25), at(60)))
        # Two check-ins by one viewer on the same stream count as repeated
        # reward usage, but only a separate broadcast qualifies a return.
        for event, viewer, reward, minutes, sid in [
            ('early', 'one', 'check', -120, earlier),
            ('foreign', 'two', 'check', -120, other),
            ('a', 'one', 'check', 0, stream),
            ('b', 'two', 'check', 1, stream),
            ('c', 'two', 'check', 2, stream),
            ('d', 'one', 'water', 3, stream),
            ('e', 'one', 'water', 4, stream),
            ('f', 'three', 'water', 5, stream),
            ('g', 'three', 'dance', 15, stream),  # reconnect gap
            ('h', 'one', 'dance', 29, stream),    # 14 live minutes
            ('i', 'one', 'dance', 30, stream),    # 15 live minutes
            ('j', '', 'check', 45, stream),       # no viewer ID
            ('k', 'two', 'dance', 49, None),       # different scope
        ]:
            self.h.db.save_redemption(event, '9002' if sid == other else '9001',
                                      viewer, 'Alias' + event, reward, reward,
                                      at(minutes), 'unfulfilled', sid)

        def summary(**params):
            return self.request('GET', '/api/analytics/summary', params=params)

        result = summary(period='session', session_id=stream)
        community = result['community']
        self.assertEqual((community['first_time'], community['returning']), (2, 1))
        self.assertEqual(community['checkins'], dict(reward_id='check', participants=2,
                                                    repeat_participants=1, also_redeemed=1))
        self.assertEqual(community['activity'], [
            dict(minute=0, total_events=7, unique_viewers=3),
            dict(minute=15, total_events=1, unique_viewers=1),
            dict(minute=30, total_events=1, unique_viewers=0),
        ])
        self.assertEqual(community['excluded_from_activity'], 1)
        self.assertEqual({r['reward_id']: r['repeat_viewers'] for r in result['rewards']},
                         {'check': 1, 'water': 1, 'dance': 1})
        self.assertEqual({(r['reward_a'], r['reward_b']): r['unique_viewers'] for r in community['overlap']},
                         {('check', 'dance'): 1, ('check', 'water'): 1, ('dance', 'water'): 2})
        past = summary(period='session', session_id=earlier)['community']
        self.assertEqual((past['first_time'], past['returning']), (1, 0))
        self.assertEqual(past['checkins']['repeat_participants'], 0)
        overall = summary(period='all')['community']
        self.assertEqual((overall['first_time'], overall['returning']), (3, 0))
        self.assertEqual(overall['checkins']['also_redeemed'], 1)
        self.assertEqual(overall['excluded_from_activity'], 2)

    def test_analytics_full_report_and_completed_stream_baseline(self):
        for i in range(26):
            at = self.t + timedelta(days=i)
            sid = self.analytics_session(at, at + timedelta(hours=1))
            for n in range(max(0, i - 20)):
                self.h.db.save_redemption(f'{i}-{n}', '9001', str(n), f'User{n}', 'check', 'Check',
                                          at, 'unfulfilled', sid)
        # A just-ended, reconnectable broadcast isn't a completed comparison.
        pending = self.analytics_session(at + timedelta(days=1), at + timedelta(days=1, hours=1), version=2)
        report = self.request('GET', '/api/analytics/summary', params=dict(period='all'))
        self.assertEqual((len(report['streams']), report['summary']['stream_count']), (27, 27))
        self.assertEqual(report['streams'][0]['session_id'], pending)
        self.assertEqual(report['streams'][-1]['total_events'], 0)
        self.assertEqual((report['summary']['total_events'], report['summary']['unique_viewers']), (15, 5))
        self.assertIsNone(report['previous'])
        comparison = report['recap']
        self.assertEqual((comparison['stream']['session_id'], comparison['sample_size']), (sid, 5))
        self.assertEqual((comparison['median_events'], comparison['median_unique_viewers']), (2, 2))
        latest = self.request('GET', '/api/analytics/recap')
        self.assertEqual((latest['session_id'], latest['unique_checkins']), (pending, 0))

    def test_analytics_empty_and_unlinked_only(self):
        report = '/api/analytics/summary'
        empty = self.request('GET', report, params=dict(period='all'))
        self.assertEqual((empty['sessions'], empty['streams'], empty['rewards']), ([], [], []))
        self.assertTrue(all(value == 0 for value in empty['summary'].values()))
        self.assertIsNone(empty['recap'])
        self.h.db.save_redemption('alone', '9001', 'viewer', 'Name', 'old', 'Retired', self.t, 'unfulfilled')
        unlinked = self.request('GET', report, params=dict(period='all'))
        self.assertEqual(unlinked['summary'], dict(total_events=1, unique_viewers=1, events_without_viewer_id=0,
                                                   unlinked_events=1, stream_count=0, linked_events=0))
        self.assertEqual(unlinked['rewards'][0]['reward_title'], 'Retired')
        self.assertEqual(unlinked['streams'], [])

    def test_history_channel_isolation_and_existing_feed_limits(self):
        path = '/api/redemptions/history'
        self.h.db.upsert_streamer('9002', 'second_streamer', 'e2e-client')
        self.addCleanup(self.h.db.delete_streamer_account, '9002')
        self.h.db.save_session('other-session', '9002')
        other = {'Authorization': 'Bearer other-session'}
        self.h.sql("INSERT INTO stream_sessions (twitch_user_id, started_at) VALUES ('9002', %s)", (self.t,))
        session = self.h.sql("SELECT id FROM stream_sessions WHERE twitch_user_id='9002'")[0]['id']
        self.h.db.save_redemption('foreign', '9002', '1001', 'Private', 'check', 'Other title',
                                  self.t, 'unfulfilled', session)
        for i in range(51):
            self.h.db.save_redemption(f'local-{i}', '9001', str(1001+i), f'Local{i}', 'check', 'Check in',
                                      self.t + timedelta(seconds=i), 'unfulfilled')

        for suffix in ('', '?view=names', '/viewers?q=Private', '/options'):
            self.assertEqual(self.client.get(path + suffix).status_code, 401)
        self.assertEqual(self.client.get('/api/public/e2e_streamer/redemptions/history').status_code, 404)
        self.assertEqual(self.request('GET', path + '/viewers?q=Private'), [])
        options = self.request('GET', path + '/options')
        self.assertEqual(options['sessions'], [])
        self.assertEqual([r['reward_title'] for r in options['rewards']], ['Check in'])
        for view in ('viewers', 'redemptions', 'names'):
            with self.subTest(view=view):
                params = dict(view=view, reward_id='check', viewer_id='1001')
                result = self.request('GET', path, params=params)
                self.assertEqual((result['total_events'], result['unique_viewers']), (1, 1))
                self.assertNotIn('Private', str(result))
                self.assertIn('Local0', str(result))
                params.update(period='session', session_id=session)
                empty = self.request('GET', path, params=params)
                self.assertEqual((empty['total_events'], empty['unique_viewers'], empty['rows']), (0, 0, []))
                theirs = self.client.get(path, params=params, headers=other).json()
                self.assertIn('Private', str(theirs))
                self.assertNotIn('Local', str(theirs))

        recent = self.request('GET', '/api/redemptions')
        self.assertEqual([r['user_name'] for r in recent], [f'Local{i}' for i in range(50, 0, -1)])
        for prefix in ('/api', '/api/public/e2e_streamer'):
            board = self.request('GET', prefix + '/leaderboard?reward_id=check')
            self.assertEqual(len(board), 20)
            self.assertTrue(all(set(row) == {'user_name', 'count'} for row in board))

    def test_actual_redemption_timestamp_qualification_reconnect_and_duplicate_delivery(self):
        self.event('online',self.t)
        self.event('checkin',self.t+timedelta(minutes=1),event_id='duplicate-check')
        self.event('checkin',self.t+timedelta(minutes=1),event_id='duplicate-check')
        self.assertEqual(self.total(),8)
        self.event('offline',self.t+timedelta(minutes=4))
        self.event('online',self.t+timedelta(minutes=33))
        self.event('checkin',self.t+timedelta(minutes=34))
        self.advance(self.t+timedelta(minutes=38,seconds=59))
        self.assertEqual(self.total(),8)
        self.advance(self.t+timedelta(minutes=39))
        self.assertEqual(self.total(),9)
        rows=self.request('GET','/api/redemptions')
        self.assertEqual(len(rows),2)
        self.assertEqual(sorted(r['redeemed_at'] for r in rows),['2026-01-05T12:01:00Z','2026-01-05T12:34:00Z'])
        self.event('offline',self.t+timedelta(minutes=39))
        self.event('online',self.t+timedelta(minutes=69))
        self.event('checkin',self.t+timedelta(minutes=70))
        self.finish(self.t+timedelta(minutes=69))
        self.assertEqual(self.total(),10)
        self.assertEqual(len(self.h.state()['sessions']),2)

    def test_zero_gap_reconnect_ignores_old_offline_retry(self):
        self.event('online',self.t)
        self.event('offline',self.t+timedelta(minutes=5))
        self.event('online',self.t+timedelta(minutes=5))
        self.event('offline',self.t+timedelta(minutes=5))
        self.event('checkin',self.t+timedelta(minutes=6))
        self.advance(self.t+timedelta(minutes=10))
        self.assertEqual(self.total(),9)
        self.assertIsNone(self.h.state()['sessions'][0]['ended_at'])
        self.assertEqual([n['event_type'] for n in self.h.notifications].count('stream_offline'),1)
        status=self.request('GET','/api/public/e2e_streamer/status')
        self.assertTrue(status['live'])
        self.assertIs(status['required_day'],True)
        self.assertTrue(status['counts_toward_streak'])

    def test_free_recovery_next_scheduled_consumes_paid_opportunity(self):
        self.reward();self.lose()
        at=self.t+timedelta(days=1)
        self.event('online',at);self.event('checkin',at+timedelta(minutes=1));self.advance(at+timedelta(minutes=10))
        self.assertEqual(self.total(),9)
        self.event('recovery',at+timedelta(minutes=11),event_id='after-free')
        self.advance(at+timedelta(minutes=12))
        self.assertEqual(self.h.redemptions[0]['status'],'CANCELED')
        self.assertEqual(self.total(),9)

    def test_offline_paid_recovery_and_event_retry_fulfills_once(self):
        self.reward();self.lose()
        at=self.t+timedelta(hours=1)
        self.event('recovery',at,event_id='offline-paid')
        self.event('recovery',at,event_id='offline-paid')
        self.advance(at)
        self.advance(at+timedelta(seconds=20))
        self.assertEqual(self.total(),8)
        self.assertEqual(self.h.redemptions[0]['status'],'FULFILLED')
        self.assertEqual(len(self.h.state()['attempts']),1)

    def test_live_paid_recovery_keeps_pending_earned_checkin(self):
        self.reward();self.lose()
        at=self.t+timedelta(days=1)
        self.event('online',at)
        self.event('recovery',at+timedelta(minutes=1),event_id='live-paid')
        self.event('checkin',at+timedelta(minutes=2))
        self.advance(at+timedelta(minutes=10))
        self.assertEqual(self.total(),9)
        self.assertEqual(self.h.redemptions[0]['status'],'FULFILLED')

    def test_external_refund_unblocks_eligible_free_recovery(self):
        self.reward();self.lose()
        at=self.t+timedelta(days=1)
        self.event('recovery',at-timedelta(minutes=1),event_id='refunded')
        self.event('online',at);self.event('checkin',at+timedelta(minutes=1))
        self.h.twitch_result_override='CANCELED'
        self.advance(at+timedelta(minutes=10))
        self.assertEqual(self.total(),9)
        self.assertTrue(self.h.state()['streaks'][0]['recovery_used'])

    def test_next_scheduled_miss_closes_free_but_points_clock_does_not_reset(self):
        self.reward();self.lose()
        original=self.h.state()['streaks'][0]['lost_at']
        at=self.t+timedelta(days=1);self.event('online',at);self.finish(at)
        self.assertEqual(self.h.state()['streaks'][0]['lost_at'],original)
        self.assertTrue(self.h.state()['streaks'][0]['free_recovery_closed'])
        self.event('recovery',at+timedelta(hours=1),event_id='after-next-miss');self.advance(at+timedelta(hours=1))
        self.assertEqual(self.total(),8)

    def test_seven_day_expiry_refunds(self):
        self.reward();self.lose()
        deadline=self.h.state()['streaks'][0]['lost_at']+timedelta(days=7)
        self.event('recovery',deadline,event_id='expired');self.advance(deadline)
        self.assertEqual(self.total(),0)
        self.assertEqual(self.h.redemptions[0]['status'],'CANCELED')

    def test_bonus_absence_and_attendance_via_configured_schedule(self):
        self.request('POST','/api/streak-schedule',json={'scheduled_days':[{'day':'Tue'}],'timezone':'UTC'})
        self.event('online',self.t);self.finish(self.t)
        self.assertEqual(self.total(),8)
        at=self.t+timedelta(hours=2);self.event('online',at);self.event('checkin',at+timedelta(minutes=1));self.finish(at)
        self.assertEqual(self.total(),9)

    def test_correction_request_is_saved_once_and_is_channel_scoped(self):
        payload=dict(kind='streak_error',stream_started_at='2026-01-05T12:00:00Z',details='Tracker missed the reconnect; verify the streak.')
        first=self.request('POST','/api/stream-corrections',expected=201,json=payload)
        second=self.request('POST','/api/stream-corrections',expected=201,json=payload)
        self.assertEqual(first,second)
        rows=self.request('GET','/api/stream-corrections')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'pending')

    def test_internal_notification_reaches_real_websocket(self):
        with self.client.websocket_connect('/ws?user_id=9001') as websocket:
            self.event('online',self.t)
            event=websocket.receive_json()
            self.assertEqual(event['type'],'stream_online')
            datetime.fromisoformat(event['started_at'])
            self.event('checkin',self.t+timedelta(minutes=1))
            self.assertEqual(websocket.receive_json()['type'],'redemption')
            self.advance(self.t+timedelta(minutes=10))
            self.assertEqual(websocket.receive_json()['type'],'streaks_changed')
            self.assertEqual(self.total(),9)

    def test_parallel_dashboard_requests_do_not_exhaust_pool(self):
        paths=['/api/me','/api/streaks','/api/redemptions','/api/streak-schedule','/api/rewards','/api/streak-recovery']*4
        with ThreadPoolExecutor(max_workers=24) as executor:
            responses=list(executor.map(lambda p:self.client.get(p,headers=self.headers),paths))
        self.assertEqual([r.status_code for r in responses],[200]*len(paths))

    def test_twitch_timeout_after_fulfillment_reconciles_once(self):
        import requests
        from unittest.mock import patch
        self.reward();self.lose();at=self.t+timedelta(hours=1)
        self.event('recovery',at,event_id='remote-timeout')
        original=self.h.twitch
        failed=[False]
        def timeout_once(method,url,channel,params=None,body=None):
            result=original(method,url,channel,params,body)
            if url==self.h.recovery.REDEMPTION_PATH and method=='PATCH' and not failed[0]:
                failed[0]=True
                raise requests.Timeout('Simulated response loss after Twitch committed')
            return result
        with patch.object(self.h.recovery,'twitch_request',side_effect=timeout_once):
            self.advance(at)
            self.advance(at+timedelta(seconds=20))
        self.assertEqual(self.total(),8)
        self.assertEqual(self.h.state()['attempts'][0]['result'],'FULFILLED')

    def test_reports_refresh_expired_status_without_reconciling_streaks(self):
        from unittest.mock import patch
        self.event('online', self.t)
        self.h.now = self.t + timedelta(minutes=1)
        status = self.h.live_status
        with patch.object(status, 'fetch_stream', wraps=self.h.fetch_stream) as fetch, \
                patch.object(status, '_accounting_metadata') as reconcile:
            opts = self.request('GET', '/api/redemptions/history/options')
            self.assertTrue(opts['sessions'][0]['live'])
            report = self.request('GET', '/api/analytics/summary', params={'period': 'all'})
            self.assertTrue(report['streams'][0]['live'])
            fetch.assert_called_once_with('9001')
            self.h.now += timedelta(minutes=1)
            self.h.twitch_live = None
            report = self.request('GET', '/api/analytics/summary', params={'period': 'all'})
            self.assertFalse(report['streams'][0]['live'])
            self.assertEqual(fetch.call_count, 2)
            reconcile.assert_not_called()

    def test_older_missing_offline_does_not_override_a_newer_completed_stream(self):
        older = self.analytics_session(self.t, None)
        latest = self.analytics_session(self.t + timedelta(days=5), self.t + timedelta(days=5, hours=2))
        self.h.db.save_redemption('stale-link', '9001', '1001', 'Viewer', 'check', 'Check',
                                  self.t + timedelta(days=20), 'unfulfilled', older)
        self.assertFalse(self.request('GET', '/api/public/e2e_streamer/status')['live'])
        self.assertEqual(self.request('GET', '/api/analytics/recap')['session_id'], latest)
        options = self.request('GET', '/api/redemptions/history/options')
        self.assertFalse(any(s.get('live') for s in options['sessions']))
        summary = self.request('GET', '/api/analytics/summary', params={'period': 'all'})
        self.assertEqual(summary['community']['activity'], [])
        self.assertEqual(summary['community']['excluded_from_activity'], 1)
        self.assertFalse(any(s.get('live') for s in summary['streams']))
        quiet = self.request('GET', '/api/analytics/summary', params={
            'period': 'custom', 'from_date': '2026-01-15', 'to_date': '2026-01-16'})
        self.assertEqual(quiet['summary']['stream_count'], 0)
        self.event('checkin', self.t + timedelta(days=21), event_id='offline')
        self.assertIsNone(self.h.sql("SELECT session_id FROM redemptions WHERE event_id='offline'")[0]['session_id'])
        self.assertIsNone(self.h.db.end_stream_session('9001', self.t + timedelta(days=22)))
        self.assertIsNone(self.h.sql("SELECT ended_at FROM stream_sessions WHERE id=%s", (older,))[0]['ended_at'])
        self.assertEqual(self.request('GET', '/api/redemptions/history', params={
            'period': 'session', 'session_id': older})['total_events'], 1)

    def test_eventsub_costs_and_sampled_status_recover_after_missed_offline(self):
        status = '/api/public/e2e_streamer/status'
        self.event('online', self.t)
        sid = self.request('GET', status)['session_id']
        for i, cost in enumerate([100, 320, None]):
            self.event('checkin', self.t + timedelta(seconds=i), cost=cost, reward_id='other')
        self.assertEqual([row['reward_cost'] for row in self.h.sql(
            'SELECT reward_cost FROM redemptions WHERE session_id=%s ORDER BY redeemed_at', (sid,))],
            [100, 320, None])
        self.h.set_twitch_status({'live': None})
        self.assertIsNone(self.request('GET', status)['live'])
        self.h.twitch_sample = dict(viewer_count=27, game_id='42', game_name='Game')
        self.h.set_twitch_status({'live': True})
        self.h.live_status.refresh_cycle(['9001'])
        public = self.request('GET', status)
        self.assertTrue(public['live'])
        self.assertFalse({'viewer_count', 'game_id', 'game_name'} & public.keys())
        self.h.set_twitch_status({'live': False})
        self.h.live_status.refresh_cycle(['9001'])
        self.assertFalse(self.request('GET', status)['live'])
        self.assertFalse(self.request('GET', '/api/redemptions/history/options')['sessions'][0]['live'])
        self.assertEqual(self.h.sql('SELECT viewer_count,game_id,game_name FROM stream_samples WHERE session_id=%s', (sid,)),
                         [dict(viewer_count=27, game_id='42', game_name='Game')])
        self.event('checkin', self.t + timedelta(minutes=20), event_id='offline-after-helix')
        self.assertIsNone(self.h.sql("SELECT session_id FROM redemptions WHERE event_id='offline-after-helix'")[0]['session_id'])

    def test_delayed_online_retry_does_not_make_closed_broadcast_look_live(self):
        self.event('online',self.t)
        self.finish(self.t)
        before=len([n for n in self.h.notifications if n['event_type']=='stream_online'])
        self.event('online',self.t,received_at=(self.t+timedelta(hours=1)).isoformat()+'Z')
        self.assertFalse(self.request('GET','/api/public/e2e_streamer/status')['live'])
        self.assertEqual(len([n for n in self.h.notifications if n['event_type']=='stream_online']),before)

    def test_concurrent_recovery_events_fulfill_only_one_shared_opportunity(self):
        self.reward();self.lose();at=self.t+timedelta(hours=1)
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(lambda event_id:self.event('recovery',at,event_id=event_id),['race-a','race-b']))
        self.advance(at)
        self.assertEqual(self.total(),8)
        self.assertEqual(sorted(r['status'] for r in self.h.redemptions),['CANCELED','FULFILLED'])

    def test_another_authenticated_channel_cannot_see_streaks_or_corrections(self):
        self.h.db.upsert_streamer('9002','other_e2e','e2e-client')
        self.h.db.save_session('other-e2e-token','9002')
        headers={'Authorization':'Bearer other-e2e-token'}
        self.assertEqual(self.client.get('/api/streaks',headers=headers).json(),[])
        self.assertEqual(self.client.get('/api/stream-corrections',headers=headers).json(),[])
        self.assertEqual(self.total(),8)


if __name__=='__main__':
    unittest.main(verbosity=2)
