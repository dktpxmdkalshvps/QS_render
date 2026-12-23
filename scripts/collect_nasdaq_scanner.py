"""Offline only: Yahoo daily bars + operator-reviewed current NDX roster JSON.

Usage: python scripts/collect_nasdaq_scanner.py --roster data/nasdaq100-roster.json
No DB mutations, credential requirements or request-time external calls.
"""
import argparse
from datetime import datetime,timezone
import gzip,json
from pathlib import Path
import sys
import pandas_market_calendars as mcal

# Support the documented direct invocation from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ohlcv import validate_bar


def collect_one(member,completed):
    import yfinance as yf
    ticker=member['ticker']
    frame=yf.Ticker(ticker.replace('.','-')).history(period='3y',auto_adjust=False,raise_errors=True)
    frame=frame[[d.date().isoformat() in completed for d in frame.index]]
    bars=[]
    for stamp,row in frame.iterrows():
        factor=float(row['Adj Close']/row['Close'])
        bar={'date':stamp.date().isoformat(),'rawClose':float(row['Close']),
             'volume':int(row['Volume']),**{key.lower():float(row[key])*factor for key in ('Open','High','Low','Close')}}
        validate_bar(bar)
        bars.append(bar)
    if len(bars)<21:raise ValueError('Insufficient history')
    return ticker,{**member,'bars':bars}


def main():
    p=argparse.ArgumentParser();p.add_argument('--roster',required=True);p.add_argument('--output',default='data/nasdaq100-scanner.json.gz');a=p.parse_args()
    roster=json.loads(Path(a.roster).read_text());now=datetime.now(timezone.utc)
    schedule=mcal.get_calendar('NASDAQ').schedule(start_date=f'{now.year-4}-01-01',end_date=now.date())
    sessions=[t.date().isoformat() for t in schedule[schedule.market_close<=now].index]
    good={};errors={}
    members=roster['members']
    for index,member in enumerate(members):
        ticker=member['ticker']
        try:
            key,value=collect_one(member,set(sessions));good[key]=value
        except Exception as exc:
            errors[ticker]=type(exc).__name__
            if type(exc).__name__=='YFRateLimitError':
                for remaining in members[index+1:]:errors[remaining['ticker']]='NOT_REQUESTED_RATE_LIMIT'
                break
    if not good:raise RuntimeError('No prices collected; existing snapshot unchanged')
    snapshot={'version':1,'source':'yahoo_daily_current_ndx_v1','fetchedAt':now.isoformat(),
              'sessions':sessions,'roster':roster,'securities':good,'errors':errors}
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');temporary.write_bytes(gzip.compress(json.dumps(snapshot,separators=(',',':'),allow_nan=False).encode(),mtime=0));temporary.replace(path)
    print(json.dumps({'loaded':len(good),'expected':len(roster['members']),'errors':errors,'lastSession':sessions[-1]}))

if __name__=='__main__':main()
