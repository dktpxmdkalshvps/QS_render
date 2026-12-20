import copy
import math
from statistics import fmean,pstdev
import pytest
from app.research_config import load_config,require_registration,readiness
from app.research_screen import screen,zscores,features

def records():
    return [dict(ticker=f'S{i}',member_at_asof=True,halted=False,bars=[
        dict(rawClose=100,adjustedClose=100*math.exp((i+1)*.0005*j + .003*math.sin(j*(i+1))),volume=1_000_000+j*100*(i+1))
        for j in range(61)]) for i in range(12)]

def test_zscore_invariants():
    z=zscores([1,2,3,4,50])
    assert abs(fmean(z))<1e-12
    assert pstdev(z)==pytest.approx(1)

def test_order_and_r0_population():
    data=records();config=load_config()
    result=screen(data,config)
    assert result==screen(list(reversed(data)),config)
    assert sum(r['candidate'] for r in result)==2
    assert all(r['scores']['E2'] is not None for r in result)
    # High volatility rejection retains its pre-filter score/rank.
    assert any(r['decision']=='REJECT' and r['scores'] and r['rank_pct'] for r in result)

def test_unknown_halt_and_membership_abstain():
    data=records();data[0]['halted']=None;data[1]['member_at_asof']=None
    rows=screen(data,load_config())
    assert rows[0]['decision']=='ABSTAIN' and not rows[0]['scores']
    assert rows[1]['decision']=='ABSTAIN' and not rows[1]['scores']

def test_missing_raw_price_is_not_adjusted_fallback():
    data=records();del data[0]['bars'][-1]['rawClose']
    assert screen(data,load_config())[0]['reason_codes']==['FEATURE_DATA_UNAVAILABLE']

def test_volume_baseline_excludes_current():
    bars=records()[0]['bars'];a=features(bars);bars[-1]['volume']*=2
    assert features(bars)['v']-a['v']==pytest.approx(math.log(2))

def test_missing_price_no_forward_fill():
    data=records();data[0]['bars'][-5]=None
    assert screen(data,load_config())[0]['decision']=='ABSTAIN'

def test_configuration_consumed_and_validated():
    data=records();config=load_config();a=screen(data,config)
    config['signal']['weights']=[1,0]
    b=screen(data,config)
    assert b[0]['scores']['E2']==b[0]['features']['z20']
    assert a[0]['scores']['E2']!=b[0]['scores']['E2']
    config['signal']['windows']=[5,60]
    with pytest.raises(ValueError):screen(data,config)

def test_registration_blocks_default_and_readiness_has_no_results():
    with pytest.raises(ValueError,match='N_TRIALS_UNREGISTERED'):require_registration(load_config())
    assert readiness()['candidate_rows']==[]
    assert not readiness()['formal_run_enabled']

def test_duplicates_rejected():
    data=records()
    with pytest.raises(ValueError,match='Duplicate'):screen(data+[copy.deepcopy(data[0])],load_config())

def test_readiness_route_has_no_private_results():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers.research import router
    app=FastAPI();app.include_router(router)
    response=TestClient(app).get('/api/v1/research/readiness')
    assert response.status_code==200
    body=response.json()
    assert body['asof'] is None and body['data_source'] is None
    assert body['candidate_rows']==[] and body['arm']=='A'
    assert body['disclaimer'].startswith('실험용 연구 출력입니다.')

def test_flat_volume_does_not_disable_price_hypothesis():
    data=records()
    for record in data:
        for bar in record['bars']:bar['volume']=1_000_000
    rows=screen(data,load_config())
    assert all(row['scores']['E2'] is not None for row in rows)
    assert all(row['scores']['E3'] is None for row in rows)
    assert sum(row['candidate'] for row in rows)==2
