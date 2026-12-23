"""Read-only Alpaca historical market data. Never use the trading endpoint."""
import json
import os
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

    def page(self, params):
        request = Request(DATA_URL + '?' + urlencode(params), headers={
            'APCA-API-KEY-ID': self.key, 'APCA-API-SECRET-KEY': self.secret,
            'Accept': 'application/json',
        })
        for attempt in range(4):
            try:
                with self.opener(request, timeout=45) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    try:
                        delay = int(exc.headers.get('Retry-After', '15'))
                    except (ValueError, TypeError):
                        delay = 15
                    self.sleep(min(60, max(1, delay)))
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
