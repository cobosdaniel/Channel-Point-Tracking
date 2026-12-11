"""Policy edge cases without DB/network access."""
import sys
from pathlib import Path
import unittest
from datetime import datetime, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'app'))
from broadcast_policy import scheduled, reconnects, live_time, MIN_LIVE_TIME

class BroadcastPolicyTests(unittest.TestCase):
    def test_exact_boundaries(self):
        t=datetime(2026,1,5,12)
        self.assertTrue(reconnects(t,t+timedelta(minutes=29,seconds=59)))
        self.assertFalse(reconnects(t,t+timedelta(minutes=30)))
        self.assertEqual(live_time([dict(started_at=t,ended_at=t+timedelta(minutes=10))],t),MIN_LIVE_TIME)

    def test_downtime_does_not_overlap_scheduled_window(self):
        t=datetime(2026,1,5,12)
        segments=[dict(started_at=t,ended_at=t+timedelta(minutes=5)),dict(started_at=t+timedelta(minutes=25),ended_at=t+timedelta(minutes=30))]
        schedule=dict(days=[dict(day='Mon',start='12:10',end='12:20')],timezone='UTC')
        self.assertFalse(scheduled(segments,schedule,t))

    def test_overnight_schedule_matches_next_day_segment(self):
        t=datetime(2026,1,6,7,30) # Tuesday 00:30 Phoenix, Monday overnight window
        segments=[dict(started_at=t,ended_at=t+timedelta(minutes=10))]
        schedule=dict(days=[dict(day='Mon',start='23:00',end='01:00')],timezone='America/Phoenix')
        self.assertTrue(scheduled(segments,schedule,t))

    def test_stream_crossing_midnight_checks_both_days(self):
        t=datetime(2026,1,5,23,55)
        self.assertTrue(scheduled([dict(started_at=t,ended_at=t+timedelta(minutes=20))],dict(days=[dict(day='Tue')],timezone='UTC'),t))
