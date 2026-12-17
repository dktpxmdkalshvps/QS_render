import unittest
from sqlalchemy import create_engine
from backfill import guard
from pilot import pilot_symbols


class PilotTests(unittest.TestCase):
    def test_small_universe_is_separate_from_full_manifest(self):
        self.assertEqual(pilot_symbols('QQQ,AAPL'), ['QQQ', 'AAPL'])
        for value in ('AAPL', 'QQQ,QQQ', 'QQQ,aapl', 'QQQ,A,B,C,D,E', ''):
            with self.assertRaises(ValueError):
                pilot_symbols(value)

    def test_write_guard_rejects_operational_and_ambiguous_targets(self):
        for url in ('sqlite://',
                    'postgresql+psycopg://qs_ci:x@db.example:5432/qs_ci_source',
                    'postgresql+psycopg://qs_ci:x@127.0.0.1:5432/production',
                    'postgresql+psycopg://qs_ci:x@127.0.0.1:5433/qs_ci_source',
                    'postgresql+psycopg://qs_ci:x@127.0.0.1:5432/qs_ci_source?host=db.example'):
            engine = create_engine(url)
            try:
                with self.assertRaises(ValueError):
                    guard(engine)
            finally:
                engine.dispose()


if __name__ == '__main__':
    unittest.main()
