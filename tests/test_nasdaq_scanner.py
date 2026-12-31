import copy,math,os,unittest
from datetime import date,datetime,timedelta,timezone
from unittest.mock import patch
from app.nasdaq_scanner import prepare,scan,summary

def fixture():
    sessions=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(280)]
    members=[{'ticker':f'T{i}','name':f'Test {i}'} for i in range(4)]
    securities={m['ticker']:{**m,'bars':[{'date':d,'open':100+j,'high':102+j,'low':99+j,'close':101+j,'rawClose':101+j,'volume':1000000+j*1000+i*100} for j,d in enumerate(sessions)]} for i,m in enumerate(members)}
    return {'version':1,'source':'alpaca_sip_adjusted_current_ndx_v1','fetchedAt':datetime.now(timezone.utc).isoformat(),
            'sessions':sessions,'roster':{'members':members,'source':'test-only','observedAt':'test-only'},'securities':securities,'errors':{}}

class NasdaqScannerTests(unittest.TestCase):
    def test_shared_ohlcv_validation_rejects_invalid_values_and_order(self):
        from app.ohlcv import validate_bar
        good=dict(open=100,high=103,low=99,close=101,rawClose=101,volume=1000)
        validate_bar(good)
        for change in ({'volume':0},{'volume':float('nan')},{'high':100},
                       {'low':102},{'rawClose':float('inf')},{'volume':True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_bar({**good,**change})
        with self.assertRaises(ValueError): validate_bar({})

    def test_alpaca_collector_batches_and_validates_adjusted_bars(self):
        from scripts.collect_nasdaq_scanner import collect_snapshot, DataError
        class FakeAlpaca:
            def __init__(self): self.calls=[]
            def bars(self, symbols, start, end, adjustment):
                self.calls.append((tuple(symbols), adjustment))
                # Test fixture uses 21 calendar dates. Simulate provider bars for ticker A.
                pages={symbol:[] for symbol in symbols}
                if "A" in symbols:
                    for day in sessions:
                        pages["A"].append({"t":day+"T16:00:00Z","o":"100","h":"103","l":"99","c":"101","v":"1000"})
                yield pages
        sessions=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(21)]
        api=FakeAlpaca()
        roster={"members":[{"ticker":"A","name":"A"},{"ticker":"B","name":"B"}],"source":"test","observedAt":"test"}
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            snap=collect_snapshot(api,roster,sessions,Path(folder)/"snapshot.json.gz",datetime(2025,2,1,tzinfo=timezone.utc))
            self.assertEqual(len(snap["securities"]["A"]["bars"]),21)
            self.assertEqual(snap["errors"],{"B":"NO_BARS"})
            self.assertEqual(api.calls,[(( "A","B"),"raw"),(("A","B"),"all")])
        class InvalidAlpaca(FakeAlpaca):
            def bars(self,symbols,start,end,adjustment):
                yield {"A":[{"t":sessions[0]+"T16:00:00Z","o":"100","h":"99","l":"99","c":"101","v":"0"}]}
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                collect_snapshot(InvalidAlpaca(),{"members":[{"ticker":"A","name":"A"}]},sessions,
                                 Path(folder)/"snapshot.json.gz",datetime(2025,2,1,tzinfo=timezone.utc))

    def test_prior_volume_window_excludes_current(self):
        s=fixture();d=s['sessions'][50];row=prepare(s)[d][0]
        prior=[b['volume'] for b in s['securities']['T0']['bars'][30:50]]
        from statistics import fmean,pstdev
        self.assertAlmostEqual(row['z20'],(1050000-fmean(prior))/pstdev(prior))
    def test_future_mutation_cannot_change_signal(self):
        s=fixture();d=s['sessions'][100];a=prepare(s)[d][0]
        for sec in s['securities'].values():
            for b in sec['bars'][101:]:
                for k in ['open','high','low','close','rawClose']:b[k]*=3
                b['volume']*=7
        b=prepare(s)[d][0]
        for key in ['z20','adv20','aboveMa200','price','volumeRatio']:self.assertEqual(a[key],b[key])
    def test_next_open_fifth_close_and_pending_null(self):
        s=fixture();p=prepare(s);d=s['sessions'][50]
        self.assertAlmostEqual(p[d][0]['return5'],156/151-1)
        self.assertIsNone(p[s['sessions'][-1]][0]['return5'])
    def test_benchmark_not_filtered_by_flat_volume(self):
        s=fixture()
        for b in s['securities']['T0']['bars']:b['volume']=1000000
        row=prepare(s)[s['sessions'][50]][0]
        self.assertEqual(row['benchmarkCount'],4)
        self.assertAlmostEqual(row['excess5'],0)
    def test_missing_future_price_not_forward_filled(self):
        s=fixture();del s['securities']['T0']['bars'][52]
        self.assertIsNone(next(r for r in prepare(s)[s['sessions'][50]] if r['ticker']=='T0')['return5'])
    def test_cost_round_trip_and_null_summary(self):
        r=summary([{'excess5':.01}],20)
        self.assertAlmostEqual(r['meanExcess5Pct'],.6)
        self.assertIsNone(summary([{'excess5':None}],20)['meanExcess5Pct'])
    def test_coverage_gate_not_fabricated_excess(self):
        s=fixture();del s['securities']['T0'];s['errors']['T0']='missing'
        p=prepare(s);r=scan(s,p,z_min=-5,adv_min=0)
        self.assertEqual(r['dataStatus'],'partial');self.assertEqual(r['collectedCount'],3)
        self.assertEqual(r['stats']['matured'],0)
    def test_calendar_selection_and_order_independence(self):
        s=fixture();p=prepare(s)
        with self.assertRaises(ValueError):scan(s,p,asof='2030-01-01')
        a=scan(s,p,z_min=-5,adv_min=0)
        s['securities']=dict(reversed(list(s['securities'].items())))
        self.assertEqual(a['rows'],scan(s,prepare(s),z_min=-5,adv_min=0)['rows'])
    def test_zero_variance_volume_and_bad_ohlc(self):
        s=fixture()
        for b in s['securities']['T0']['bars']:b['volume']=1000000
        self.assertNotIn('T0',[r['ticker'] for r in prepare(s)[s['sessions'][50]]])
        s['securities']['T1']['bars'][20]['close']=999
        with self.assertRaises(ValueError):prepare(s)
    def test_http_source_opt_in_and_validation(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.routers.scanner import router
        from app.theme_screen import SOURCE
        app=FastAPI();app.include_router(router);client=TestClient(app)
        with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':''}):
            self.assertEqual(client.get('/scanner/nasdaq100').status_code,503)
        with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':SOURCE}):
            self.assertEqual(client.get('/scanner/nasdaq100?z_min=999').status_code,422)
            with patch('app.routers.scanner.SNAPSHOT') as snapshot_path:
                snapshot_path.stat.return_value.st_mtime_ns = 1
                with patch('app.routers.scanner.read_snapshot',return_value=(fixture(),prepare(fixture()))):
                    self.assertEqual(client.get('/scanner/nasdaq100').status_code,200)

if __name__=='__main__':unittest.main()
