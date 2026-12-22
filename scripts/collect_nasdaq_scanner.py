"""Offline only: Yahoo daily bars + operator-reviewed current NDX roster JSON.

Usage: python scripts/collect_nasdaq_scanner.py --roster data/nasdaq100-roster.json
No DB mutations, credential requirements or request-time external calls.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import gzip,json,math
from pathlib import Path
import pandas_market_calendars as mcal
import yfinance as yf


def collect_one(member,completed):
    ticker=member['ticker']
    frame=yf.Ticker(ticker.replace('.','-')).history(period='3y',auto_adjust=False,raise_errors=True)
    frame=frame[[d.date().isoformat() in completed for d in frame.index]]
    bars=[]
    for stamp,row in frame.iterrows():
        factor=float(row['Adj Close']/row['Close'])
        bar={'date':stamp.date().isoformat(),'rawClose':float(row['Close']),
             'volume':int(row['Volume']),**{key.lower():float(row[key])*factor for key in ('Open','High','Low','Close')}}
        if not all(math.isfinite(v) and v>=0 for k,v in bar.items() if k!='date') or min(bar[k] for k in ('open','high','low','close','rawClose'))<=0:
            raise ValueError('Invalid OHLCV')
        bars.append(bar)
    if len(bars)<21:raise ValueError('Insufficient history')
    return ticker,{**member,'bars':bars}


def main():
    p=argparse.ArgumentParser();p.add_argument('--roster',required=True);p.add_argument('--output',default='data/nasdaq100-scanner.json.gz');a=p.parse_args()
    roster=json.loads(Path(a.roster).read_text());now=datetime.now(timezone.utc)
    schedule=mcal.get_calendar('NASDAQ').schedule(start_date=f'{now.year-4}-01-01',end_date=now.date())
    sessions=[t.date().isoformat() for t in schedule[schedule.market_close<=now].index]
    good={};errors={}
    with ThreadPoolExecutor(max_workers=1) as pool:
        futures={pool.submit(collect_one,m,set(sessions)):m['ticker'] for m in roster['members']}
        for f in as_completed(futures):
            ticker=futures[f]
            try:key,value=f.result();good[key]=value
            except Exception as exc:
                errors[ticker]='NOT_REQUESTED_RATE_LIMIT' if f.cancelled() else type(exc).__name__
                if type(exc).__name__=='YFRateLimitError':
                    for pending in futures:
                        if pending is not f:pending.cancel()
    if not good:raise RuntimeError('No prices collected; existing snapshot unchanged')
    snapshot={'version':1,'source':'yahoo_daily_current_ndx_v1','fetchedAt':now.isoformat(),
              'sessions':sessions,'roster':roster,'securities':good,'errors':errors}
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');temporary.write_bytes(gzip.compress(json.dumps(snapshot,separators=(',',':'),allow_nan=False).encode(),mtime=0));temporary.replace(path)
    print(json.dumps({'loaded':len(good),'expected':len(roster['members']),'errors':errors,'lastSession':sessions[-1]}))

if __name__=='__main__':main()
