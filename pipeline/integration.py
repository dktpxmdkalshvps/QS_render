from datetime import datetime,timezone,timedelta
import os
from sqlalchemy import create_engine,text
from market_pipeline import session_for,write_batch
engine=create_engine(os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg://",1))
now=datetime(2026,12,14,21,20,tzinfo=timezone.utc)
day,start,end=session_for(now,"close")
bars={"NVDA":([10,12,9,11,100],end),"QQQ":([20,22,19,21,200],end)}
symbols=list(bars)
with engine.connect() as conn:
    original=conn.execute(text("select to_jsonb(s)::text from stocks s order by id")).scalars().all()
for _ in range(2):
    write_batch(engine,symbols,day,"close",bars,now,"fixture")
opened=datetime(2026,12,14,14,50,tzinfo=timezone.utc)
write_batch(engine,symbols,day,"open",{s:(b[0],start+timedelta(minutes=5)) for s,b in bars.items()},opened,"fixture")
for invalid in ({"NVDA":bars["NVDA"]},{"NVDA":([10,12,9,11,999],end),"QQQ":([20,1,19,21,200],end)}):
    try:
        write_batch(engine,symbols,day,"close",invalid,now,"fixture")
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid batch accepted")
with engine.connect() as conn:
    assert conn.execute(text("select count(*) from daily_prices")).scalar_one()==2
    assert conn.execute(text("select count(*) from opening_bars")).scalar_one()==2
    assert conn.execute(text("select volume from daily_prices where ticker='NVDA'")).scalar_one()==100
    assert conn.execute(text("select to_jsonb(s)::text from stocks s order by id")).scalars().all()==original
print("PASS: atomic batch, repeat upsert, open/close separation, stocks preserved")

