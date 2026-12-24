import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from app.alpaca_data import AlpacaData
from app.alpaca_probe import probe

NOW = datetime(2026, 12, 23, 16, 16, tzinfo=timezone.utc)


class ProbeTests(unittest.TestCase):
    def measure(self, opener, symbols):
        output = io.StringIO()
        with patch.dict(os.environ, ALPACA_API_KEY='fake-key', ALPACA_SECRET_KEY='fake-secret'), redirect_stdout(output):
            passed = probe(symbols, NOW, lambda: AlpacaData(opener, sleep=lambda _: None))
        for secret in ['fake-key','fake-secret','https://','raw-body']:
            self.assertNotIn(secret, output.getvalue())
        return passed, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_401_is_unmeasured_not_zero_coverage(self):
        def denied(request, timeout):
            raise HTTPError(request.full_url,401,'fake-secret',{},io.BytesIO(b'raw-body'))
        passed, reports = self.measure(denied, ['AAPL'])
        self.assertFalse(passed)
        self.assertEqual(len(reports),1)
        self.assertEqual(reports[0]['statuses'], {'401':1})
        self.assertIsNone(reports[0]['coveragePct'])
        self.assertIsNone(reports[0]['successP50Ms'])

    def test_full_roster_retry_and_partial_coverage(self):
        calls = []
        def reply(request, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            calls.append(query)
            self.assertEqual(query['timeframe'],['15Min'])
            self.assertEqual(query['feed'],['sip'])
            self.assertEqual(request.get_header('Apca-api-key-id'),'fake-key')
            self.assertEqual(request.get_header('Apca-api-secret-key'),'fake-secret')
            if len(calls)==2:
                raise HTTPError(request.full_url,429,'limit',{'Retry-After':'2'},None)
            bar = dict(t=query['start'][0],o=1,h=2,l=1,c=2,v=100)
            rows = {s:[bar] for s in query['symbols'][0].split(',') if s!='X501'}
            response = io.BytesIO(json.dumps({'bars':rows}).encode())
            response.status = 200
            return response
        passed, reports = self.measure(reply,[f'X{i}' for i in range(503)])
        self.assertTrue(passed)
        sample, full = reports
        self.assertEqual(sample['valid'],3)
        self.assertEqual(full['statuses'],{'429':1,'200':6})
        self.assertEqual(full['retryWaitSeconds'],2)
        self.assertEqual(full['valid'],502)
        self.assertEqual(full['missing'],['X501'])
        self.assertEqual(full['coveragePct'],round(50200/503,3))
        self.assertGreaterEqual(full['successP95Ms'], full['successP50Ms'])

    def test_empty_valid_response_is_zero(self):
        def empty(request, timeout):
            response = io.BytesIO(b'{"bars":{}}')
            response.status = 200
            return response
        passed, reports = self.measure(empty,['AAPL'])
        self.assertFalse(passed)
        self.assertEqual(reports[-1]['coveragePct'],0)

    def test_request_id_on_auth_error_is_preserved(self):
        def denied(request, timeout):
            raise HTTPError(request.full_url, 401, 'denied', {'X-Request-ID': 'req-abc123'}, None)
        _, reports = self.measure(denied, ['AAPL'])
        self.assertEqual(reports[0]['recentRequestIds'], [{'status':'401', 'id':'req-abc123'}])

    def test_success_request_id_and_invalid_header(self):
        def reply(request, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            bar = dict(t=query['start'][0], o=1, h=2, l=1, c=2, v=100)
            response = io.BytesIO(json.dumps({'bars':{s:[bar] for s in query['symbols'][0].split(',')}}).encode())
            response.status = 200
            response.headers = {'X-Request-ID': 'req-ok'}
            return response
        _, reports = self.measure(reply, ['AAPL'])
        self.assertEqual(reports[0]['recentRequestIds'], [{'status':'200', 'id':'req-ok'}])
        with patch.dict(os.environ, ALPACA_API_KEY='fake-key', ALPACA_SECRET_KEY='fake-secret'):
            api = AlpacaData()
            api._record_request_id({'X-Request-ID':'unsafe\nheader'}, '200')
            self.assertEqual(api.request_ids, [])

    def test_retry_request_ids_are_preserved(self):
        calls = []
        def reply(request, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise HTTPError(request.full_url, 429, 'limit', {'x-request-id':'req-limit', 'Retry-After':'1'}, None)
            query = parse_qs(urlsplit(request.full_url).query)
            bar = dict(t=query['start'][0], o=1, h=2, l=1, c=2, v=100)
            response = io.BytesIO(json.dumps({'bars':{s:[bar] for s in query['symbols'][0].split(',')}}).encode())
            response.status = 200
            response.headers = {'x-request-id':'req-ok'}
            return response
        _, reports = self.measure(reply, ['AAPL'])
        self.assertEqual(reports[0]['recentRequestIds'], [
            {'status':'429', 'id':'req-limit'}, {'status':'200', 'id':'req-ok'}])
