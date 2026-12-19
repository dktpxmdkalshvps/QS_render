"""Bootstrap execution is opt-in, target-gated, and absent from web startup."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
BACKEND=ROOT/'backend' if (ROOT/'backend').is_dir() else ROOT


class ThemeBootstrapTests(unittest.TestCase):
    def run_build(self, flag='0', target=None):
        with tempfile.TemporaryDirectory() as folder:
            directory=Path(folder); log=directory/'calls'
            for name in ('python','pip'):
                p=directory/name
                p.write_text('#!/bin/sh\nprintf "%s\\n" "'+name+' $*" >> "$QS_TEST_LOG"\n')
                p.chmod(0o755)
            env=dict(os.environ,PATH=str(directory)+os.pathsep+os.environ['PATH'],
                     QS_TEST_LOG=str(log),QS_RUN_THEME_INGEST=flag)
            env.pop('QS_THEME_EXPECT_DATABASE',None)
            if target:env['QS_THEME_EXPECT_DATABASE']=target
            result=subprocess.run(['bash',str(BACKEND/'build.sh')],env=env,capture_output=True,text=True)
            return result.returncode,log.read_text()

    def test_default_build_never_collects(self):
        code,log=self.run_build()
        self.assertEqual(code,0)
        self.assertNotIn('app.theme_ingest',log)
        self.assertNotIn('requirements-collector',log)

    def test_opt_in_without_database_target_stops(self):
        code,log=self.run_build('1')
        self.assertNotEqual(code,0)
        self.assertNotIn('app.theme_ingest',log)

    def test_opt_in_runs_target_bound_offline_job_only(self):
        code,log=self.run_build('1','qs_theme_ci')
        self.assertEqual(code,0)
        self.assertIn('python -m app.theme_ingest --write --expect-database qs_theme_ci',log)
        self.assertNotIn('alembic',log)


if __name__=='__main__':unittest.main()
