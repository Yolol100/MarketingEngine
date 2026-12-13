"""Verify durable offline job receipts and repeat-run idempotence."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MarketingPlatformWorker(unittest.TestCase):
    def test_fixture_worker_durable_idempotence(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/'queue.sqlite'
            cmd = [sys.executable,'-B',str(ROOT/'platform/jobs/worker.py'),'--db',str(db),
                   '--at','2026-12-14T06:02:00+00:00',
                   '--change-id','c69f4090-3c54-4c65-a35e-b93e3057d02a']
            first = json.loads(subprocess.check_output(cmd,text=True,timeout=30))
            second = json.loads(subprocess.check_output(cmd,text=True,timeout=30))
            self.assertEqual(first['processed'],3)
            self.assertEqual(first['done'],3)
            self.assertEqual(first['receipts'],3)
            self.assertEqual(second['processed'],0)
            self.assertEqual(second['receipts'],3)
            self.assertEqual(first['live_status'],'NOT_RUN')
            with sqlite3.connect(db) as con:
                rows = con.execute('SELECT name,status,operation_count FROM fixture_receipts').fetchall()
            self.assertEqual({r[0] for r in rows},{'15m','daily','post-change'})
            self.assertTrue(all(r[1]=='OFFLINE_PASS' and r[2]>=71 for r in rows))
