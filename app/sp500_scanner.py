"""Read private snapshots using SQLite read-only connections."""
from datetime import datetime, timedelta, timezone
import json
import math
import sqlite3
from statistics import fmean
from app.research_screen import DISCLAIMER
from app.sp500_collect import sessions_at


def read_scan(path, asof=None, z_min=.6, adv_min=20_000_000, cost_bps=10, above_ma=False, ticker=None, now=None):
    with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        meta = json.loads(db.execute("SELECT value FROM metadata WHERE key='snapshot'").fetchone()[0])
        if meta['version'] != 1 or meta['source'] != 'alpaca_sip_adjusted':
            raise ValueError('Unsupported snapshot')
        days = meta['sessions']
        actual_latest = db.execute('SELECT MAX(day) FROM bars').fetchone()[0]
        if actual_latest is None:
            raise ValueError('Empty snapshot')
        asof = asof or actual_latest
        if asof not in days:
            raise ValueError('제공된 거래일 중 기준일을 선택하세요.')
        members = {m['ticker']:m for m in meta['roster']['members']}
        expected = len(members)
        minimum = math.ceil(expected * .95)
        def rows_for_day():
            return db.execute("""SELECT f.*,b.ret AS benchmark,b.n FROM features f
              LEFT JOIN benchmark b ON b.day=f.day WHERE f.day=? ORDER BY f.z DESC,f.ticker""",(asof,))
        rows = []
        evaluated = 0
        for r in rows_for_day():
            evaluated += 1
            if r['price'] < 5 or r['z'] < z_min or r['adv'] < adv_min or (above_ma and r['ma'] != 1):
                continue
            m = members[r['ticker']]
            excess = r['ret'] - r['benchmark'] if r['ret'] is not None and r['n'] is not None and r['n'] >= minimum else None
            rows.append(dict(ticker=r['ticker'],name=m['name'],sector=m.get('sector'),price=r['price'],
                z20=r['z'],volumeRatio=r['ratio'],adv20=r['adv'],changePct=r['change'],
                aboveMa200=None if r['ma'] is None else bool(r['ma']),
                excess5NetPct=100*(excess-2*cost_bps/10000) if excess is not None else None))
        # Aggregate the same trailing signal-date sample as the NASDAQ screen.
        history_days = [d for d in days if d <= asof][-252:]
        # Features exist only for the latest 252 sessions in this snapshot.
        history_start = history_days[0]
        counts = [0,0]; total = 0.; worst = None; hits = 0
        cells = [[0,0,0.,None,0] for _ in range(20)]
        query = """SELECT f.price,f.z,f.adv,f.ma,f.ret,b.ret AS benchmark,b.n FROM features f
            LEFT JOIN benchmark b ON b.day=f.day WHERE f.day BETWEEN ? AND ?"""
        for r in db.execute(query,(history_start,asof)):
            if r['price'] < 5 or (above_ma and r['ma'] != 1): continue
            net = (100*(r['ret']-r['benchmark']-2*cost_bps/10000)
                   if r['ret'] is not None and r['n'] is not None and r['n'] >= minimum else None)
            zi = 0 if r['z']<0 else 1 if r['z']<1 else 2 if r['z']<2 else 3 if r['z']<3 else 4
            vi = 0 if r['adv']<20e6 else 1 if r['adv']<50e6 else 2 if r['adv']<100e6 else 3
            cell = cells[zi*4+vi]; cell[0] += 1
            if net is not None:
                cell[1] += 1; cell[2] += net; cell[3] = net if cell[3] is None else min(cell[3],net); cell[4] += net > 0
            if r['z'] >= z_min and r['adv'] >= adv_min:
                counts[0] += 1
                if net is not None:
                    counts[1] += 1; total += net; hits += net > 0
                    worst = net if worst is None else min(worst,net)
        def stats(n,valid,s,w,positive):
            return dict(signals=n,matured=valid,pendingOrUnavailable=n-valid,
                        meanExcess5Pct=s/valid if valid else None,worstExcess5Pct=w,
                        hitRatePct=100*positive/valid if valid else None)
        matrix = [dict(zBand=str(i//4),dollarBand=str(i%4),**stats(*cell)) for i,cell in enumerate(cells)]
        overall = stats(*counts,total,worst,hits)
        selected = next((r['ticker'] for r in rows if r['ticker']==ticker),rows[0]['ticker'] if rows else None)
        chart = []
        if selected:
            for b in db.execute("""SELECT * FROM (SELECT day,o,h,l,c,raw,v,rawv FROM bars WHERE ticker=?
                    AND day<=? ORDER BY day DESC LIMIT 60) ORDER BY day""",(selected,asof)):
                chart.append(dict(date=b['day'],open=b['o'],high=b['h'],low=b['l'],close=b['c'],
                                  rawClose=b['raw'],volume=b['v'],dollarVolume=b['raw']*b['rawv']))
        fetched = datetime.fromisoformat(meta['fetchedAt'])
        now = now or datetime.now(timezone.utc)
        expected_latest = sessions_at(now, lookback_days=14)[-1]
        if fetched.tzinfo is None:
            raise ValueError('Invalid snapshot timestamp')
        freshness_reason = ('future_snapshot' if fetched > now else
                            'missing_latest_session' if days[-1] != expected_latest or actual_latest != expected_latest else
                            'snapshot_age' if now-fetched > timedelta(hours=96) else None)
        stale = freshness_reason is not None
        return dict(disclaimer=DISCLAIMER,universe='S&P 500',universeMode='current_constituents_not_PIT',
            source=meta['source'],rosterSource=meta['roster']['source'],rosterObservedAt=meta['roster']['observedAt'],
            asof=asof,latestSession=actual_latest,expectedLatestSession=expected_latest,
            freshnessReason=freshness_reason,fetchedAt=meta['fetchedAt'],
            dataStatus='stale' if stale else 'partial' if meta['errors'] or evaluated<expected else 'available',
            expectedCount=expected,collectedCount=expected-len(meta['errors']),evaluatedCount=evaluated,
            errors=meta['errors'],dates=list(reversed(days)),rows=rows,stats=overall,matrix=matrix,
            selected=selected,chart=chart,historyStart=history_start,evaluationAsOf=days[-1],
            costBpsOneWay=cost_bps,
            benchmark='현재 구성종목 동일가중 5일 수익, 95% 이상 가격 확보 시에만 계산',
            warnings=['현재 구성종목 기준으로 생존편향이 통제되지 않았습니다.',
                      '거래대금은 원종가×원거래량의 근사치입니다.',
                      '성과는 다음 거래일 시가부터 5번째 거래일 종가까지의 사후 통계입니다.'])
