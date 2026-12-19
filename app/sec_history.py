"""Current SEC US-GAAP history supplement. Not a PIT reconstruction."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import hashlib
import gzip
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


def canonical(facts, concept, today, unit='USD'):
    rows=facts.get('facts',{}).get('us-gaap',{}).get(concept,{}).get('units',{}).get(unit,[])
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


def quarter_rows(facts,concept,today,unit='USD'):
    operating=canonical(facts,concept,today,unit)
    quarter=[r for r in operating if 65<=r['duration']<=115]
    # Q4 may be disclosed only as FY minus nine-month YTD. Use the same
    # taxonomy, currency, fiscal start, and a nearby published 9m observation.
    for full in (operating if unit=='USD' else []):
        if not 330<=full['duration']<=400:
            continue
        published_then=canonical(facts,concept,full['filed'],unit)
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
    return quarter,operating


def quarterly_financials(facts,today):
    definitions={'revenue':(['RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','SalesRevenueNet','RevenueFromContractWithCustomerIncludingAssessedTax'],'USD'),
        'operatingIncome':(['OperatingIncomeLoss'],'USD'),'netIncome':(['NetIncomeLoss'],'USD'),
        'eps':(['EarningsPerShareDiluted'],'USD/shares')}
    result={}
    for name,(concepts,unit) in definitions.items():
        result[name]=[]
        for concept in concepts:
            rows,_=quarter_rows(facts,concept,today,unit)
            selected={}
            for row in rows:
                if row['end'] not in selected or row['filed']>selected[row['end']]['filed']:
                    selected[row['end']]=row
            rows=[selected[end] for end in sorted(selected)][-5:]
            if rows and (today-rows[-1]['end']).days<=210:
                result[name]=[{'period':r['end'].isoformat(),'value':r['value'],'source':'SEC '+concept,
                    'filed':r['filed'].isoformat(),'derived':r['derived']} for r in rows]
                break
    return result


def growth_metrics(facts,today):
    income=canonical(facts,'NetIncomeLoss',today)
    annual=tail([r for r in income if 330<=r['duration']<=400],6,330,400,550,today)
    quarter,operating=quarter_rows(facts,'OperatingIncomeLoss',today)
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
                     'financials':quarterly_financials(facts,today),
                     'note':'latest filed observations; Q4 derived as FY minus 9m where stated; not PIT'}


def supplement(ticker,symbol,now):
    ciks=set()
    for filing in ticker.get_sec_filings():
        if filing.get('type') not in ('10-K','10-Q'):
            continue
        url=urlparse(filing.get('edgarUrl',''))
        # Share classes can use the sibling ticker in Yahoo's filing URL;
        # official submissions below still must list the requested ticker.
        match=re.fullmatch(r'/sec-filing/[A-Z0-9.-]+/[^/]+_(\d+)',url.path)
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


def snapshot_supplement(path,symbol,now):
    """Use a reviewed public SEC extract when runtime SEC requests are denied.

    The extract is source-controlled public financial data, not a secret or a
    flag override. Recompute all growth metrics from its dated XBRL facts.
    """
    if Path(path).stat().st_size>10_000_000:
        raise ValueError('SEC snapshot too large')
    opener=gzip.open if str(path).endswith('.gz') else open
    with opener(path,'rb') as stream:
        raw=stream.read(10_000_001)
    if len(raw)>10_000_000:
        raise ValueError('SEC snapshot decompressed size exceeds bound')
    snapshot=json.loads(raw)
    fetched=datetime.fromisoformat(snapshot['fetchedAt'])
    if fetched.tzinfo is None or not timedelta(0)<=now-fetched<=timedelta(hours=72):
        raise ValueError('SEC snapshot expired or from future')
    entry=snapshot['companies'][symbol]
    facts=entry['facts']
    cik=int(entry['cik'])
    if int(facts.get('cik',-1))!=cik or symbol not in entry['officialTickers']:
        raise ValueError('SEC snapshot issuer mismatch')
    if entry['companyfactsSource']['url']!=f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010}.json':
        raise ValueError('Invalid SEC snapshot source')
    digest=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest()
    if digest!=entry['extractSha256']:
        raise ValueError('SEC snapshot extract hash mismatch')
    metrics,evidence=growth_metrics(facts,now.date())
    return metrics,{'companyfacts':entry['companyfactsSource'],'submissions':entry['submissionsSource'],
        'cik':cik,'snapshotFetchedAt':snapshot['fetchedAt'],'extractSha256':digest,**evidence}
