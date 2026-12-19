# Stored-price detail, technical analysis and forecast contracts

The collector now retains the last 1,000 completed exchange-session OHLCV bars.
It rejects gaps, missing adjustment factors and invalid prices. Yahoo's adjusted
close/close ratio adjusts each OHLC bar, then rebases it so the last close equals
the actual latest daily close. These are current revised, dividend/split-adjusted
equivalent historical prices, not a point-in-time replay or real-time quotes.
Volume is the provider's daily volume. Bars and financials are stored once, on
the existing bugatti snapshot for each equity/batch. No new table is required.

## Detail

`GET /stocks/{ticker}?period=1mo|3mo|6mo|1y|2y` reads the selected-source latest
batch (72h expiry). It returns genuine price history, change, stored fundamentals,
quarterly income lines and source/as-of information. It preserves the previous
licensed daily_prices reader when the new source is not selected. Missing source,
invalid/stale history or unsupported securities are not synthesized.

Quarterly revenue uses reported TotalRevenue, then OperatingRevenue if needed;
SEC reported revenue concepts can supplement missing lines. EPS uses actual
diluted EPS in USD/share. Annual-minus-YTD subtraction is never applied to EPS.
The same verified SEC extract is enriched with revenue/EPS standard concepts.
Unavailable issuer-specific lines stay missing, rather than zeros.

## Technical

`GET /analysis/{ticker}/technical?period=...` calculates the full retained history
before trimming the visible period, so a 1mo view still has properly warmed
50/200-session averages. Fields include SMA5/20/50/60/200, Wilder RSI14,
EMA12–EMA26 MACD/EMA9 signal, and SMA20 ±2 population standard deviations.
Warmup values are null. A flat market has RSI50, not a division error.
Signal counts are descriptive equal-vote rules: RSI<30/>70, MACD histogram sign,
5/20/60 ordering and Bollinger excursions; two agreeing votes and a majority
choose buy/sell, otherwise hold. This is not a validated trading strategy.

## Forecast

`GET /analysis/{ticker}/forecast?model=both|drift|arima&days=1..30` uses the latest
252 log returns. Drift projects their mean. ARIMA(1,1,0) uses conditional least
squares on log returns with intercept and phi constrained to [-0.98,0.98].
There is no Prophet implementation: the UI must not label another method Prophet.
The response keeps lastPrice/lastDate/arima, adds drift and a models array with
accurate labels, and omits the unimplemented prophet object. The obsolete
model=prophet parameter is rejected explicitly, rather than silently aliased.

The point is the conditional log-price median. 95% ranges use Gaussian innovation
assumptions and AR propagation (or sqrt(h) for drift); parameter uncertainty and
empirical coverage are not calibrated. Recent up-to-60 one-session prefix-only
walk-forward price errors are shown as MAPE and dollar MAE. This development
diagnostic is not an independent holdout, alpha estimate or performance guarantee.
Future dates are NASDAQ trading sessions including early closes, excluding holidays.

## Market context

Offline collection also stores actual completed daily S&P 500/NASDAQ/Dow/VIX
and USD/KRW bars with original session dates. The public banner only reads that
current stored source. Failures remain missing. Calendar entries are exchange
holidays/early closes from the pinned calendar package, not fabricated earnings/FOMC.

## Recovery

Use the existing target-gated one-time build ingestion procedure and the enriched
SEC snapshot path `data/sec-financials-2026-12-19.json.gz`. After the authorized
deploy completes, clear QS_RUN_THEME_INGEST without another deploy. Keep secrets
in Render and keep all HTTP write methods disabled. Verify actual UI tabs and
all registered US stock APIs after deployment; a successful build alone is insufficient.
