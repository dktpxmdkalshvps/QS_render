"""Collect a fresh public SEC growth extract outside an SEC-blocked runtime."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.sec_history import sec_json


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--symbols',required=True)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args();symbols=args.symbols.split(',')
    if args.output.exists() or not 1<=len(symbols)<=110 or len(set(symbols))!=len(symbols) or not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,15}',s) for s in symbols):
        p.error('Fresh output path and 1–110 unique ticker symbols required')
    url='https://www.sec.gov/files/company_tickers.json'
    agent=os.environ.get('QS_SEC_USER_AGENT','QuantScreen github.com/dktpxmdkalshvps/QuantScreen')
    with urlopen(Request(url,headers={'User-Agent':agent}),timeout=20) as response:raw=response.read(10_000_000)
    mapping={r['ticker']:r['cik_str'] for r in json.loads(raw).values()}
    def fetch(symbol):
        cik=mapping[symbol]
        sub,subs=sec_json(f'submissions/CIK{cik:010}.json')
        facts,source=sec_json(f'api/xbrl/companyfacts/CIK{cik:010}.json')
        if symbol not in sub.get('tickers',[]) or int(facts.get('cik',-1))!=cik:
            raise ValueError('Official issuer mapping mismatch')
        gaap=facts.get('facts',{}).get('us-gaap',{})
        cutoff=f'{datetime.now(timezone.utc).year-9}-01-01'
        tags=('NetIncomeLoss','OperatingIncomeLoss','RevenueFromContractWithCustomerExcludingAssessedTax',
              'Revenues','SalesRevenueNet','RevenueFromContractWithCustomerIncludingAssessedTax','EarningsPerShareDiluted')
        thin={'cik':cik,'entityName':facts.get('entityName'),'facts':{'us-gaap':{
            tag:{'units':{unit:[r for r in gaap.get(tag,{}).get('units',{}).get(unit,[]) if r.get('start','')>=cutoff]
                         for unit in ('USD','USD/shares')}} for tag in tags}}}
        return symbol,{'cik':cik,'officialTickers':sub['tickers'],'companyfactsSource':source,
            'submissionsSource':subs,'facts':thin,
            'extractSha256':hashlib.sha256(json.dumps(thin,sort_keys=True).encode()).hexdigest()}
    companies=dict(ThreadPoolExecutor(2).map(fetch,symbols))
    obj={'fetchedAt':datetime.now(timezone.utc).isoformat(),'source':'SEC EDGAR public US-GAAP facts',
        'tickerMappingSource':{'url':url,'sha256':hashlib.sha256(raw).hexdigest()},'companies':companies}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    content=json.dumps(obj,indent=2).encode()
    args.output.write_bytes(gzip.compress(content,mtime=0) if str(args.output).endswith('.gz') else content)
    print(json.dumps({'file':str(args.output),'companies':len(companies),'bytes':args.output.stat().st_size}))


if __name__=='__main__':main()
