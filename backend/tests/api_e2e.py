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
