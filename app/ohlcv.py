"""Shared validation for scanner bars before publication and at read time."""
import math


def validate_bar(bar):
    keys = ('open', 'high', 'low', 'close', 'rawClose', 'volume')
    try:
        values = [bar[k] for k in keys]
    except (KeyError, TypeError):
        raise ValueError('Missing OHLCV field') from None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or
           not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError('Invalid OHLCV value')
    if not bar['low'] <= min(bar['open'], bar['close']) <= max(bar['open'], bar['close']) <= bar['high']:
        raise ValueError('Invalid OHLC order')
