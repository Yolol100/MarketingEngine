from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import core, monitoring as m, transport, provider_validation
from marketing_engine.cli import main

ID = 'a' * 32
SLOT = 2000000
NOW = SLOT * m.INTERVAL_SECONDS + 120


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'clients.json'
        self.config.write_bytes((core.ROOT / 'contracts/example-config.json').read_bytes())
        self.marker = self.root / core.CANCEL
        self.marker.touch()
        self.directory = self.root / 'monitoring'
        self.directory.mkdir(mode=0o700)

    def sample(self, now=NOW):
        with patch.object(m, '_clock', return_value=now):
            return m.sample(self.config, ID)

    def status(self, now=NOW):
        with patch.object(m, '_clock', return_value=now):
            return m.status(self.config, ID)

    def receipt(self, slot=SLOT):
        return self.directory / f'heartbeat-{slot}.json'

    def test_sample_then_completed_slot_observed_no_provider(self):
        with patch.object(transport, '_http_json') as net, patch.object(transport, 'get_credential') as cred:
            s = self.sample()
            r = self.status(NOW + m.INTERVAL_SECONDS)
        self.assertTrue(s['monitor_pass']); self.assertTrue(r['monitor_pass'])
        self.assertEqual(r['previous_slot'], 'OBSERVED')
        self.assertEqual(r['current_slot'], 'PENDING')
        self.assertEqual(r['scheduler'], 'NOT_VERIFIED')
        self.assertEqual(r['alert_delivery'], 'NOT_RUN')
        self.assertFalse(r['live_write_allowed']); self.assertEqual(r['production'], 'BLOCKED')
        self.assertEqual(r['heartbeat_authority'], 'LOCAL_UNAUTHENTICATED_RECEIPTS')
        self.assertTrue(self.marker.exists()); self.assertNotIn(ID, json.dumps(s))
        self.assertEqual(set(self.root.iterdir()), {self.config, self.marker, self.directory})
        net.assert_not_called(); cred.assert_not_called()

    def test_missing_slots_never_green(self):
        self.assertEqual(self.status()['issues'], ['PREVIOUS_SLOT_MISSING'])
        self.sample()
        self.assertEqual(self.status()['issues'], ['PREVIOUS_SLOT_MISSING'])
        self.assertEqual(self.status(NOW + 2*m.INTERVAL_SECONDS)['issues'], ['PREVIOUS_SLOT_MISSING'])

    def test_attention_current_and_previous_is_visible(self):
        self.sample(NOW - m.INTERVAL_SECONDS)
        self.marker.unlink()
        self.assertFalse(self.sample()['monitor_pass'])
        r = self.status()
        self.assertEqual(r['issues'], ['CURRENT_SLOT_ATTENTION', 'CURRENT_WATCHDOG_ATTENTION'])
        self.assertEqual(r['current_watchdog_issues'], ['STOP_MARKER_MISSING'])
        self.assertEqual(self.status(NOW + m.INTERVAL_SECONDS)['issues'], ['PREVIOUS_SLOT_ATTENTION', 'CURRENT_WATCHDOG_ATTENTION'])
        self.assertFalse(self.marker.exists())

    def test_status_detects_drift_even_after_healthy_receipt(self):
        self.sample(NOW - m.INTERVAL_SECONDS)
        self.sample()
        self.marker.unlink()
        r = self.status()
        self.assertEqual(r['issues'], ['CURRENT_WATCHDOG_ATTENTION'])
        self.assertEqual(r['observed_watchdog_issues'], ['STOP_MARKER_MISSING'])

    def test_no_overwrite_or_recovery_retry(self):
        self.sample(); before = self.receipt().read_bytes()
        self.marker.unlink()
        with self.assertRaisesRegex(core.Blocked, 'OUTPUT_EXISTS'):
            self.sample()
        self.assertEqual(self.receipt().read_bytes(), before)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_time_crossing_or_reversal_blocks_without_receipt(self):
        for completed in ((SLOT+1)*m.INTERVAL_SECONDS, NOW-1):
            with patch.object(m, '_clock', side_effect=[NOW, completed]):
                with self.assertRaisesRegex(core.Blocked, 'MONITOR_RECEIPT_INVALID'):
                    m.sample(self.config, ID)
        self.assertFalse(self.receipt().exists())

    def test_tampered_receipt_invalid(self):
        self.sample(); good = json.loads(self.receipt().read_bytes())
        for key, value in [('monitor_id', 'b'*32), ('slot', SLOT-1), ('completed_utc_epoch', NOW+1),
                           ('issues', ['secret data']), ('watchdog_pass', False), ('schema_version', True)]:
            self.receipt().write_text(json.dumps(dict(good, **{key:value})))
            with self.subTest(key=key), self.assertRaisesRegex(core.Blocked, 'MONITOR_RECEIPT_INVALID'):
                self.status()
        self.receipt().write_bytes(b'x'*(m.MAX_RECEIPT+1))
        with self.assertRaisesRegex(core.Blocked, 'MONITOR_RECEIPT_INVALID'):
            self.status()

    def test_wrong_scope_and_no_implicit_directory_creation(self):
        cfg = json.loads(self.config.read_bytes()); cfg['clients']['example']['ga4_property_id'] = '1'
        self.config.write_text(json.dumps(cfg))
        with self.assertRaisesRegex(core.Blocked, 'MONITOR_SYNTHETIC_PROFILE_REQUIRED'):
            self.sample()
        self.config.write_bytes((core.ROOT / 'contracts/example-config.json').read_bytes())
        self.directory.rmdir()
        with self.assertRaises(core.Blocked): self.sample()
        self.assertFalse(self.directory.exists())
        with self.assertRaisesRegex(core.Blocked, 'MONITOR_ID_REQUIRED'):
            m.sample(self.config, 'invalid')

    def test_private_directory_permission_policy(self):
        if os.name == 'posix':
            self.directory.chmod(0o755)
            with self.assertRaisesRegex(core.Blocked, 'MONITOR_PRIVATE_DIRECTORY_REQUIRED'):
                self.sample()
        else:
            self.assertTrue(self.sample()['monitor_pass'])
            self.assertEqual(self.status()['heartbeat_authority'], 'LOCAL_UNAUTHENTICATED_RECEIPTS')

    def test_cli_attention_exit_and_capabilities(self):
        with patch.object(m, '_clock', return_value=NOW), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['monitor-status','--config',str(self.config),'--monitor-id',ID]), 2)
        self.assertEqual(json.loads(out.getvalue())['issues'], ['PREVIOUS_SLOT_MISSING'])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['capabilities']), 0)
        self.assertTrue({'monitor-sample','monitor-status'} <= set(json.loads(out.getvalue())['offline_tools']))

    def test_unsafe_hardlink_receipt_blocked(self):
        self.sample()
        another = self.root/'other.json'
        os.link(self.receipt(), another)
        with self.assertRaises(core.Blocked): self.status()
        self.assertEqual(self.receipt().read_bytes(), another.read_bytes())
