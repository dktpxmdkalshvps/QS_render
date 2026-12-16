import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from fastapi.testclient import TestClient
from app.schema_check import assert_runtime_schema
from app.main import app


class SchemaContractTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.url = 'sqlite:///' + str(Path(self.directory.name) / 'test.db')
        self.engine = create_engine(self.url)

    def tearDown(self):
        self.engine.dispose()
        self.directory.cleanup()

    def migrate(self):
        root = Path(__file__).resolve().parents[1]
        cfg = Config(str(root / 'alembic.ini'))
        cfg.set_main_option('script_location', str(root / 'alembic'))
        with patch('app.config.get_settings') as settings:
            settings.return_value.database_url = self.url
            command.upgrade(cfg, 'head')

    def test_empty_schema_fails_and_does_not_create_tables(self):
        with self.assertRaisesRegex(RuntimeError, 'SCHEMA_MISMATCH'):
            assert_runtime_schema(self.engine)
        self.assertEqual(inspect(self.engine).get_table_names(), [])

    def test_reviewed_migration_passes_but_revision_drift_fails(self):
        self.migrate()
        assert_runtime_schema(self.engine)
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='other'"))
        with self.assertRaisesRegex(RuntimeError, 'SCHEMA_MISMATCH'):
            assert_runtime_schema(self.engine)

    def test_physical_column_drift_fails_even_with_correct_revision(self):
        self.migrate()
        with self.engine.begin() as connection:
            connection.execute(text('ALTER TABLE stocks RENAME COLUMN ticker TO unexpected'))
        with self.assertRaisesRegex(RuntimeError, 'SCHEMA_MISMATCH'):
            assert_runtime_schema(self.engine)

    def test_app_lifespan_refuses_invalid_schema(self):
        with patch('app.main.engine', self.engine):
            with self.assertRaisesRegex(RuntimeError, 'SCHEMA_MISMATCH'):
                with TestClient(app):
                    self.fail('Should never serve traffic')

if __name__ == '__main__': unittest.main()
