import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from datetime import datetime,timezone
from contextlib import closing,redirect_stdout
from unittest.mock import patch
import io
from marketing_engine.core import Blocked, CANCEL
from marketing_engine.local_validation import compare_csv,runtime_health
from marketing_engine.cli import main

class LocalValidationTests(unittest.TestCase):
    def test_roundtrip_values_and_order(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a.csv',Path(d)/'b.csv'
            a.write_text('id,name,amount\n1,Private,1.00\n2,Private,3\n3,Private,7\n')
            b.write_text('amount,name,id\n3,Private,2\n1,Private,1\n5,Private,4\n')
            r=compare_csv(a,b,['id']);self.assertEqual((r['missing_rows'],r['extra_rows'],r['changed_rows'],r['unchanged_rows']),(1,1,1,1));self.assertTrue(r['column_order_changed']);self.assertFalse(r['declared_table_equivalence']);self.assertNotIn('Private',json.dumps(r));self.assertEqual(r['native_import'],'NOT_RUN')
            b.write_text('amount,name,id\n7,Private,3\n3,Private,2\n1.00,Private,1\n')
            self.assertTrue(compare_csv(a,b,['id'])['declared_table_equivalence'])
    def test_bad_csv(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a.csv',Path(d)/'b.csv';a.write_text('id,name\n1,x\n')
            for text in ('id,name\n1,x\n1,y\n','id,name\n,x\n','id,name\n1\n','id,other\n1,x\n','id,id\n1,x\n'):
                b.write_text(text)
                with self.subTest(text=text),self.assertRaises(Blocked):compare_csv(a,b,['id'])
    def make_config(self,d):
        p=Path(d)/'config.json';p.write_text(json.dumps({'schema_version':1,'live_reads_enabled':False,'clients':{'example':{'ads_customer_id':'1234567890'}}}));return p
    def make_db(self,p,rows):
        with closing(sqlite3.connect(p)) as con, con:
            con.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, utc TEXT NOT NULL, plan_sha256 TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL)')
            con.executemany('INSERT INTO events(utc,plan_sha256,operation,status) VALUES(?,?,?,?)',rows)
    def test_health_stop_and_audit(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=self.make_config(d);self.assertEqual(runtime_health(cfg)['audit_integrity'],'NOT_PRESENT')
            (cfg.parent/CANCEL).touch();db=cfg.parent/'audit.sqlite3';t=datetime.now(timezone.utc).isoformat();h='a'*64
            self.make_db(db,[(t,h,'ads.summary','READ_STARTED'),(t,h,'ads.summary','READ_RETURNED'),(t,h,'ads.summary','READ_STARTED'),(t,'b'*64,'ads.summary','READ_FAILED')])
            original=db.read_bytes();r=runtime_health(cfg);self.assertTrue(r['stop_file_present']);self.assertFalse(r['real_transport_released']);self.assertEqual(r['unpaired_started_events'],1);self.assertEqual(r['unpaired_terminal_events'],1);self.assertEqual(r['scheduler'],'NOT_CONFIGURED');self.assertNotIn(h,json.dumps(r));self.assertEqual(db.read_bytes(),original)
            (cfg.parent/'audit.sqlite3-wal').touch()
            with self.assertRaisesRegex(Blocked,'AUDIT_DATABASE_NOT_QUIESCENT'):runtime_health(cfg)
    def test_bad_audit(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=self.make_config(d);db=cfg.parent/'audit.sqlite3';t=datetime.now(timezone.utc).isoformat()
            self.make_db(db,[(t,'a'*64,'unknown','READ_STARTED')]);
            with self.assertRaisesRegex(Blocked,'AUDIT_RECORD_INVALID'):runtime_health(cfg)
    def test_cli_no_network(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=self.make_config(d)
            with patch('marketing_engine.transport._send_verified') as send,redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(['runtime-health','--config',str(cfg)]),0);self.assertEqual(json.loads(out.getvalue())['provider_access'],'NOT_RUN');send.assert_not_called()
