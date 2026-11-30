from contextlib import closing, redirect_stdout
from datetime import datetime, timezone, timedelta
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import core, transport, provider_validation, watchdog
from marketing_engine.cli import main


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'config.json'
        self.cfg = {'schema_version': 1, 'live_reads_enabled': False,
                    'clients': {'synthetic_private': {'ads_customer_id': '1234567890'}}}
        self.config.write_text(json.dumps(self.cfg))
        self.marker = self.root / core.CANCEL
        self.marker.touch()
        self.db = self.root / 'audit.sqlite3'

    def run_cli(self):
        with redirect_stdout(io.StringIO()) as out:
            code = main(['watchdog-check', '--config', str(self.config)])
        return code, json.loads(out.getvalue())

    def write_audit(self, rows):
        stamp = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute('CREATE TABLE events (id INTEGER PRIMARY KEY, utc TEXT NOT NULL, plan_sha256 TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL)')
            con.executemany('INSERT INTO events(utc,plan_sha256,operation,status) VALUES(?,?,?,?)',
                            [(stamp, h, 'ads.summary', status) for h, status in rows])

    def test_disabled_profile_readonly_no_audit_not_heartbeat(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        with patch.object(transport, '_http_json') as send, patch.object(transport, 'get_credential') as cred:
            code, r = self.run_cli()
        self.assertEqual(code, 0)
        self.assertTrue(r['watchdog_pass'])
        self.assertEqual(r['audit']['state'], 'NO_AUDIT_DATABASE')
        self.assertEqual(r['heartbeat'], 'NOT_VERIFIED')
        self.assertEqual(r['scheduler'], 'NOT_CONFIGURED')
        self.assertEqual(r['production'], 'BLOCKED')
        self.assertFalse(r['live_write_allowed'])
        self.assertEqual(r['provider_access'], 'NOT_RUN')
        self.assertNotIn('1234567890', json.dumps(r))
        self.assertNotIn('synthetic_private', json.dumps(r))
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})
        send.assert_not_called(); cred.assert_not_called()

    def test_missing_or_unsafe_stop_marker_blocks(self):
        self.marker.unlink()
        code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn('STOP_MARKER_MISSING', r['issues'])
        self.marker.mkdir()
        code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn('STOP_MARKER_UNSAFE_ENTRY', r['issues'])
        self.assertTrue(self.marker.is_dir())

    def test_marker_unavailable_and_changed_observations(self):
        with patch.object(watchdog, '_stop_marker', return_value='UNAVAILABLE'):
            self.assertIn('STOP_MARKER_UNAVAILABLE', watchdog.check(self.config)['issues'])
        with patch.object(watchdog, '_stop_marker', side_effect=['REGULAR_FILE_OBSERVED', 'MISSING']):
            self.assertIn('STOP_MARKER_OBSERVATION_CHANGED', watchdog.check(self.config)['issues'])

    def test_both_runtime_flags_and_config_drift(self):
        self.cfg['live_reads_enabled'] = True
        self.config.write_text(json.dumps(self.cfg))
        with patch.object(transport, 'REAL_TRANSPORT_RELEASED', True), patch.object(provider_validation, 'VALIDATION_TRANSPORT_RELEASED', True):
            code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(set(r['issues']), {'READ_TRANSPORT_NOT_DISABLED', 'VALIDATION_TRANSPORT_NOT_DISABLED', 'CONFIG_LIVE_READS_NOT_DISABLED'})
        self.assertTrue(self.marker.exists())
        self.assertTrue(json.loads(self.config.read_text())['live_reads_enabled'])

    def test_audit_unpaired_or_failures_need_reconciliation(self):
        self.write_audit([('a'*64, 'READ_STARTED'), ('b'*64, 'READ_FAILED')])
        before = self.db.read_bytes()
        code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(set(r['issues']), {'AUDIT_RECONCILIATION_REQUIRED', 'AUDIT_RECORDED_FAILURES'})
        self.assertEqual(r['audit']['unpaired_started'], 1)
        self.assertEqual(r['audit']['unpaired_terminal'], 1)
        self.assertEqual(before, self.db.read_bytes())
        self.assertNotIn('a'*64, json.dumps(r))

    def test_old_paired_events_do_not_prove_or_fail_heartbeat(self):
        self.write_audit([('a'*64, 'READ_STARTED'), ('a'*64, 'READ_RETURNED')])
        code, r = self.run_cli()
        self.assertEqual(code, 0)
        self.assertGreater(r['audit']['event_age_seconds'], 86400)
        self.assertEqual(r['heartbeat'], 'NOT_VERIFIED')
        self.assertEqual(r['audit']['state'], 'LOCAL_UNAUTHENTICATED_SNAPSHOT')

    def test_corrupt_or_busy_audit_and_config_fail_closed(self):
        self.db.write_bytes(b'private invalid content')
        code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn('LOCAL_CONFIG_OR_AUDIT_UNAVAILABLE', r['issues'])
        self.assertNotIn('private invalid content', json.dumps(r))
        self.db.unlink()
        self.write_audit([])
        self.db.with_name('audit.sqlite3-wal').touch()
        self.assertEqual(self.run_cli()[0], 2)
        self.config.unlink()
        code, r = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIsNone(r['config_live_reads_disabled'])
        self.assertTrue(self.marker.exists())

    def test_capabilities_advertises_readonly_check(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['capabilities']), 0)
        self.assertIn('watchdog-check', json.loads(out.getvalue())['offline_tools'])
