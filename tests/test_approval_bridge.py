import base64
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import approval_bridge as a, replay_guard, transport, provider_validation
from marketing_engine.core import Blocked

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None

CFG = {'schema_version': 1, 'live_reads_enabled': False, 'clients': {'example': {
    'ads_customer_id': '1234567890', 'ads_login_customer_id': '9876543210'}}}
PARAMS = {'budget_id': '123', 'name': 'Synthetic caf\u00e9', 'nonpolitical': True}
BASE = {'ads_customer_id': '1234567890', 'target_resource_id': 'customers/1234567890/campaignBudgets/123',
        'amount_micros': 1000000, 'max_daily_budget_micros': 1000000,
        'max_monthly_budget_micros': 31000000, 'currency': 'EUR', 'operation_environment': 'TEST'}
NOW = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)


def canonical(value):
    # Independently encode the existing operator's UTF-8 signing contract.
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def unsigned():
    p = a.payload(CFG, 'example', PARAMS, BASE)
    return {**BASE, 'action_type': 'CREATE_PAUSED', 'schema_version': '1.0',
            'approval_id': 'synthetic_approval_123', 'actor_id': 'fixture_actor',
            'issuer_key_id': 'fixture_issuer', 'approver_role': 'fixture_budget_owner',
            'payload_sha256': hashlib.sha256(canonical(p)).hexdigest(),
            'nonce': 'a'*32, 'issued_at': NOW.isoformat(),
            'expires_at': (NOW + timedelta(minutes=15)).isoformat()}


class ApprovalContextTests(unittest.TestCase):
    def test_payload_binds_exact_request_and_utf8_digest(self):
        p = a.payload(CFG, 'example', PARAMS, BASE)
        self.assertEqual(p['request']['body']['operations'][0]['create']['status'], 'PAUSED')
        self.assertIs(p['request']['body']['validateOnly'], False)
        self.assertEqual(p['request']['login_customer_id'], '9876543210')
        self.assertEqual(a._digest(p), hashlib.sha256(canonical(p)).hexdigest())
        cfg = copy.deepcopy(CFG); cfg['clients']['example']['ads_login_customer_id'] = '1111111111'
        self.assertNotEqual(a._digest(a.payload(cfg, 'example', PARAMS, BASE)), a._digest(p))

    def test_baseline_scope_budgets_and_types(self):
        for k, value in [('operation_environment', 'PRODUCTION'), ('target_resource_id', 'customers/1234567890/campaignBudgets/999'),
                         ('ads_customer_id', '1111111111'), ('amount_micros', True), ('amount_micros', 0),
                         ('amount_micros', 1000001), ('max_monthly_budget_micros', 1000000), ('currency', 'eur')]:
            with self.subTest(k=k, value=value), self.assertRaises(Blocked):
                a.payload(CFG, 'example', PARAMS, dict(BASE, **{k: value}))
        with self.assertRaises(Blocked): a._canonical({'float': 1.0})

    def test_missing_crypto_fails_closed(self):
        approval = dict(unsigned(), signature_b64=base64.b64encode(b'\x00'*64).decode())
        with patch.dict('sys.modules', {'cryptography.exceptions': None}):
            with self.assertRaisesRegex(Blocked, 'APPROVAL_CRYPTO_UNAVAILABLE'):
                a.review(CFG, 'example', PARAMS, BASE, approval,
                         trusted_public_keys={'fixture_issuer': b'\x00'*32}, authenticated_actor_id='fixture_actor',
                         expected_approver_role='fixture_budget_owner', now=NOW)


@unittest.skipUnless(Ed25519PrivateKey is not None, 'Optional cryptography dependency unavailable')
class ApprovalSignatureTests(unittest.TestCase):
    def setUp(self):
        # Ephemeral fixture-only private key; no key or signed envelope is persisted.
        self.key = Ed25519PrivateKey.generate()
        self.trust = {'trusted_public_keys': {'fixture_issuer': self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)},
                      'authenticated_actor_id': 'fixture_actor', 'expected_approver_role': 'fixture_budget_owner', 'now': NOW}

    def sign(self, envelope):
        return dict(envelope, signature_b64=base64.b64encode(self.key.sign(canonical(envelope))).decode())

    def review(self, approval, *, params=PARAMS, baseline=BASE, **kwargs):
        return a.review(CFG, 'example', params, baseline, approval, **dict(self.trust, **kwargs))

    def test_real_signature_redacted_review(self):
        result = self.review(self.sign(unsigned()))
        self.assertEqual(result['status'], 'SIGNED_INTENT_CHECK_ONLY')
        self.assertTrue(result['signature_and_context_valid'])
        self.assertFalse(result['external_identity_verified']); self.assertFalse(result['live_write_allowed'])
        for value in ('fixture_actor', '1234567890', 'Synthetic'):
            self.assertNotIn(value, json.dumps(result))

    def test_tamper_and_context_binding(self):
        approval = self.sign(unsigned())
        for k, value in [('signature_b64', base64.b64encode(b'\x00'*64).decode()),
                         ('nonce', 'b'*32), ('action_type', 'ACTIVATE'), ('amount_micros', True)]:
            with self.subTest(k=k), self.assertRaises(Blocked): self.review(dict(approval, **{k: value}))
        with self.assertRaisesRegex(Blocked, 'PAYLOAD_MISMATCH'):
            self.review(approval, params=dict(PARAMS, name='Changed'))
        with self.assertRaisesRegex(Blocked, 'UNTRUSTED_ISSUER'):
            self.review(approval, trusted_public_keys={})
        for k, value in [('authenticated_actor_id', 'other_actor'), ('expected_approver_role', 'other_role')]:
            with self.assertRaisesRegex(Blocked, 'ACTOR_OR_ROLE_MISMATCH'): self.review(approval, **{k: value})

    def test_time_expiry_and_ttl(self):
        approval = self.sign(unsigned())
        for now in (NOW - timedelta(seconds=1), NOW + timedelta(minutes=15), NOW.replace(tzinfo=None)):
            with self.assertRaises(Blocked): self.review(approval, now=now)
        with self.assertRaisesRegex(Blocked, 'TTL'):
            self.review(self.sign(dict(unsigned(), expires_at=(NOW+timedelta(minutes=31)).isoformat())))

    def test_signature_before_atomic_reservation_no_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'fixture.sqlite3'; ledger = 'f'*32
            replay_guard.initialize(path, ledger)
            approval = self.sign(unsigned())
            with patch.object(transport, '_http_json') as network, patch.object(transport, 'get_credential') as creds:
                with self.assertRaises(Blocked):
                    a.reserve_fixture(path, ledger, CFG, 'example', PARAMS, BASE,
                                      dict(approval, signature_b64=base64.b64encode(b'\x00'*64).decode()), **self.trust)
                result = a.reserve_fixture(path, ledger, CFG, 'example', PARAMS, BASE, approval, **self.trust)
                self.assertEqual(result['status'], 'OFFLINE_SIGNED_FIXTURE_RESERVED')
                self.assertFalse(result['live_write_allowed']); self.assertEqual(result['mutation_execution'], 'NOT_RUN')
                with self.assertRaisesRegex(Blocked, 'ALREADY_RESERVED'):
                    a.reserve_fixture(path, ledger, CFG, 'example', PARAMS, BASE, approval, **self.trust)
                network.assert_not_called(); creds.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED); self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)
