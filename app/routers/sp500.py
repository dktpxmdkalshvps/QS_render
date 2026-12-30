"""Private research endpoint. Missing access token disables the route."""
import hmac
import os
import sqlite3
from datetime import date
from fastapi import APIRouter, Header, HTTPException, Query, Response
from app.sp500_collect import SNAPSHOT
from app.sp500_scanner import read_scan

router = APIRouter(tags=['private-sp500-scanner'])


def authorize(authorization):
    token = os.environ.get('QS_SP500_PRIVATE_TOKEN','').strip()
    if len(token) < 32:
        raise HTTPException(503, detail='Private scanner is not configured')
    provided = authorization.removeprefix('Bearer ') if authorization and authorization.startswith('Bearer ') else ''
    if not hmac.compare_digest(token.encode(), provided.encode()):
        raise HTTPException(401, detail='Authentication required', headers={'WWW-Authenticate':'Bearer'})


@router.get('/scanner/sp500')
def sp500(response: Response, authorization: str | None = Header(None),
          asof: date | None = None, z_min: float = Query(.6,ge=-5,le=10),
          adv_min: float = Query(20_000_000,ge=0,le=10_000_000_000),
          cost_bps: float = Query(10,ge=0,le=100), above_ma: bool = False, ticker: str | None = None):
    authorize(authorization)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Vary'] = 'Authorization'
    try:
        return read_scan(SNAPSHOT,asof.isoformat() if asof else None,z_min,adv_min,cost_bps,above_ma,ticker)
    except (sqlite3.Error, OSError, KeyError, TypeError):
        raise HTTPException(503,detail='S&P 500 snapshot unavailable') from None
    except ValueError as exc:
        raise HTTPException(422,detail=str(exc)) from None


@router.get('/scanner/sp500/intraday')
def intraday(response: Response, authorization: str | None = Header(None), minutes: int = 15):
    from sqlalchemy.exc import SQLAlchemyError
    from app.intraday.reader import latest, reader

    authorize(authorization)
    if minutes not in (15, 60):
        raise HTTPException(422, detail='Expected 15 or 60 minutes')
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Vary'] = 'Authorization'
    try:
        result = latest(reader(), minutes)
    except (SQLAlchemyError, KeyError, ValueError, OSError):
        raise HTTPException(503, detail='Intraday reader unavailable') from None
    if result is None:
        raise HTTPException(503, detail='No completed intraday snapshot')
    return result
