import concurrent.futures
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
from marketing_engine import replay_guard as r
from marketing_engine.core import Blocked

LEDGER = 'a' * 32
APPROVAL = 'synthetic_approval_1'
NONCE = 'b' * 32
PAYLOAD = 'c' * 64


class ReplayGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'replay.sqlite3'
        self.assertFalse(r.initialize(self.path, LEDGER)['live_write_allowed'])

    def test_persistent_reservation_and_reconciliation_only(self):
        self.assertEqual(r.inspect(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)['status'], 'NO_RESERVATION_NO_AUTHORITY')
        result = r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
        self.assertEqual(result['status'], 'OFFLINE_RESERVATION_RECORDED')
        self.assertFalse(result['live_write_allowed'])
        self.assertEqual(r.inspect(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)['status'], 'RESERVED_RECONCILIATION_REQUIRED')
        self.assertNotIn(APPROVAL, self.path.read_bytes().decode('latin1'))
        with self.assertRaisesRegex(Blocked, 'ALREADY_RESERVED'):
            r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)

    def test_both_keys_independently_unique(self):
        r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
        for approval, nonce in ((APPROVAL, 'd'*32), ('another_approval', NONCE)):
            with self.assertRaisesRegex(Blocked, 'ALREADY_RESERVED'):
                r.reserve(self.path, LEDGER, approval, nonce, PAYLOAD)
            with self.assertRaisesRegex(Blocked, 'BINDING_MISMATCH'):
                r.inspect(self.path, LEDGER, approval, nonce, PAYLOAD)
        with self.assertRaisesRegex(Blocked, 'BINDING_MISMATCH'):
            r.inspect(self.path, LEDGER, APPROVAL, NONCE, 'e'*64)

    def test_concurrent_reservation_exactly_one_wins(self):
        def try_reserve(_):
            try:
                return r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)['status']
            except Blocked as exc:
                return str(exc)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(try_reserve, range(16)))
        self.assertEqual(results.count('OFFLINE_RESERVATION_RECORDED'), 1)
        self.assertEqual(results.count('REPLAY_ALREADY_RESERVED_RECONCILE'), 15)

    def test_reopen_from_separate_process(self):
        code = ('import sys; from marketing_engine import replay_guard as r; '
                'print(r.reserve(*sys.argv[1:])["status"])')
        result = subprocess.run([sys.executable, '-c', code, str(self.path), LEDGER,
                                 APPROVAL, NONCE, PAYLOAD], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), 'OFFLINE_RESERVATION_RECORDED')
        self.assertEqual(r.inspect(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)['status'],
                         'RESERVED_RECONCILIATION_REQUIRED')
        with self.assertRaisesRegex(Blocked, 'ALREADY_RESERVED'):
            r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)

    def test_create_only_missing_and_wrong_identity(self):
        with self.assertRaises(Blocked): r.initialize(self.path, LEDGER)
        with self.assertRaisesRegex(Blocked, 'IDENTITY_MISMATCH'):
            r.reserve(self.path, '0'*32, APPROVAL, NONCE, PAYLOAD)
        self.path.unlink()
        with self.assertRaises(Blocked): r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
        self.assertFalse(self.path.exists())

    def test_schema_tampering_fails_closed(self):
        with closing(sqlite3.connect(self.path)) as con:
            con.execute('CREATE TABLE sqliteXunexpected (x TEXT)')
            con.commit()
        with self.assertRaisesRegex(Blocked, 'SCHEMA_MISMATCH'):
            r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)

    def test_invalid_tokens_and_busy_database(self):
        for args in ((True,NONCE,PAYLOAD),(APPROVAL,'G'*32,PAYLOAD),(APPROVAL,NONCE,'C'*64)):
            with self.assertRaisesRegex(Blocked,'INVALID_IDENTIFIER'):
                r.reserve(self.path, LEDGER, *args)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as con:
            con.execute('BEGIN IMMEDIATE')
            with self.assertRaisesRegex(Blocked, 'UNAVAILABLE_OR_UNCERTAIN'):
                r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
            con.rollback()
        self.assertEqual(r.inspect(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)['status'], 'NO_RESERVATION_NO_AUTHORITY')

    def test_no_release_on_uncertain_commit(self):
        original = r._file
        calls = [0]
        def changed(path):
            calls[0] += 1
            result = original(path)
            return (result[0], result[1]+1) if calls[0] == 4 else result
        with patch.object(r,'_file',side_effect=changed):
            with self.assertRaisesRegex(Blocked, 'DB_CHANGED'):
                r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
        with self.assertRaisesRegex(Blocked, 'ALREADY_RESERVED'):
            r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)

    def test_unexpected_sidecar_and_no_raw_identifiers_in_result(self):
        wal = self.path.with_name(self.path.name + '-wal')
        wal.write_bytes(b'not a journal')
        with self.assertRaisesRegex(Blocked, 'UNEXPECTED_SIDECAR'):
            r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD)
        wal.unlink()
        result = json.dumps(r.reserve(self.path, LEDGER, APPROVAL, NONCE, PAYLOAD))
        for s in (APPROVAL, NONCE, PAYLOAD, LEDGER): self.assertNotIn(s, result)
