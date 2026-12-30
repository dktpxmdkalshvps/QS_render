"""Read-only Alpaca historical market data. Never use the trading endpoint."""
import json
import os
import math
import re
from collections import Counter
from statistics import median
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DATA_URL = 'https://data.alpaca.markets/v2/stocks/bars'


class DataError(RuntimeError):
    pass


class AlpacaData:
    def __init__(self, opener=urlopen, sleep=time.sleep):
        self.key = os.environ.get('ALPACA_API_KEY', '').strip()
        self.secret = os.environ.get('ALPACA_SECRET_KEY', '').strip()
        if not self.key or not self.secret:
            raise DataError('Alpaca credentials are not configured')
        self.opener, self.sleep = opener, sleep

        self.statuses = Counter()
        self.http_ms = []
        self.success_ms = []
        self.retry_wait = 0
        self.request_ids = []

    def metrics(self):
        ok = sorted(self.success_ms)
        return dict(attempts=len(self.http_ms), statuses=dict(self.statuses),
                    httpTotalMs=round(sum(self.http_ms), 2),
                    successP50Ms=round(median(ok), 2) if ok else None,
                    successP95Ms=round(ok[math.ceil(.95*len(ok))-1], 2) if ok else None,
                    retryWaitSeconds=self.retry_wait, recentRequestIds=list(self.request_ids))

    def _record_request_id(self, headers, status):
        """Keep bounded support identifiers only; never log arbitrary headers."""
        value = next((v for k, v in headers.items() if k.lower() == "x-request-id"), None) if headers else None
        if value and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
            self.request_ids.append({"status": status, "id": value})
            self.request_ids = self.request_ids[-100:]

    def _read(self, request):
        started = time.perf_counter()
        status = 'connection_error'
        try:
            with self.opener(request, timeout=45) as response:
                self._record_request_id(getattr(response, "headers", None), str(response.status))
                body = response.read()
                status = str(response.status)
                return body
        except HTTPError as exc:
            status = str(exc.code)
            self._record_request_id(exc.headers, status)
            raise
        finally:
            elapsed = (time.perf_counter() - started)*1000
            self.statuses[status] += 1
            self.http_ms.append(elapsed)
            if status.startswith('2'):
                self.success_ms.append(elapsed)

    def page(self, params):
        request = Request(DATA_URL + '?' + urlencode(params), headers={
            'APCA-API-KEY-ID': self.key, 'APCA-API-SECRET-KEY': self.secret,
            'Accept': 'application/json',
        })
        for attempt in range(4):
            try:
                return json.loads(self._read(request))
            except HTTPError as exc:
                exc.close()
                if exc.code == 429 and attempt < 3:
                    try:
                        delay = int(exc.headers.get('Retry-After', '15'))
                    except (ValueError, TypeError):
                        delay = 15
                    delay = min(60, max(1, delay))
                    self.retry_wait += delay
                    self.sleep(delay)
                    continue
                # Do not log response bodies, headers, request URLs or credentials.
                raise DataError(f'Alpaca market data HTTP {exc.code}') from None
            except Exception as exc:
                raise DataError('Alpaca market data connection failed: ' + type(exc).__name__) from None
        raise DataError('Alpaca rate limit')

    def bars(self, symbols, start, end, adjustment, *, timeframe='1Day'):
        params = dict(symbols=','.join(symbols), timeframe=timeframe, start=start,
                      end=end, adjustment=adjustment, feed='sip', limit=10000, sort='asc')
        seen = set()
        while True:
            data = self.page(params)
            if not isinstance(data.get('bars'), dict):
                raise DataError('Invalid bars response')
            yield data['bars']
            token = data.get('next_page_token')
            if not token:
                break
            if token in seen:
                raise DataError('Repeated pagination token')
            seen.add(token)
            params['page_token'] = token
