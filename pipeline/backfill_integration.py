from datetime import date
import os
from sqlalchemy import create_engine,text
from backfill import run,window,expected_sessions
from test_backfill import fixture,NOW
engine=create_engine(os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg://",1))
start,end=window(NOW)
symbols=["NVDA","QQQ"]
calls=[]
def provider(symbol,start,end):
    calls.append(symbol)
    return fixture(start,end)
def fail(symbol,start,end):
    if symbol=="QQQ": raise RuntimeError("offline")
    return provider(symbol,start,end)
def count():
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM daily_prices WHERE source='fixture_history'")).scalar_one()
with engine.connect() as c:
    original=c.execute(text("SELECT to_jsonb(s)::text FROM stocks s ORDER BY id")).scalars().all()
n=len(expected_sessions(start,end))
r=run(engine,symbols,start,end,"fixture-v1",NOW,fail,sleep=lambda _:None)
assert r["completed"]==1 and len(r["failures"])==1 and count()==n
calls.clear()
r=run(engine,symbols,start,end,"fixture-v1",NOW,provider,sleep=lambda _:None)
assert r["skipped"]==1 and r["completed"]==1 and calls==["QQQ"] and count()==2*n
calls.clear()
r=run(engine,symbols,start,end,"fixture-v1",NOW,provider,sleep=lambda _:None)
assert r["skipped"]==2 and not calls
r=run(engine,symbols,start,end,"fixture-v1",NOW,provider,refresh=True,sleep=lambda _:None)
assert r["completed"]==2 and count()==2*n
with engine.connect() as c:
    assert c.execute(text("SELECT count(*) FROM daily_prices WHERE source='fixture_history' AND adjusted_close=10.5 AND dividends=0.1 AND stock_splits=2")).scalar_one()==2*n
    assert c.execute(text("SELECT count(*) FROM backfill_checkpoints")).scalar_one()==2
    assert c.execute(text("SELECT to_jsonb(s)::text FROM stocks s ORDER BY id")).scalars().all()==original
print(f"PASS: {2*n} historical fixture rows, checkpoint resume, corporate actions, refresh and original stocks preserved")

