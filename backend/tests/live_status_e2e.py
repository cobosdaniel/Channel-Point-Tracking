"""Focused issue65 API/MySQL regressions, plus the existing API flows."""
from datetime import timedelta
from unittest.mock import patch, Mock
import unittest
import requests
import api_e2e


class LiveStatusTests(api_e2e.ApiE2ETests):
    def status(self):
        return self.request('GET','/api/public/e2e_streamer/status')

    def test_stale_open_row_offline_never_invents_time_or_penalizes(self):
        self.h.sql("INSERT INTO stream_sessions (twitch_user_id,started_at,rules_version,counts_toward_streak) VALUES ('9001','2025-06-04 12:00:00',2,0)")
        sid=self.h.state()['sessions'][0]['id']
        self.h.sql("INSERT INTO stream_segments (session_id,started_at) VALUES (%s,'2025-06-04 12:00:00')",(sid,))
        self.h.live_status.clear_cache()
        self.h.twitch_live=None
        self.advance(self.t)
        self.assertIsNone(self.status()['live'])
        self.assertEqual(self.total(),8)
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])
        self.h.set_twitch_status({'live':False})
        self.assertIs(self.status()['live'],False)
        self.advance(self.t+timedelta(seconds=89))
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])
        self.advance(self.t+timedelta(seconds=90))
        row=self.h.state()['sessions'][0]
        self.assertTrue(row['accounting_uncertain'])
        self.assertIsNone(row['ended_at'])
        self.assertFalse(row['counts_toward_streak'])
        self.assertEqual(self.total(),8)

    def test_stale_legacy_offline_checkin_during_grace_does_not_credit(self):
        self.h.sql("INSERT INTO stream_sessions (twitch_user_id,started_at) VALUES ('9001','2025-06-04 12:00:00')")
        self.assertIs(self.status()['live'],False)
        self.event('checkin',self.t+timedelta(seconds=1))
        self.assertEqual(self.total(),8)
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])

    def test_poll_offline_before_exact_event_preserves_qualification(self):
        self.event('online',self.t);self.event('checkin',self.t+timedelta(minutes=1))
        at=self.t+timedelta(minutes=10)
        self.h.time(at.isoformat()+'Z');self.h.set_twitch_status({'live':False})
        self.assertFalse(self.status()['live'])
        self.h.logic.cycle()
        self.assertEqual(self.total(),8)
        self.event('offline',at,received_at=(at+timedelta(seconds=20)).isoformat()+'Z')
        self.assertEqual(self.total(),9)
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])

    def test_reconnect_matches_current_segment_not_broadcast_start(self):
        self.event('online',self.t);self.event('checkin',self.t+timedelta(minutes=1))
        self.event('offline',self.t+timedelta(minutes=4))
        self.event('online',self.t+timedelta(minutes=20))
        self.advance(self.t+timedelta(minutes=26))
        self.assertEqual(self.total(),9)
        self.assertTrue(self.status()['live'])
        self.assertEqual(self.status()['started_at'],'2026-01-05T12:20:00Z')
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])
        self.assertEqual(len(self.h.state()['sessions']),1)

    def test_online_before_late_offline_merges_exact_gap_even_api_unknown(self):
        self.event('online',self.t);self.event('checkin',self.t+timedelta(minutes=1))
        self.event('online',self.t+timedelta(minutes=20))
        self.h.set_twitch_status({'live':None})
        self.assertIsNone(self.status()['live'])
        self.event('offline',self.t+timedelta(minutes=4),received_at=(self.t+timedelta(minutes=20,seconds=20)).isoformat()+'Z')
        rows=self.h.sql('SELECT started_at,ended_at FROM stream_segments ORDER BY id')
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['ended_at'],self.t+timedelta(minutes=4))
        self.event('offline',self.t+timedelta(minutes=26))
        self.assertEqual(self.total(),9)
        self.assertEqual(len(self.h.state()['sessions']),1)

    def test_new_offline_does_not_close_unknown_old_interval(self):
        self.event('online',self.t);self.event('checkin',self.t+timedelta(minutes=1))
        self.event('online',self.t+timedelta(hours=1))
        self.event('offline',self.t+timedelta(hours=1,seconds=30))
        sessions=self.h.state()['sessions']
        self.assertEqual(len(sessions),2)
        self.assertTrue(sessions[0]['accounting_uncertain'])
        self.assertIsNone(sessions[0]['ended_at'])
        self.assertFalse(sessions[1]['counts_toward_streak'])
        self.assertEqual(self.total(),8)

    def test_unknown_pause_resumes_pending_attendance_when_matching_live_returns(self):
        self.event('online',self.t);self.event('checkin',self.t+timedelta(minutes=1))
        self.h.set_twitch_status({'live':None})
        self.advance(self.t+timedelta(minutes=10))
        self.assertEqual(self.total(),8)
        self.h.set_twitch_status({'live':True,'started_at':self.t.isoformat()+'Z'})
        self.advance(self.t+timedelta(minutes=11))
        self.assertEqual(self.total(),9)
        self.assertFalse(self.h.state()['sessions'][0]['accounting_uncertain'])

    def test_unknown_poll_does_not_overrule_newly_delivered_fresh_event(self):
        self.h.set_twitch_status({'live':None})
        self.h.time((self.t+timedelta(seconds=1)).isoformat()+'Z')
        self.assertIsNone(self.status()['live'])
        # Test the tracker observation itself; API invalidation in another process
        # deliberately re-queries Twitch but cannot erase this event's truth.
        self.h.live_status.note_event('9001',True,self.t,self.t)
        self.assertTrue(self.h.live_status.accounting_allowed('9001',[{'started_at':self.t,'ended_at':None}],self.h.now))

    def test_internal_notification_invalidates_api_process_cache(self):
        self.h.set_twitch_status({'live':True,'started_at':self.t.isoformat()+'Z'})
        self.assertTrue(self.status()['live'])
        self.h.twitch_live=False
        self.client.post('/internal/event',json={'broadcaster_id':'9001','event_type':'stream_offline','data':{}},headers={'Authorization':'Bearer e2e-internal'}).raise_for_status()
        self.assertFalse(self.status()['live'])

    def test_refresh_timeout_unknown_returns_all_pool_connections(self):
        unauthorized=Mock(status_code=401)
        self.h.live_status.clear_cache()
        with patch.object(self.h.live_status,'fetch_stream',self.h.real_fetch_stream), patch('requests.get',return_value=unauthorized), patch('requests.post',side_effect=requests.Timeout('simulated')):
            for _ in range(7):
                self.h.live_status.invalidate('9001')
                self.assertIsNone(self.status()['live'])
        self.assertEqual(self.h.db._pool._cnx_queue.qsize(),5)
        self.assertEqual(self.total(),8)

    def test_worker_reconciles_before_accounting_on_first_cycle(self):
        calls=[]
        stop=Mock()
        stop.is_set.side_effect=[False,True]
        with patch.object(self.h.live_status,'refresh_cycle',side_effect=lambda:calls.append('status')), patch.object(self.h.logic,'cycle',side_effect=lambda cb:calls.append('accounting')), patch.object(self.h.recovery,'recovery_cycle',side_effect=lambda cb:calls.append('recovery')):
            self.h.recovery.run_recovery_worker(stop,Mock())
        self.assertEqual(calls,['status','accounting','recovery'])


if __name__=='__main__':
    unittest.main(verbosity=2)
