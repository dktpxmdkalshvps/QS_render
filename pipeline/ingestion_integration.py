from datetime import datetime,timezone,timedelta
import os
from sqlalchemy import create_engine,text
from market_pipeline import ingest,session_for
engine=create_engine(os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg://",1))
now=datetime(2026,12,14,21,20,tzinfo=timezone.utc)
day,start,end=session_for(now,"close")
symbols=[f"T{i}" for i in range(101)]
def fixture(symbol,day,start,end,phase,now):
    return [10,12,9,11,100],end if phase=="close" else start+timedelta(minutes=5)
def failure(symbol,*args):
    if symbol==symbols[-1]: raise ValueError("provider unavailable")
    return [10,12,9,11,999],end
def count(table):
    with engine.connect() as conn:
        return conn.execute(text(f"select count(*) from {table} where source='fixture_ingestion'")).scalar_one()
for _ in range(2):
    assert ingest(engine,symbols,day,start,end,"close",now,fixture,lambda _:None)==101
assert count("daily_prices")==101
opened=datetime(2026,12,14,14,50,tzinfo=timezone.utc)
assert ingest(engine,symbols,day,start,end,"open",opened,fixture,lambda _:None)==101
assert count("opening_bars")==101
try:
    ingest(engine,symbols,day,start,end,"close",now,failure,lambda _:None)
except RuntimeError:
    pass
else:
    raise AssertionError("Failed provider batch accepted")
with engine.connect() as conn:
    assert conn.execute(text("select count(*) from daily_prices where source='fixture_ingestion' and volume=100")).scalar_one()==101
print("PASS: 101-security collection-to-storage fixture, retry failure preserves prior data")

