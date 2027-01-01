import gzip, json, math, os, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app.nasdaq_scanner import prepare, scan, summary, read_snapshot_payload


def fixture(count=4):
    sessions=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(280)]
    members=[{'ticker':f'T{i}','name':f'Test {i}'} for i in range(count)]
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

    def test_alpaca_collector_batches_101_symbols_and_persists_snapshot(self):
        from scripts.collect_nasdaq_scanner import collect_snapshot, persist_snapshot
        class FakeAlpaca:
            def __init__(self): self.calls=[]
            def bars(self, symbols, start, end, adjustment):
                self.calls.append((tuple(symbols), adjustment))
                yield {symbol:[{'t':day+'T16:00:00Z','o':'100','h':'103','l':'99','c':'101','v':str(1000+i*10)}
                               for i,day in enumerate(sessions)] for symbol in symbols}
        sessions=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(21)]
        roster={'members':[{'ticker':f'T{i}','name':f'Test {i}'} for i in range(101)],
                'source':'test','observedAt':'test'}
        api=FakeAlpaca()
        snapshot=collect_snapshot(api,roster,sessions,datetime(2025,2,1,tzinfo=timezone.utc))
        self.assertEqual(len(snapshot['securities']),101)
        self.assertEqual([len(call[0]) for call in api.calls],[size for batch_size in [20,20,20,20,20,1] for size in (batch_size,batch_size)])
        self.assertEqual([call[1] for call in api.calls],['raw','all']*6)
        self.assertEqual(snapshot['securities']['T0']['bars'][-1]['volume'],1200)

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app.models import NasdaqScannerSnapshot
        from scripts.collect_nasdaq_scanner import persist_snapshot
        engine=create_engine('sqlite://')
        NasdaqScannerSnapshot.__table__.create(engine)
        Session=sessionmaker(bind=engine)
        with Session() as db:
            row=persist_snapshot(db,snapshot)
            self.assertEqual(row.expected_count,101)
            self.assertEqual(row.collected_count,101)
        with Session() as db:
            row=db.get(NasdaqScannerSnapshot,1)
            loaded,prepared=read_snapshot_payload(row.payload,row.content_sha256)
            result=scan(loaded,prepared,z_min=-5,adv_min=0)
            self.assertEqual(result['source'],'alpaca_sip_adjusted_current_ndx_v1')
            self.assertEqual(result['expectedCount'],101)
            self.assertEqual(result['collectedCount'],101)
            self.assertEqual(result['evaluatedCount'],101)
        engine.dispose()

    def test_latest_only_101_responses_are_rejected_and_previous_db_snapshot_is_untouched(self):
        from scripts.collect_nasdaq_scanner import collect_snapshot, persist_snapshot, DataError
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app.models import NasdaqScannerSnapshot
        class LatestOnly:
            def bars(self,symbols,start,end,adjustment):
                day=sessions[-1]
                yield {symbol:[{'t':day+'T16:00:00Z','o':'100','h':'103','l':'99','c':'101','v':'1000'}]
                      for symbol in symbols}
        sessions=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(21)]
        roster={'members':[{'ticker':f'T{i}','name':f'Test {i}'} for i in range(101)],
                'source':'test','observedAt':'test'}
        engine=create_engine('sqlite://')
        NasdaqScannerSnapshot.__table__.create(engine)
        Session=sessionmaker(bind=engine)
        previous=fixture(101)
        with Session() as db: persist_snapshot(db,previous)
        with Session() as db:
            old_payload=db.get(NasdaqScannerSnapshot,1).payload
            with self.assertRaises(DataError):
                collect_snapshot(LatestOnly(),roster,sessions,datetime(2025,2,1,tzinfo=timezone.utc))
            self.assertEqual(db.get(NasdaqScannerSnapshot,1).payload,old_payload)
        engine.dispose()

    def test_snapshot_reader_rejects_incomplete_latest_21_session_coverage(self):
        s=fixture()
        latest=s['sessions'][-1]
        for sec in s['securities'].values():
            sec['bars']=[sec['bars'][-1]]
        s['errors']={}
        payload=gzip.compress(json.dumps(s).encode())
        import hashlib
        with self.assertRaises(ValueError):
            read_snapshot_payload(payload,hashlib.sha256(payload).hexdigest())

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
        p=prepare(s)
        with patch('app.nasdaq_scanner.completed_sessions',return_value=s['sessions']):
            r=scan(s,p,z_min=-5,adv_min=0)
        self.assertEqual(r['dataStatus'],'partial');self.assertEqual(r['collectedCount'],3)
        self.assertEqual(r['stats']['matured'],0)

    def test_latest_completed_exchange_session_controls_freshness(self):
        s=fixture()
        s['fetchedAt']='2026-12-31T22:00:00+00:00'
        now=datetime(2026,12,31,22,30,tzinfo=timezone.utc)
        s['sessions'][-1]='2026-12-30'
        r=scan(s,{},now=now)
        self.assertEqual(r['dataStatus'],'stale')
        self.assertEqual(r['expectedLatestSession'],'2026-12-31')
        self.assertEqual(r['freshnessReason'],'missing_latest_session')
        s['sessions'][-1]='2026-12-31'
        prepared={'2026-12-31':[{'price':1} for _ in s['securities']]}
        self.assertEqual(scan(s,prepared,now=now)['dataStatus'],'available')
        holiday=datetime(2027,1,1,18,tzinfo=timezone.utc)
        r=scan(s,prepared,now=holiday)
        self.assertEqual(r['expectedLatestSession'],'2026-12-31')
        self.assertEqual(r['dataStatus'],'available')
        self.assertEqual(scan(s,{},now=holiday)['dataStatus'],'partial')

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

    def test_http_source_and_access_are_independent_from_yahoo_theme_source(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        from app.database import get_db
        from app.models import NasdaqScannerSnapshot
        from app.routers.scanner import router
        from scripts.collect_nasdaq_scanner import persist_snapshot
        app=FastAPI();app.include_router(router)
        engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
        NasdaqScannerSnapshot.__table__.create(engine)
        Session=sessionmaker(bind=engine)
        s=fixture(101)
        with Session() as db: persist_snapshot(db,s)
        def override_get_db():
            with Session() as db: yield db
        app.dependency_overrides[get_db]=override_get_db
        client=TestClient(app)
        token='a'*32
        with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':'yahoo_theme_v1','QS_NASDAQ_SOURCE':'','QS_NASDAQ_PRIVATE_TOKEN':token}):
            self.assertEqual(client.get('/scanner/nasdaq100',headers={'Authorization':'Bearer '+token}).status_code,503)
        with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':'','QS_NASDAQ_SOURCE':'alpaca_sip_adjusted_current_ndx_v1','QS_NASDAQ_PRIVATE_TOKEN':token}):
            self.assertEqual(client.get('/scanner/nasdaq100').status_code,401)
            response=client.get('/scanner/nasdaq100',headers={'Authorization':'Bearer '+token})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['source'],'alpaca_sip_adjusted_current_ndx_v1')
            self.assertEqual(response.json()['storage'],'postgresql')
            self.assertEqual(response.json()['expectedCount'],101)
        engine.dispose()

if __name__=='__main__':unittest.main()
