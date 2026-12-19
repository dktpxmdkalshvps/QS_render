"""Source-labelled daily market context and exchange-session calendar."""
from datetime import datetime,timedelta,timezone
import os
from sqlalchemy import select
from app.models import ThemeSnapshot
from app.theme_screen import SOURCE,number


def get_market_db():
    # A disabled publisher remains independent of DB availability. Read-only
    # health/preflight checks must not open a session just to return no data.
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip()!=SOURCE:
        yield None
        return
    from app.database import get_db
    yield from get_db()


def collect_market(now):
    import yfinance as yf
    import pandas_market_calendars as mcal
    schedule=mcal.get_calendar('NASDAQ').schedule(start_date=now.date()-timedelta(days=20),end_date=now.date())
    cutoff=schedule[schedule.market_close<=now].index[-1].date()
    indices=[];rates=[];errors=[]
    for symbol,name in [('^GSPC','S&P 500'),('^IXIC','NASDAQ'),('^DJI','Dow Jones'),('^VIX','VIX'),('KRW=X','USD/KRW')]:
        try:
            frame=yf.Ticker(symbol).history(period='1mo',auto_adjust=False,actions=False,timeout=20,raise_errors=True)
            frame=frame[frame.index.date<=cutoff]
            if symbol=='KRW=X':frame=frame[frame.index.date<now.date()]
            if len(frame)<2 or (cutoff-frame.index[-1].date()).days>4:raise ValueError('Stale market history')
            current,prior=(number(float(v)) for v in frame.Close.iloc[-2:].iloc[::-1])
            if current is None or prior is None or min(current,prior)<=0:raise ValueError('Invalid market close')
            if symbol=='KRW=X':rates.append(dict(pair=name,rate=current,change=current-prior,sessionDate=frame.index[-1].date().isoformat()))
            else:indices.append(dict(symbol=symbol,name=name,price=current,change=current-prior,
                changePercent=(current/prior-1)*100,sessionDate=frame.index[-1].date().isoformat()))
        except Exception as exc:errors.append({'symbol':symbol,'error':type(exc).__name__})
    return dict(indices=indices,exchangeRates=rates,lastUpdated=datetime.now(timezone.utc).isoformat(),
        source='Yahoo completed daily market bars',dataStatus='partial' if errors else 'historical',
        message='최근 완료 일봉 기준입니다. 실시간 시세가 아닙니다.',errors=errors)


def published_market(db,now):
    empty=dict(indices=[],exchangeRates=[],lastUpdated=None,dataStatus='unavailable',
               message='시장지수·환율의 실제 수집 결과가 없습니다.')
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip()!=SOURCE:return empty
    row=db.scalar(select(ThemeSnapshot).where(ThemeSnapshot.source==SOURCE,ThemeSnapshot.theme_key=='bugatti',
        ThemeSnapshot.payload['marketData'].as_string().is_not(None)).order_by(ThemeSnapshot.created_at.desc(),ThemeSnapshot.id.desc()).limit(1))
    if row is None:return empty
    stamp=row.created_at.replace(tzinfo=timezone.utc) if row.created_at.tzinfo is None else row.created_at
    if not now-timedelta(hours=72)<=stamp<=now:return empty
    return (row.payload or {}).get('marketData') or empty


def calendar_events(start,days):
    import pandas_market_calendars as mcal
    calendar=mcal.get_calendar('NASDAQ');end=start+timedelta(days=days-1)
    schedule=calendar.schedule(start_date=start,end_date=end)
    by_day={stamp.date():row for stamp,row in schedule.iterrows()}
    events=[]
    for i in range(days):
        day=start+timedelta(days=i)
        if day.weekday()>=5:continue
        row=by_day.get(day)
        if row is None:title='미국 증시 휴장 (NASDAQ 거래소 캘린더)'
        elif row.market_close.tz_convert(calendar.tz).hour<16:
            title='미국 증시 조기 폐장 ('+row.market_close.tz_convert(calendar.tz).strftime('%H:%M')+' ET)'
        else:continue
        events.append(dict(date=day.isoformat(),type='holiday',title=title,importance='high',source='pandas_market_calendars NASDAQ'))
    return events
