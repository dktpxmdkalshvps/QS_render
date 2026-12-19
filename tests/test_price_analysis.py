"""Formula, time-boundary and HTTP contracts; no test fixtures reach production."""
import os
os.environ.setdefault('DATABASE_URL','sqlite://')
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend' if (ROOT/'backend').is_dir() else ROOT))
import unittest
import math
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base,get_db
from app.models import Stock,ThemeSnapshot
from app.main import app
from app.price_analysis import indicators,ema,predict,backcheck,forecast
from app.theme_screen import SOURCE


class FormulaTests(unittest.TestCase):
    def test_exchange_calendar_has_christmas_and_early_close_not_invented_earnings(self):
        from app.market_data import calendar_events
        from datetime import date
        events=calendar_events(date(2026,12,19),10)
        self.assertTrue(any(e['date']=='2026-12-25' and '휴장' in e['title'] for e in events))
        self.assertTrue(any(e['date']=='2026-12-24' and '조기' in e['title'] for e in events))
        self.assertTrue(all(e['type']=='holiday' for e in events))

    def test_adjustment_rebases_to_actual_latest_close_and_rejects_gaps(self):
        import pandas as pd
        from app.theme_ingest import price_history
        index=pd.date_range('2024-01-01',periods=320,freq='B')
        close=[100.]*160+[50.]*160
        frame=pd.DataFrame({'Open':close,'High':close,'Low':close,'Close':close,
            'Adj Close':[50.]*320,'Volume':[1000]*320},index=index.tz_localize('America/New_York'))
        schedule=pd.DataFrame(index=index)
        rows=price_history(frame,schedule)
        self.assertEqual(rows[0]['close'],50.)
        self.assertEqual(rows[-1]['close'],50.)
        with self.assertRaises(ValueError):price_history(frame.drop(frame.index[20]),schedule)
    def test_sma_rsi_and_bollinger_on_flat_prices(self):
        bars=[{'date':str(i),'close':100,'volume':1000} for i in range(300)]
        points=indicators(bars)
        self.assertIsNone(points[13]['rsi'])
        self.assertEqual(points[-1]['rsi'],50)
        self.assertEqual(points[-1]['bb_lower'],100)
        self.assertEqual(points[-1]['bb_upper'],100)
        self.assertEqual(points[-1]['macd_hist'],0)
        self.assertEqual(points[-1]['ma200'],100)

    def test_ema_seed_and_rsi_one_way_series(self):
        self.assertEqual(ema([1,2,3,4],3),[None,None,2,3])
        points=indicators([{'close':i+1} for i in range(300)])
        self.assertEqual(points[-1]['rsi'],100)
        self.assertEqual(points[-1]['ma5'],298)
        self.assertAlmostEqual(points[-1]['bb_mid'],290.5)

    def test_flat_models_and_positive_ordered_prediction_bounds(self):
        for model in ('drift','arima'):
            rows=predict([100.]*300,7,model)
            self.assertEqual(len(rows),7)
            for p in rows:
                self.assertAlmostEqual(p['yhat'],100)
                self.assertLessEqual(p['yhat_lower'],p['yhat'])
                self.assertLessEqual(p['yhat'],p['yhat_upper'])

    def test_geometric_drift_matches_closed_form(self):
        prices=[100*math.exp(.001*i) for i in range(300)]
        self.assertAlmostEqual(predict(prices,7,'drift')[-1]['yhat'],prices[-1]*math.exp(.007))

    def test_rolling_backcheck_does_not_train_on_held_out_prices(self):
        import app.price_analysis as module
        prices=[100+i/10 for i in range(400)]
        with patch.object(module,'predict',wraps=predict) as spy:
            result=backcheck(prices,'arima')
        self.assertEqual(result['sessions'],60)
        self.assertEqual(spy.call_args_list[0].args[0],prices[:340])
        self.assertEqual(spy.call_args_list[-1].args[0],prices[:-1])

    def test_invalid_prices_are_rejected(self):
        for bad in ([100.]*200,[100.]*299+[float('nan')],[100.]*299+[0.]):
            with self.assertRaises(ValueError):predict(bad,7,'drift')


class DetailHTTPTests(unittest.TestCase):
    def setUp(self):
        import pandas_market_calendars as mcal
        self.now=datetime.now(timezone.utc)
        schedule=mcal.get_calendar('NASDAQ').schedule(start_date=self.now.date()-timedelta(days=1700),end_date=self.now.date())
        schedule=schedule[schedule.market_close<=self.now].iloc[-1000:]
        self.bars=[dict(date=stamp.date().isoformat(),open=100.,high=101.,low=99.,close=100.,volume=1000) for stamp in schedule.index]
        self.engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        Base.metadata.create_all(self.engine)
        self.payload={'version':1,'batch':'synthetic-test-only','metrics':{'per':10.,'roe':20.,'marketCap':1e10},
            'history':self.bars,'sessionDate':self.bars[-1]['date'],'financials':{'revenue':[],'operatingIncome':[],'netIncome':[],'eps':[]},
            'priceType':'provider_adjusted_rebased_to_last_close'}
        with Session(self.engine) as db:
            db.add(Stock(ticker='TEST',name='Synthetic test only',market='NASDAQ'));db.flush()
            db.add(ThemeSnapshot(theme_key='bugatti',theme_name='test',ticker='TEST',source=SOURCE,created_at=self.now,payload=self.payload));db.commit()
        def override():
            with Session(self.engine) as db:yield db
        app.dependency_overrides[get_db]=override
        from app.market_data import get_market_db
        app.dependency_overrides[get_market_db]=override
        self.env=patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':SOURCE});self.env.start()
        self.client=TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear();self.env.stop();self.engine.dispose()

    def test_all_periods_have_real_chart_and_warm_indicators(self):
        counts=[]
        for period in ('1mo','3mo','6mo','1y','2y'):
            r=self.client.get('/stocks/TEST?period='+period)
            self.assertEqual(r.status_code,200,r.text)
            data=r.json()['data'];counts.append(len(data['chartData']))
            self.assertEqual(data['price'],100)
            self.assertEqual(data['per'],10)
            self.assertEqual(data['chartData'][0]['ma200'],100)
        self.assertEqual(counts,sorted(counts))

    def test_technical_contract_has_all_calculated_indicators(self):
        r=self.client.get('/analysis/TEST/technical?period=1mo')
        self.assertEqual(r.status_code,200,r.text)
        data=r.json()['data'];last=data['data'][-1]
        for key in ('ma5','ma20','ma60','rsi','macd','macd_signal','macd_hist','bb_upper','bb_lower'):
            self.assertIsNotNone(last[key])
        self.assertEqual(len(data['signal']['details']),4)

    def test_market_banner_reads_actual_selected_snapshot_contract(self):
        self.assertEqual(self.client.get('/market/banner').json()['data']['indices'],[])
        with Session(self.engine) as db:
            row=db.query(ThemeSnapshot).first()
            row.payload={**row.payload,'marketData':{'indices':[{'symbol':'TEST','name':'Test fixture',
                'price':100,'change':1,'changePercent':1}],'exchangeRates':[],'lastUpdated':self.now.isoformat()}}
            db.commit()
        data=self.client.get('/market/banner').json()['data']
        self.assertEqual(data['indices'][0]['price'],100)

    def test_forecast_contract_has_seven_exchange_sessions_and_honest_models(self):
        r=self.client.get('/analysis/TEST/forecast?model=both&days=7')
        self.assertEqual(r.status_code,200,r.text)
        data=r.json()['data']
        self.assertEqual([m['model'] for m in data['models']],['drift','arima'])
        self.assertNotIn('prophet',data)
        for m in data['models']:
            self.assertEqual(len(m['forecast']),7)
            self.assertEqual(m['validation']['sessions'],60)
            self.assertTrue(all(p['date']>data['lastDate'] for p in m['forecast']))
            self.assertTrue(all(datetime.fromisoformat(p['date']).weekday()<5 for p in m['forecast']))

    def test_holiday_not_mistaken_for_forecast_session(self):
        bars=[{**b,'date':'2026-12-18'} for b in self.bars]
        out=forecast('TEST',bars,7)
        dates=[p['date'] for p in out['arima']['forecast']]
        self.assertNotIn('2026-12-25',dates)
        self.assertEqual(dates[0],'2026-12-21')

    def test_bad_parameters_and_unknown_symbols_fail_explicitly(self):
        for path in ('/analysis/TEST/forecast?model=prophet','/analysis/TEST/forecast?days=31','/analysis/TEST/technical?period=nope'):
            self.assertEqual(self.client.get(path).status_code,422)
        self.assertEqual(self.client.get('/analysis/UNKNOWN/forecast').status_code,404)

    def test_corrupt_or_stale_history_is_never_synthesized(self):
        with Session(self.engine) as db:
            row=db.query(ThemeSnapshot).first();row.created_at=self.now-timedelta(hours=73);db.commit()
        self.assertEqual(self.client.get('/analysis/TEST/forecast').status_code,503)
        self.assertEqual(self.client.get('/stocks/TEST').status_code,503)


if __name__=='__main__':unittest.main()
