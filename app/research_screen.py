"""v0.4 deterministic screens; no network, LLM or order side effects."""
import math
from statistics import fmean,pstdev,median

DISCLAIMER='실험용 연구 출력입니다. 검증되지 않은 가설에 기반하며 투자 권유나 매매 조언이 아닙니다. 데이터 출처와 기준 시각을 확인하세요.'


def quantile(values,q):
    values=sorted(values)
    if not values:raise ValueError('Empty reference population')
    position=(len(values)-1)*q
    low=math.floor(position);high=math.ceil(position)
    return values[low]+(values[high]-values[low])*(position-low)


def zscores(values,winsor=True,percentiles=(1,99)):
    if not values or not all(math.isfinite(v) for v in values):raise ValueError('Finite full cohort required')
    low,high=(quantile(values,p/100) for p in percentiles)
    trimmed=[min(high,max(low,v)) for v in values] if winsor else list(values)
    mean,scale=fmean(trimmed),pstdev(trimmed)
    if scale==0:raise ValueError('Degenerate cross-section; no fabricated ranks')
    return [(v-mean)/scale for v in trimmed]


def features(bars):
    """Input is exactly the last 61 exchange sessions, without forward fills.

    adjustedClose is for returns; rawClose is for actual traded-dollar eligibility.
    A caller must supply these separately from a consistent verified feed.
    """
    if len(bars)!=61:raise ValueError('61 aligned sessions required')
    if any(b is None for b in (bars[0],bars[-21],bars[-1])):raise ValueError('Return endpoints missing')
    def price(row,key):
        value=row.get(key)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0:
            raise ValueError('Invalid '+key)
        return float(value)
    last=price(bars[-1],'adjustedClose')
    r20=math.log(last/price(bars[-21],'adjustedClose'));r60=math.log(last/price(bars[0],'adjustedClose'))
    tail=bars[-21:]
    if any(b is None for b in tail):raise ValueError('Volatility/ADV window incomplete')
    daily=[math.log(price(b,'adjustedClose')/price(a,'adjustedClose')) for a,b in zip(tail,tail[1:])]
    volumes=[]
    for row in bars[:-1]:
        if row is None:continue
        v=row.get('volume')
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:
            raise ValueError('Invalid historical volume')
        volumes.append(v)
    if len(volumes)!=60:raise ValueError('Volume baseline must contain 60 prior sessions')
    volume=bars[-1].get('volume')
    if isinstance(volume,bool) or not isinstance(volume,(int,float)) or not math.isfinite(volume) or volume<=0:
        raise ValueError('Invalid current volume')
    adv=fmean(price(b,'rawClose')*b['volume'] for b in bars[-20:])
    high=max(price(b,'adjustedClose') for b in bars[-60:] if b is not None)
    return dict(r20=r20,r60=r60,v=math.log(volume/median(volumes)),
        rv20=pstdev(daily)*math.sqrt(252),dd60=1-last/high,adv20=adv,close=price(bars[-1],'rawClose'))


def trace(value,threshold,passed,code):
    return {'pass':passed,'value':value,'threshold':threshold,'code':code}


def screen(records,config):
    """records contain ticker, 61-session bars, membership/halt evidence at asof.

    Returns all observed securities, including rejects/abstentions. This pure
    function does not register, promote or publish an experiment.
    """
    if config['signal']['windows'] != [20,60]:
        raise ValueError('Only registered 20/60-session windows are implemented')
    weights=config['signal']['weights']
    if len(weights)!=2 or any(not math.isfinite(w) or w<0 for w in weights) or not math.isclose(sum(weights),1):
        raise ValueError('Two nonnegative weights summing to one required')
    fraction=config['signal']['top_fraction']
    if not 0<fraction<=1:raise ValueError('Invalid candidate fraction')
    pct=config['signal']['winsor_percentiles']
    if len(pct)!=2 or not 0<=pct[0]<pct[1]<=100:raise ValueError('Invalid winsor limits')
    if len({r['ticker'] for r in records})!=len(records):raise ValueError('Duplicate security')
    rows=[];eligible=[]
    for record in sorted(records,key=lambda r:r['ticker']):
        filters={};row={'ticker':record['ticker'],'features':{},'scores':{},'rank_pct':None,
            'decision':'ABSTAIN','reason_codes':[],'filter_trace':filters,'candidate':False}
        rows.append(row)
        member=record.get('member_at_asof')
        halted=record.get('halted')
        filters['membership']=trace(member,True,member if isinstance(member,bool) else None,'R0_MEMBERSHIP')
        filters['not_halted']=trace(halted,False,not halted if isinstance(halted,bool) else None,'R0_HALT_STATUS')
        try:
            f=features(record['bars']);row['features']=f
            risk=config['risk']
            filters['price']=trace(f['close'],risk['price_min'],f['close']>=risk['price_min'],'R0_PRICE')
            filters['liquidity']=trace(f['adv20'],risk['adv20_min'],f['adv20']>=risk['adv20_min'],'R0_ADV20')
            missing=sum(b is None for b in record['bars'][-60:])
            filters['missing']=trace(missing,risk['max_missing_60'],missing<=risk['max_missing_60'],'R0_MISSING')
        except (KeyError,ValueError,TypeError) as exc:
            row['reason_codes'].append('FEATURE_DATA_UNAVAILABLE')
            row['data_issue']=str(exc)
            continue
        failed=[v['code'] for v in filters.values() if v['pass'] is False]
        unknown=[v['code'] for v in filters.values() if v['pass'] is None]
        if failed:row.update(decision='REJECT',reason_codes=failed)
        elif unknown:row['reason_codes']=unknown
        else:eligible.append(row)
    if len(eligible)<2:
        for row in eligible:row['reason_codes']=['INSUFFICIENT_CROSS_SECTION']
        return rows
    try:
        z20=zscores([r['features']['r20'] for r in eligible],percentiles=pct);z60=zscores([r['features']['r60'] for r in eligible],percentiles=pct)
        e2=[weights[0]*a+weights[1]*b for a,b in zip(z20,z60)]
        e2z=zscores(e2,percentiles=pct)
    except ValueError:
        for r in eligible:r['reason_codes']=['DEGENERATE_CROSS_SECTION']
        return rows
    # A degenerate volume hypothesis must not suppress the independent E2 arm.
    try:
        zv=zscores([r['features']['v'] for r in eligible],percentiles=pct)
        e3z=zscores(zv,percentiles=pct)
    except ValueError:
        zv=e3z=[None]*len(eligible)
    rv_cutoff=quantile([r['features']['rv20'] for r in eligible],config['risk']['rv_percentile_max']/100)
    for i,row in enumerate(eligible):
        row['features'].update(z20=z20[i],z60=z60[i],zv=zv[i])
        row['scores']={'E0':None,'E1':row['features']['r20'],'E2':e2[i],'E3':zv[i],
            'E4':.5*e2z[i]+.5*e3z[i] if e3z[i] is not None else None}
        if zv[i] is None:row['unavailable_signals']=['E3','E4']
        row['filter_trace']['rv20']=trace(row['features']['rv20'],rv_cutoff,row['features']['rv20']<=rv_cutoff,'R1_VOLATILITY')
        row['filter_trace']['dd60']=trace(row['features']['dd60'],config['risk']['drawdown60_max'],row['features']['dd60']<=config['risk']['drawdown60_max'],'R1_DRAWDOWN')
        failed=[v['code'] for v in row['filter_trace'].values() if v['pass'] is False]
        row.update(decision='REJECT' if failed else 'PASS',reason_codes=failed)
    # E2 is ranked on R0 before applying R1. No ex-post replacement of rejected picks.
    ordered=sorted(eligible,key=lambda r:(-r['scores']['E2'],r['ticker']))
    count=max(1,math.ceil(len(ordered)*config['signal']['top_fraction']))
    for index,row in enumerate(ordered):
        row['rank_pct']=(index+1)/len(ordered)
        row['candidate']=index<count
    return rows
