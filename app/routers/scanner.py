from datetime import date
import hmac
import os
from fastapi import APIRouter,Depends,Header,HTTPException,Query,Response
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import NasdaqScannerSnapshot
from app.nasdaq_scanner import read_snapshot_payload,scan

SOURCE='alpaca_sip_adjusted_current_ndx_v1'
router=APIRouter(tags=['nasdaq-scanner'])


def authorize(authorization):
    token=os.environ.get('QS_NASDAQ_PRIVATE_TOKEN','').strip()
    if len(token)<32:
        raise HTTPException(503,detail='NASDAQ scanner access is not configured')
    provided=authorization.removeprefix('Bearer ') if authorization and authorization.startswith('Bearer ') else ''
    if not hmac.compare_digest(token.encode(),provided.encode()):
        raise HTTPException(401,detail='Authentication required',headers={'WWW-Authenticate':'Bearer'})


@router.get('/scanner/nasdaq100')
def nasdaq100(response:Response,authorization:str|None=Header(None),db:Session=Depends(get_db),
              asof:date|None=None,z_min:float=Query(.6,ge=-5,le=10),
              adv_min:float=Query(20_000_000,ge=0,le=10_000_000_000),
              cost_bps:float=Query(10,ge=0,le=100),above_ma:bool=False,ticker:str|None=None):
    if os.environ.get('QS_NASDAQ_SOURCE','').strip()!=SOURCE:
        raise HTTPException(503,detail='NASDAQ Alpaca source is not enabled')
    authorize(authorization)
    response.headers['Cache-Control']='private, no-store'
    response.headers['Vary']='Authorization'
    try:
        row=db.get(NasdaqScannerSnapshot,1)
    except Exception:
        raise HTTPException(503,detail='NASDAQ PostgreSQL snapshot unavailable') from None
    if row is None:
        raise HTTPException(503,detail='NASDAQ PostgreSQL snapshot unavailable')
    if row.source!=SOURCE:
        raise HTTPException(503,detail='NASDAQ snapshot source mismatch')
    try:
        snapshot,prepared=read_snapshot_payload(row.payload,row.content_sha256)
    except (OSError,ValueError,KeyError,TypeError):
        raise HTTPException(503,detail='NASDAQ PostgreSQL snapshot invalid or incomplete') from None
    if row.collected_count != len(snapshot['securities']) or row.expected_count != len(snapshot['roster']['members']):
        raise HTTPException(503,detail='NASDAQ snapshot metadata mismatch')
    try:
        result=scan(snapshot,prepared,asof.isoformat() if asof else None,z_min,adv_min,cost_bps,above_ma,ticker)
    except ValueError as exc:
        raise HTTPException(422,detail=str(exc)) from None
    result['storage']='postgresql'
    return result
