import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend' if (ROOT/'backend').is_dir() else ROOT))
import unittest
from datetime import date
from app.sec_history import growth_metrics, canonical, snapshot_supplement, quarterly_financials
import json, gzip, hashlib, tempfile
from datetime import datetime,timedelta,timezone


def fact(start,end,value,filed,form='10-Q'):
    return dict(start=start,end=end,val=value,filed=filed,form=form,accn='synthetic-boundary-test')


def document(income=None,operating=None):
    return {'facts':{'us-gaap':{'NetIncomeLoss':{'units':{'USD':income or []}},
        'OperatingIncomeLoss':{'units':{'USD':operating or []}}}}}


class SecHistoryTests(unittest.TestCase):
    def test_eps_uses_per_share_units_and_is_not_derived_by_subtraction(self):
        facts=document()
        facts['facts']['us-gaap']['EarningsPerShareDiluted']={'units':{'USD/shares':[
            fact('2025-07-01','2025-09-30',2.,'2025-11-01'),
            fact('2025-01-01','2025-09-30',5.,'2025-11-01'),
            fact('2025-01-01','2025-12-31',9.,'2026-02-01','10-K')]}}
        rows=quarterly_financials(facts,date(2026,3,1))['eps']
        self.assertEqual([r['value'] for r in rows],[2.])
        self.assertFalse(any(r['derived'] for r in rows))
    def test_compressed_snapshot_mapping_hash_and_freshness(self):
        now=datetime.now(timezone.utc)
        facts={'cik':123,**document()}
        entry={'cik':123,'facts':facts,'officialTickers':['TEST'],
            'companyfactsSource':{'url':'https://data.sec.gov/api/xbrl/companyfacts/CIK0000000123.json'},
            'submissionsSource':{},'extractSha256':hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest()}
        obj={'fetchedAt':now.isoformat(),'companies':{'TEST':entry}}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'snapshot.json.gz'
            def write():path.write_bytes(gzip.compress(json.dumps(obj).encode()))
            write();self.assertEqual(snapshot_supplement(path,'TEST',now)[0],{})
            with self.assertRaises(ValueError):snapshot_supplement(path,'TEST',now+timedelta(hours=73))
            entry['extractSha256']='invalid';write()
            with self.assertRaises(ValueError):snapshot_supplement(path,'TEST',now)
    def test_six_annual_values_required_and_future_filings_ignored(self):
        rows=[fact(f'{y}-01-01',f'{y}-12-31',y-2000,f'{y+1}-02-01','10-K') for y in range(2020,2026)]
        metrics,evidence=growth_metrics(document(rows),date(2026,3,1))
        self.assertEqual(metrics['fiveYearProfitGrowth'],1)
        self.assertEqual(len(evidence['annualNetIncome']),6)
        metrics,_=growth_metrics(document(rows),date(2026,1,1))
        self.assertNotIn('fiveYearProfitGrowth',metrics)

    def test_gapped_years_not_consecutive_growth(self):
        rows=[fact(f'{y}-01-01',f'{y}-12-31',y,f'{y+1}-02-01','10-K') for y in (2019,2020,2021,2023,2024,2025)]
        metrics,_=growth_metrics(document(rows),date(2026,3,1))
        self.assertNotIn('fiveYearProfitGrowth',metrics)

    def test_quarter_four_derived_from_matching_fiscal_ytd(self):
        rows=[]
        for y,values in [(2024,[100,100,100,100]),(2025,[110,120,130,140])]:
            starts=['01-01','04-01','07-01']
            ends=['03-31','06-30','09-30']
            filed=['05-01','08-01','11-01']
            for i in range(3):rows.append(fact(f'{y}-{starts[i]}',f'{y}-{ends[i]}',values[i],f'{y}-{filed[i]}'))
            rows.append(fact(f'{y}-01-01',f'{y}-09-30',sum(values[:3]),f'{y}-11-01'))
            rows.append(fact(f'{y}-01-01',f'{y}-12-31',sum(values),f'{y+1}-02-01','10-K'))
        metrics,evidence=growth_metrics(document(operating=rows),date(2026,3,1))
        self.assertEqual(metrics['profitGrowthAccelerating'],1)
        self.assertEqual(len(evidence['quarterlyOperatingIncome']),7)
        self.assertEqual(evidence['quarterlyOperatingIncome'][-1]['value'],140)
        self.assertTrue(evidence['quarterlyOperatingIncome'][-1]['derived'])
        # A later unchanged comparison must not hide the earlier 9m filing.
        rows.append(fact('2025-01-01','2025-09-30',360,'2026-02-20'))
        metrics,_=growth_metrics(document(operating=rows),date(2026,3,1))
        self.assertEqual(metrics['profitGrowthAccelerating'],1)
        # A changed comparison cannot be mixed with an unrevised FY figure.
        rows.append(fact('2025-01-01','2025-09-30',390,'2026-02-25'))
        metrics,_=growth_metrics(document(operating=rows),date(2026,3,1))
        self.assertNotIn('profitGrowthAccelerating',metrics)

    def test_conflicting_same_day_restated_values_are_unknown(self):
        rows=[fact('2025-01-01','2025-03-31',100,'2025-05-01'),
              fact('2025-01-01','2025-03-31',200,'2025-05-01')]
        self.assertEqual(canonical(document(operating=rows),'OperatingIncomeLoss',date(2026,3,1)),[])

    def test_currency_is_not_silently_mixed(self):
        doc=document();doc['facts']['us-gaap']['NetIncomeLoss']['units']={'EUR':[
            fact('2025-01-01','2025-12-31',100,'2026-02-01','10-K')]}
        metrics,_=growth_metrics(doc,date(2026,3,1));self.assertEqual(metrics,{})


if __name__=='__main__':unittest.main()
