"""Separate intraday storage. Never fall back to the application's DATABASE_URL."""
from sqlalchemy import (Column, Float, Integer, JSON, MetaData, String, Table,
                        create_engine, select)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import make_url

metadata = MetaData()
bars = Table('qs_sip_15m', metadata,
             Column('ticker', String, primary_key=True),
             Column('stamp', String, primary_key=True, index=True),
             *(Column(k, Float, nullable=False) for k in 'ohlcv'))
state = Table('qs_sip_state', metadata,
              Column('key', String, primary_key=True), Column('payload', JSON, nullable=False))
scans = Table('qs_sip_scans', metadata,
              Column('minutes', Integer, primary_key=True),
              Column('start', String, primary_key=True), Column('payload', JSON, nullable=False))


def engine_for(url):
    url = make_url(url)
    if url.get_backend_name() in ('postgres', 'postgresql'):
        return create_engine(url.set(drivername='postgresql+psycopg'), pool_pre_ping=True,
                             connect_args={'connect_timeout': 8}, hide_parameters=True)
    if url.get_backend_name() != 'sqlite':
        raise ValueError('Expected PostgreSQL or local SQLite')
    return create_engine(url, hide_parameters=True)


def upsert(conn, table, records):
    if not records:
        return
    dialect = postgresql if conn.dialect.name == 'postgresql' else sqlite
    stmt = dialect.insert(table)
    changes = {c.name: stmt.excluded[c.name] for c in table.c if not c.primary_key}
    conn.execute(stmt.on_conflict_do_update(index_elements=list(table.primary_key),
                                            set_=changes), records)


def get_state(conn, key):
    return conn.scalar(select(state.c.payload).where(state.c.key == key))


def put_state(conn, key, payload):
    upsert(conn, state, [dict(key=key, payload=payload)])
