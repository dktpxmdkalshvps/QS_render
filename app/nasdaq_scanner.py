"""Read-only, current-roster descriptive volume scanner; no PIT/alpha claims."""
from datetime import date,datetime,timezone,timedelta
from functools import lru_cache
import gzip,json,math,hashlib
from statistics import fmean,pstdev
from app.research_screen import DISCLAIMER
from app.ohlcv import validate_bar
from app.nasdaq_calendar import completed_sessions



def prepare(snapshot):
    sessions=snapshot['sessions'];positions={d:i for i,d in enumerate(sessions)}
    values={};outcomes={};expected=len(snapshot['roster']['members'])
    for ticker,security in snapshot['securities'].items():
        bars=security['bars'];by_date={b['date']:b for b in bars}
        if len(by_date)!=len(bars):raise ValueError('Duplicate price date')
        previous=None
        for b in bars:
            if b['date'] not in positions or (previous is not None and b['date']<=previous):raise ValueError('Invalid session order')
            validate_bar(b)
            previous=b['date']
        for b in bars:
            d=b['date'];i=positions[d]
            outcome=None
            if i+5<len(sessions):
                future=[by_date.get(x) for x in sessions[i+1:i+6]]
                if all(x is not None for x in future):
                    outcome=future[-1]['close']/future[0]['open']-1
                    outcomes.setdefault(d,[]).append(outcome)
            if i<20:continue
            window=[by_date.get(x) for x in sessions[i-20:i+1]]
            if any(x is None for x in window):continue
            volumes=[x['volume'] for x in window[:-1]];scale=pstdev(volumes)
            if scale==0:continue
            trend=[by_date.get(x) for x in sessions[max(0,i-199):i+1]]
            ma=fmean(x['close'] for x in trend) if len(trend)==200 and all(x is not None for x in trend) else None
            row={'ticker':ticker,'name':security['name'],'sector':security.get('sector'),
                 'price':b['rawClose'],'z20':(b['volume']-fmean(volumes))/scale,
                 'volumeRatio':b['volume']/fmean(volumes),'adv20':fmean(x['rawClose']*x['volume'] for x in window[-20:]),
                 'changePct':100*(b['close']/window[-2]['close']-1),'aboveMa200':b['close']>ma if ma is not None else None,
                 'return5':outcome,'excess5':None,'benchmarkCount':0}
            values.setdefault(d,[]).append(row)
    benchmarks={d:fmean(r) for d,r in outcomes.items() if len(r)>=math.ceil(expected*.95)}
    for d,rows in values.items():
        for row in rows:
            row['benchmarkCount']=len(outcomes.get(d,[]))
            if row['return5'] is not None and d in benchmarks:row['excess5']=row['return5']-benchmarks[d]
    return values


@lru_cache(maxsize=2)
def read_snapshot_payload(payload,checksum):
    if hashlib.sha256(payload).hexdigest()!=checksum: raise ValueError('Snapshot checksum mismatch')
    snapshot=json.loads(gzip.decompress(payload))
    if snapshot.get('version')!=1 or snapshot.get('source')!='alpaca_sip_adjusted_current_ndx_v1':raise ValueError('Unsupported snapshot')
    if len(snapshot['sessions']) < 21: raise ValueError('Insufficient 21-session calendar')
    latest_window=snapshot['sessions'][-21:]
    roster_symbols={r['ticker'] for r in snapshot['roster']['members']}
    if set(snapshot['securities']) & set(snapshot.get('errors',{})): raise ValueError('Conflicting roster coverage')
    if set(snapshot['securities']) | set(snapshot.get('errors',{})) != roster_symbols: raise ValueError('Incomplete roster coverage map')
    for security in snapshot['securities'].values():
        if [b['date'] for b in security['bars'][-21:]] != latest_window:
            raise ValueError('NASDAQ-100 security lacks 21 consecutive latest sessions')
    if not snapshot['sessions'] or snapshot['sessions']!=sorted(set(snapshot['sessions'])):raise ValueError('Invalid calendar')
    roster=snapshot['roster']['members'];symbols=[r['ticker'] for r in roster]
    if len(symbols)!=len(set(symbols)) or not set(snapshot['securities'])<=set(symbols):raise ValueError('Invalid roster')
    return snapshot,prepare(snapshot)


def summary(rows,cost_bps):
    matured=[r for r in rows if r['excess5'] is not None]
    excess=[r['excess5']-2*cost_bps/10000 for r in matured]
    return {'signals':len(rows),'matured':len(excess),'pendingOrUnavailable':len(rows)-len(excess),
            'meanExcess5Pct':fmean(excess)*100 if excess else None,
            'worstExcess5Pct':min(excess)*100 if excess else None,
            'hitRatePct':100*sum(x>0 for x in excess)/len(excess) if excess else None}


def scan(snapshot,prepared,asof=None,z_min=.6,adv_min=20_000_000,cost_bps=10,above_ma=False,ticker=None,now=None):
    latest=snapshot['sessions'][-1];asof=asof or latest
    if asof not in snapshot['sessions']:raise ValueError('기준일은 제공된 거래일 중 선택하세요.')
    def eligible(r):return r['price']>=5 and (not above_ma or r['aboveMa200'] is True)
    rows=[r for r in prepared.get(asof,[]) if eligible(r) and r['z20']>=z_min and r['adv20']>=adv_min]
    rows=sorted(rows,key=lambda r:(-r['z20'],r['ticker']))
    # Historical condition trial counts are descriptive and correlated, not independent bets.
    days=[d for d in snapshot['sessions'] if d<=asof][-252:]
    history=[r for d in days for r in prepared.get(d,[]) if eligible(r)]
    chosen=[r for r in history if r['z20']>=z_min and r['adv20']>=adv_min]
    cells=[]
    for zlo,zhi in [(-math.inf,0),(0,1),(1,2),(2,3),(3,math.inf)]:
        for dlo,dhi in [(0,20e6),(20e6,50e6),(50e6,100e6),(100e6,math.inf)]:
            cell=[r for r in history if zlo<=r['z20']<zhi and dlo<=r['adv20']<dhi]
            cells.append({'zBand':f'{zlo:g}~{zhi:g}','dollarBand':f'{dlo:g}~{dhi:g}',**summary(cell,cost_bps)})
    selected=next((r['ticker'] for r in rows if r['ticker']==ticker),rows[0]['ticker'] if rows else None)
    chart=[]
    if selected:
        chart=[{**b,'dollarVolume':b['rawClose']*b['volume']} for b in snapshot['securities'][selected]['bars'] if b['date']<=asof][-60:]
    fetched=datetime.fromisoformat(snapshot['fetchedAt']);now=now or datetime.now(timezone.utc)
    if fetched.tzinfo is None or fetched>now:raise ValueError('Invalid fetch timestamp')
    expected_sessions=completed_sessions(now)
    if not expected_sessions:raise ValueError('No completed NASDAQ sessions')
    expected_latest=expected_sessions[-1]
    reason=('missing_latest_session' if latest<expected_latest else
            'future_session' if latest>expected_latest else
            'expired_fetch' if now-fetched>timedelta(hours=96) else None)
    stale=reason is not None
    evaluated=len(prepared.get(asof,[]))
    return {'disclaimer':DISCLAIMER,'universe':'NASDAQ-100','universeMode':'current_constituents_not_PIT',
            'source':snapshot['source'],'rosterSource':snapshot['roster']['source'],
            'rosterObservedAt':snapshot['roster']['observedAt'],'asof':asof,'latestSession':latest,'expectedLatestSession':expected_latest,'freshnessReason':reason,'fetchedAt':snapshot['fetchedAt'],
            'dataStatus':'stale' if stale else 'partial' if snapshot['errors'] or len(snapshot['securities'])<len(snapshot['roster']['members']) or evaluated<len(snapshot['securities']) else 'available',
            'expectedCount':len(snapshot['roster']['members']),'collectedCount':len(snapshot['securities']),
            'evaluatedCount':evaluated,'errors':snapshot['errors'],
            'dates':list(reversed([d for d in snapshot['sessions'] if d<=latest and d in prepared][-252:])),
            'rows':[{**r,'excess5NetPct':100*(r['excess5']-2*cost_bps/10000) if r['excess5'] is not None else None} for r in rows],
            'stats':summary(chosen,cost_bps),'matrix':cells,'selected':selected,'chart':chart,
            'historyStart':days[0] if days else None,'evaluationAsOf':latest,'costBpsOneWay':cost_bps,
            'benchmark':'현재 구성원 중 동일 진입·청산 가격이 있는 종목의 동일가중 보유 수익(95% 이상 필요)',
            'warnings':['현재 구성종목을 과거에도 적용한 탐색 결과입니다. 생존편향이 통제되지 않았습니다.',
                        '한국 기관·외국인 수급은 제공하지 않습니다. 거래대금은 종가×거래량 근사치입니다.',
                        '후보 건수는 중첩·상관된 종목-일 관측치이며 독립 거래 수가 아닙니다.',
                        '5일 성과는 다음 거래일 시가~5번째 거래일 종가, 전략 왕복비용 차감 후 기준선 대비 수익입니다.',
                        '구성종목은 보조 출처의 현재 목록이며 공식 PIT 검증은 미완료입니다.']}
