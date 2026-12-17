"""Read-only startup contract; never upgrades or stamps a database."""
from pathlib import Path
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from .database import Base
from . import models  # register metadata


def assert_runtime_schema(engine):
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / 'alembic.ini'))
    config.set_main_option('script_location', str(root / 'alembic'))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            if not inspector.has_table('alembic_version'):
                raise RuntimeError('SCHEMA_MISMATCH: migration revision missing; run reviewed migration separately')
            actual = set(connection.execute(text('SELECT version_num FROM alembic_version')).scalars())
            if actual != expected:
                raise RuntimeError('SCHEMA_MISMATCH: migration revision differs from this release')
            pipeline_columns = {
                'opening_bars': {'id', 'ticker', 'session_date', 'open', 'high', 'low', 'close', 'volume', 'observed_at', 'fetched_at', 'source'},
                'daily_prices': {'id', 'ticker', 'session_date', 'open', 'high', 'low', 'close', 'volume', 'observed_at', 'fetched_at', 'source', 'adjusted_close', 'dividends', 'stock_splits', 'capital_gains'},
                'backfill_checkpoints': {'id', 'run_key', 'ticker', 'start_date', 'end_date', 'source', 'row_count', 'completed_at'},
            }
            for name, required in pipeline_columns.items():
                if not inspector.has_table(name) or not required.issubset({c['name'] for c in inspector.get_columns(name)}):
                    raise RuntimeError('SCHEMA_MISMATCH: pipeline storage missing or incompatible: ' + name)
            for table in Base.metadata.sorted_tables:
                if not inspector.has_table(table.name):
                    raise RuntimeError('SCHEMA_MISMATCH: required table missing: ' + table.name)
                names = {column['name'] for column in inspector.get_columns(table.name)}
                if not set(table.columns.keys()).issubset(names):
                    raise RuntimeError('SCHEMA_MISMATCH: required column missing: ' + table.name)
                connection.execute(table.select().limit(0))
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError('SCHEMA_CHECK_FAILED: database unavailable or incompatible; startup refused') from None

