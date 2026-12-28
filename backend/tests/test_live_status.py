"""Offline live-status cache and broadcaster-token contract tests."""
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import requests
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'app'))
import live_status


class LiveStatusUnitTests(unittest.TestCase):
    def setUp(self):
        live_status.clear_cache()
        self.now=datetime(2026,1,5,12)
        self.clock=patch.object(live_status,'_now',side_effect=lambda:self.now)
        self.metadata=patch.object(live_status,'_accounting_metadata',return_value={})
        self.clock.start();self.metadata.start()
        self.addCleanup(self.clock.stop);self.addCleanup(self.metadata.stop)
        self.addCleanup(live_status.clear_cache)

    def test_success_and_error_cache_expire_and_never_keep_live_on_error(self):
        with patch.object(live_status,'fetch_stream',side_effect=[{'started_at':self.now,'stream_id':'one'},requests.Timeout('fake'),None]) as fetch:
            self.assertTrue(live_status.get_status('1')['live'])
            self.now+=timedelta(seconds=29)
            self.assertTrue(live_status.get_status('1')['live'])
            self.now+=timedelta(seconds=1)
            self.assertIsNone(live_status.get_status('1')['live'])
            self.now+=timedelta(seconds=4)
            self.assertIsNone(live_status.get_status('1')['live'])
            self.assertEqual(fetch.call_count,2)
            self.now+=timedelta(seconds=1)
            self.assertFalse(live_status.get_status('1')['live'])
            self.assertEqual(fetch.call_count,3)

    def test_parallel_readers_share_one_fetch(self):
        with patch.object(live_status,'fetch_stream',return_value=None) as fetch:
            with ThreadPoolExecutor(max_workers=8) as executor:
                result=list(executor.map(lambda _:live_status.get_status('1'),range(16)))
            self.assertTrue(all(row['live'] is False for row in result))
            fetch.assert_called_once_with('1')

    def test_broadcaster_token_refresh_once_and_bounded_requests(self):
        db=SimpleNamespace(get_user_token_data=Mock(return_value={'access_token':'old-user-token','client_id':'own-client'}),refresh_access_token=Mock(return_value='new-user-token'))
        unauthorized=Mock(status_code=401)
        success=Mock(status_code=200)
        success.json.return_value={'data':[{'id':'stream','user_id':'1','started_at':'2026-01-05T12:00:00Z'}]}
        with patch.dict(sys.modules,{'db':db}), patch.object(live_status.requests,'get',side_effect=[unauthorized,success]) as get:
            self.assertEqual(live_status.fetch_stream('1')['stream_id'],'stream')
            db.refresh_access_token.assert_called_once_with('1')
            self.assertEqual(get.call_count,2)
            self.assertEqual(get.call_args.kwargs['timeout'],5)
            self.assertEqual(get.call_args.kwargs['headers']['Authorization'],'Bearer new-user-token')
            self.assertEqual(get.call_args.kwargs['headers']['Client-Id'],'own-client')

    def test_malformed_stream_list_is_unknown(self):
        db=SimpleNamespace(get_user_token_data=Mock(return_value={'access_token':'fake','client_id':'own'}),refresh_access_token=Mock())
        response=Mock(status_code=200)
        with patch.dict(sys.modules,{'db':db}), patch.object(live_status.requests,'get',return_value=response):
            for payload in ({'data':[None]}, {'data':[{'id':'stream','user_id':'1','started_at':123}]}):
                live_status.clear_cache()
                response.json.return_value=payload
                self.assertIsNone(live_status.get_status('1')['live'])

    def test_missing_authorization_is_unknown_without_http_request(self):
        db=SimpleNamespace(get_user_token_data=Mock(return_value=None),refresh_access_token=Mock())
        with patch.dict(sys.modules,{'db':db}), patch.object(live_status.requests,'get') as get:
            self.assertIsNone(live_status.get_status('1')['live'])
            get.assert_not_called()

    def test_new_event_wins_over_older_http_result(self):
        def fetch(channel):
            live_status.note_event(channel,True,self.now,self.now)
            return None
        with patch.object(live_status,'fetch_stream',side_effect=fetch):
            self.assertTrue(live_status.get_status('1')['live'])
