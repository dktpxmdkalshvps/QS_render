from datetime import date
import os
from fastapi import APIRouter,HTTPException,Query
from app.nasdaq_scanner import SNAPSHOT,read_snapshot,scan
from app.theme_screen import SOURCE

router=APIRouter(tags=['nasdaq-scanner'])

@router.get('/scanner/nasdaq100')
def nasdaq100(asof:date|None=None,z_min:float=Query(.6,ge=-5,le=10),
              adv_min:float=Query(20_000_000,ge=0,le=10_000_000_000),
              cost_bps:float=Query(10,ge=0,le=100),above_ma:bool=False,ticker:str|None=None):
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip()!=SOURCE:
        raise HTTPException(503,detail='Public market-data source is not enabled')
    try:
        snapshot,prepared=read_snapshot(str(SNAPSHOT),SNAPSHOT.stat().st_mtime_ns)
    except (OSError,ValueError,KeyError,TypeError):
        raise HTTPException(503,detail='NASDAQ-100 snapshot unavailable or invalid')
    try:
        return scan(snapshot,prepared,asof.isoformat() if asof else None,z_min,adv_min,cost_bps,above_ma,ticker)
    except ValueError as exc:raise HTTPException(422,detail=str(exc))
