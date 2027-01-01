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
            # This release can serve the existing API before the additive NASDAQ migration.
            # No other revision drift is accepted.
            nasdaq_bridge = expected == {'202612310002'} and actual == {'202605150001'}
            if actual != expected and not nasdaq_bridge:
                raise RuntimeError('SCHEMA_MISMATCH: migration revision differs from this release')
            for table in Base.metadata.sorted_tables:
                if nasdaq_bridge and table.name == 'nasdaq_scanner_snapshots' and not inspector.has_table(table.name):
                    continue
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
