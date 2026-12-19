"""Read one published current batch; never fetch data or write during HTTP."""
from datetime import datetime,timedelta,timezone,date
import math
import os
from fastapi import HTTPException
from sqlalchemy import select
from app.models import Stock,ThemeSnapshot
from app.theme_screen import SOURCE

PERIOD_DAYS={'1mo':31,'3mo':93,'6mo':186,'1y':366,'2y':732}


def unavailable(message):
    raise HTTPException(503,detail={'code':'DATA_UNAVAILABLE','message':message})


def load(db,ticker,now):
    symbol=ticker.strip().upper()
    stock=db.scalar(select(Stock).where(Stock.ticker==symbol,Stock.market.in_(['NASDAQ','NYSE','AMEX'])))
    if stock is None:raise HTTPException(404,detail='Unknown supported US stock')
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip()!=SOURCE:
        unavailable('종목 상세 실데이터 공급원이 아직 설정되지 않았습니다.')
    row=db.scalar(select(ThemeSnapshot).where(ThemeSnapshot.ticker==symbol,ThemeSnapshot.theme_key=='bugatti',
        ThemeSnapshot.source==SOURCE).order_by(ThemeSnapshot.created_at.desc(),ThemeSnapshot.id.desc()).limit(1))
    if row is None:unavailable('수집된 종목 상세 이력이 없습니다.')
    stamp=row.created_at.replace(tzinfo=timezone.utc) if row.created_at.tzinfo is None else row.created_at
    if not now-timedelta(hours=72)<=stamp<=now:unavailable('종목 상세 이력의 수집 시각이 만료되었습니다.')
    payload=row.payload or {};bars=payload.get('history')
    if payload.get('version')!=1 or not isinstance(bars,list) or len(bars)<300:
        unavailable('가격 이력 수집이 아직 완료되지 않았습니다.')
    previous=None
    for b in bars:
        try:
            day=date.fromisoformat(b['date']);o,h,l,c,v=(b[k] for k in ('open','high','low','close','volume'))
            valid=all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in (o,h,l,c,v))
            valid=valid and min(o,h,l,c)>0 and l<=min(o,c)<=max(o,c)<=h and v>=0 and v==int(v)
            valid=valid and day<=now.date() and (previous is None or day>previous)
            if not valid:raise ValueError()
            previous=day
        except (KeyError,ValueError,TypeError):unavailable('가격 이력 정합성 검사가 실패했습니다.')
    if bars[-1]['date']!=payload.get('sessionDate'):unavailable('가격 기준일이 일치하지 않습니다.')
    return stock,payload,stamp


def period_rows(rows,period):
    cutoff=date.fromisoformat(rows[-1]['date'])-timedelta(days=PERIOD_DAYS[period])
    return [r for r in rows if date.fromisoformat(r['date'])>=cutoff]
