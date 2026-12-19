"""Current SEC US-GAAP history supplement. Not a PIT reconstruction."""
from datetime import date, timedelta
import hashlib
import json
import os
import re
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from app.theme_screen import number


def sec_json(path):
    url='https://data.sec.gov/'+path
    agent=os.environ.get('QS_SEC_USER_AGENT','QuantScreen github.com/dktpxmdkalshvps/QuantScreen')
    time.sleep(.25)  # sequential, below SEC fair-access request ceiling
    with urlopen(Request(url,headers={'User-Agent':agent,'Accept':'application/json'}),timeout=20) as response:
        raw=response.read(20_000_001)
    if len(raw)>20_000_000:
        raise ValueError('SEC response exceeds collection bound')
    return json.loads(raw), {'url':url,'sha256':hashlib.sha256(raw).hexdigest()}


def canonical(facts, concept, today):
    rows=facts.get('facts',{}).get('us-gaap',{}).get(concept,{}).get('units',{}).get('USD',[])
    grouped={}
    for row in rows:
        if row.get('form') not in ('10-K','10-K/A','10-Q','10-Q/A') or number(row.get('val')) is None:
            continue
        try:
            start,end,filed=(date.fromisoformat(row[k]) for k in ('start','end','filed'))
        except (KeyError,TypeError,ValueError):
            continue
        if not start<=end<=filed<=today:
            continue
        key=(start,end)
        if key not in grouped or filed>grouped[key][0]:
            grouped[key]=(filed,[row])
        elif filed==grouped[key][0]:
            grouped[key][1].append(row)
    result=[]
    for (start,end),(filed,items) in grouped.items():
        # Reject ambiguity instead of picking a convenient accession.
        if len({item['val'] for item in items})!=1:
            continue
        result.append({'start':start,'end':end,'filed':filed,'value':float(items[0]['val']),
                       'duration':(end-start).days,'derived':False})
    return result


def tail(rows, count, minimum, maximum, stale_days, today):
    grouped={}
    for row in rows:
        end=row['end']
        if end not in grouped or row['filed']>grouped[end]['filed']:
            grouped[end]=row
    result=[grouped[end] for end in sorted(grouped)][-count:]
    if len(result)!=count or (today-result[-1]['end']).days>stale_days:
        return None
    if any(not minimum<=(b['end']-a['end']).days<=maximum for a,b in zip(result,result[1:])):
        return None
    return result


def growth_metrics(facts,today):
    income=canonical(facts,'NetIncomeLoss',today)
    annual=tail([r for r in income if 330<=r['duration']<=400],6,330,400,550,today)
    operating=canonical(facts,'OperatingIncomeLoss',today)
    quarter=[r for r in operating if 65<=r['duration']<=115]
    # Q4 may be disclosed only as FY minus nine-month YTD. Use the same
    # taxonomy, currency, fiscal start, and a nearby published 9m observation.
    for full in operating:
        if not 330<=full['duration']<=400:
            continue
        published_then=canonical(facts,'OperatingIncomeLoss',full['filed'])
        current={(r['start'],r['end']):r for r in operating}
        candidates=[r for r in published_then if r['start']==full['start'] and 240<=r['duration']<=300
                    and 65<=(full['end']-r['end']).days<=115
                    and timedelta(0)<=full['filed']-r['filed']<=timedelta(days=180)
                    and current.get((r['start'],r['end']),{}).get('value')==r['value']]
        if candidates and not any(r['end']==full['end'] for r in quarter):
            nine=max(candidates,key=lambda r:r['filed'])
            quarter.append({'start':nine['end']+timedelta(days=1),'end':full['end'],
                'filed':full['filed'],'value':full['value']-nine['value'],
                'duration':(full['end']-nine['end']).days-1,'derived':True,
                'annualValue':full['value'],'nineMonthValue':nine['value'],
                'nineMonthFiled':nine['filed']})
    quarters=tail(quarter,7,65,115,210,today)
    if quarters and quarters[-1]['end'] != max(r['end'] for r in operating):
        quarters=None  # Do not fall back to old quarters when latest FY/Q is unresolvable.
    metrics={}
    if annual:
        values=[r['value'] for r in annual]
        metrics['fiveYearProfitGrowth']=int(all(b>a>0 for a,b in zip(values,values[1:])))
    if quarters and all(r['value']>0 for r in quarters):
        values=[r['value'] for r in quarters]
        growth=[values[i+4]/values[i]-1 for i in range(3)]
        metrics['profitGrowthAccelerating']=int(0<growth[0]<growth[1]<growth[2])
    elif quarters:
        metrics['profitGrowthAccelerating']=0
    def evidence(rows):
        return [{k:v.isoformat() if isinstance(v,date) else v for k,v in r.items()} for r in rows or []]
    return metrics, {'annualNetIncome':evidence(annual),'quarterlyOperatingIncome':evidence(quarters),
                     'note':'latest filed observations; Q4 derived as FY minus 9m where stated; not PIT'}


def supplement(ticker,symbol,now):
    ciks=set()
    for filing in ticker.get_sec_filings():
        if filing.get('type') not in ('10-K','10-Q'):
            continue
        url=urlparse(filing.get('edgarUrl',''))
        match=re.fullmatch(r'/sec-filing/'+re.escape(symbol)+r'/[^/]+_(\d+)',url.path)
        if url.hostname=='finance.yahoo.com' and match:
            ciks.add(int(match.group(1)))
    if len(ciks)!=1:
        raise ValueError('No unambiguous issuer CIK')
    cik=ciks.pop()
    submissions,sub_source=sec_json(f'submissions/CIK{cik:010}.json')
    normalize=lambda s:s.replace('-','.').upper()
    if normalize(symbol) not in {normalize(s) for s in submissions.get('tickers',[])}:
        raise ValueError('SEC ticker/issuer mapping mismatch')
    facts,source=sec_json(f'api/xbrl/companyfacts/CIK{cik:010}.json')
    if int(facts.get('cik',-1))!=cik:
        raise ValueError('SEC facts issuer mismatch')
    metrics,evidence=growth_metrics(facts,now.date())
    return metrics,{'companyfacts':source,'submissions':sub_source,'cik':cik,**evidence}
