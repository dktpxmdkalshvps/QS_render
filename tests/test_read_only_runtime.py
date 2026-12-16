import os
os.environ['DATABASE_URL']='sqlite://'
import subprocess
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.database import get_db
from app.main import app


class ReadOnlyTests(unittest.TestCase):
    def setUp(self):
        def must_not_connect():
            raise AssertionError('Write request reached DB dependency')
            yield
        app.dependency_overrides[get_db]=must_not_connect
        self.client=TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_writes_block_before_validation_or_database(self):
        for path in ('/api/stocks','/api/themes/ai/snapshots','/api/market-calendar','/api/refresh-runs',
                     '/api/stocks/','/api/%73tocks','/unknown'):
            for method in ('POST','PUT','PATCH','DELETE'):
                with self.subTest(path=path,method=method):
                    r=self.client.request(method,path,json={'ticker':'SHOULD_NOT_WRITE'})
                    self.assertEqual(r.status_code,405,r.text)
                    self.assertEqual(r.json()['detail']['code'],'PUBLIC_WRITES_DISABLED')
                    self.assertEqual(r.headers['Allow'],'GET, HEAD, OPTIONS')

    def test_no_authentication_header_can_bypass_read_only_mode(self):
        for headers in ({},{'Authorization':'Bearer anything'},{'X-API-Key':'anything'},
                        {'Origin':'https://qs-front-psi.vercel.app'}):
            self.assertEqual(self.client.post('/api/stocks',json={},headers=headers).status_code,405)

    def test_read_and_preflight_behavior(self):
        self.assertEqual(self.client.get('/').status_code,200)
        self.assertEqual(self.client.get('/market/banner').status_code,200)
        self.assertEqual(self.client.get('/openapi.json').status_code,200)
        response=self.client.options('/api/stocks',headers={
            'Origin':'https://qs-front-psi.vercel.app','Access-Control-Request-Method':'POST'})
        self.assertNotEqual(response.status_code,200)

    def test_startup_never_invokes_migration(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            temporary=Path(directory); log=temporary/'called'
            for name in ('python','gunicorn','alembic'):
                stub=temporary/name
                stub.write_text('#!/bin/sh\nprintf "%s\\n" "'+name+' $*" >> "$QS_TEST_LOG"\n'+
                                ('exit 99\n' if name=='alembic' else 'exit 0\n'))
                stub.chmod(0o755)
            env=dict(os.environ,PATH=str(temporary)+os.pathsep+os.environ['PATH'],QS_TEST_LOG=str(log))
            response=subprocess.run(['bash',str(root/'start.sh')],env=env,capture_output=True,text=True)
            self.assertEqual(response.returncode,0,response.stderr)
            calls=log.read_text()
            self.assertIn('gunicorn app.main:app',calls)
            self.assertNotIn('alembic',calls)

if __name__=='__main__': unittest.main()
