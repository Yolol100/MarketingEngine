"""Synthetic Search intent signatures and replay checks, never provider writes."""
import base64
import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ads_search_approval as signed, approval_bridge as old
from marketing_engine import replay_guard, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, BASE, PARAMS, BUDGET, CAMPAIGN, existing

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def envelope(params, baseline):
    p = signed.payload(CFG, "example", params, baseline)
    return {**{key: p[key] for key in old.FIELDS}, "schema_version": "1.0",
            "approval_id": "fixture_search_approval", "actor_id": "fixture_actor",
            "issuer_key_id": "fixture_issuer", "approver_role": "fixture_budget_owner",
            "nonce": "a" * 32, "issued_at": NOW.isoformat(),
            "expires_at": (NOW + timedelta(minutes=15)).isoformat(),
            "payload_sha256": hashlib.sha256(canonical(p)).hexdigest()}


class SearchApprovalContextTests(unittest.TestCase):
    def test_exact_payload_for_three_supported_actions(self):
        for params, baseline, action, target in [
            (PARAMS, BASE, "CREATE_PAUSED", BUDGET),
            ({"action": "PAUSE"}, existing("ENABLED"), "PAUSE", CAMPAIGN),
            ({"action": "ENABLE_REVIEW"}, existing(), "ACTIVATE", CAMPAIGN),
        ]:
            with self.subTest(action=action):
                p = signed.payload(CFG, "example", params, baseline)
                self.assertEqual(p["action_type"], action)
                self.assertEqual(p["target_resource_id"], target)
                self.assertEqual(p["operation_environment"], "TEST")
                self.assertFalse(p["request"]["body"]["validateOnly"])
                self.assertFalse(p["request"]["body"]["partialFailure"])
                self.assertEqual(p["intent_kind"], "SEARCH_BUNDLE_LIFECYCLE_V1")
                self.assertEqual(old._digest(p), hashlib.sha256(canonical(p)).hexdigest())

    def test_unsupported_actions_and_contract_budget_limit_block(self):
        for params in ({"action": "RENAME_PAUSED", "name": "Changed"},
                       {"action": "REMOVE_PAUSED_REVIEW"}):
            with self.subTest(params=params), self.assertRaisesRegex(Blocked, "ACTION_NOT_IN_V1"):
                signed.payload(CFG, "example", params, existing())
        baseline = copy.deepcopy(BASE)
        baseline["max_monthly_budget_micros"] = 10**15 + 1
        with self.assertRaisesRegex(Blocked, "BUDGET_SCHEMA_LIMIT"):
            signed.payload(CFG, "example", PARAMS, baseline)
        with self.assertRaises(Blocked):
            signed.payload(CFG, "example", PARAMS, dict(BASE, environment="PRODUCTION"))

    def test_missing_crypto_fails_closed(self):
        approval = dict(envelope(PARAMS, BASE), signature_b64=base64.b64encode(bytes(64)).decode())
        with patch.dict("sys.modules", {"cryptography.exceptions": None}):
            with self.assertRaisesRegex(Blocked, "CRYPTO_UNAVAILABLE"):
                signed.review(CFG, "example", PARAMS, BASE, approval,
                              trusted_public_keys={"fixture_issuer": bytes(32)},
                              authenticated_actor_id="fixture_actor",
                              expected_approver_role="fixture_budget_owner", now=NOW)


@unittest.skipUnless(Ed25519PrivateKey is not None, "Optional cryptography unavailable")
class SearchApprovalSignatureTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.trust = {"trusted_public_keys": {"fixture_issuer": self.key.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw)}, "authenticated_actor_id": "fixture_actor",
            "expected_approver_role": "fixture_budget_owner", "now": NOW}

    def sign(self, data):
        return dict(data, signature_b64=base64.b64encode(self.key.sign(canonical(data))).decode())

    def test_signature_all_supported_actions(self):
        for params, baseline in [(PARAMS, BASE), ({"action": "PAUSE"}, existing("ENABLED")),
                                 ({"action": "ENABLE_REVIEW"}, existing())]:
            approval = self.sign(envelope(params, baseline))
            r = signed.review(CFG, "example", params, baseline, approval, **self.trust)
            self.assertTrue(r["signature_and_context_valid"])
            self.assertFalse(r["external_identity_verified"])
            self.assertFalse(r["live_write_allowed"])
            self.assertEqual(r["production"], "BLOCKED")
            self.assertEqual(r["provider_readback"], "NOT_RUN")

    def test_tamper_cross_action_and_expiry(self):
        approval = self.sign(envelope(PARAMS, BASE))
        changed = copy.deepcopy(PARAMS)
        changed["ad_groups"][0]["headlines"][0] = "Changed"
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            signed.review(CFG, "example", changed, BASE, approval, **self.trust)
        base = copy.deepcopy(BASE)
        base["max_monthly_budget_micros"] += 1
        with self.assertRaises(Blocked):
            signed.review(CFG, "example", PARAMS, base, approval, **self.trust)
        with self.assertRaises(Blocked):
            signed.review(CFG, "example", {"action": "ENABLE_REVIEW"}, existing(), approval, **self.trust)
        for changes in ({"signature_b64": base64.b64encode(bytes(64)).decode()},
                        {"action_type": "ACTIVATE"}, {"amount_micros": True},
                        {"nonce": "b" * 32}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                signed.review(CFG, "example", PARAMS, BASE, dict(approval, **changes), **self.trust)
        for changes in ({"now": NOW + timedelta(minutes=15)}, {"trusted_public_keys": {}},
                        {"authenticated_actor_id": "other_actor"},
                        {"expected_approver_role": "other_role"}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                signed.review(CFG, "example", PARAMS, BASE, approval, **dict(self.trust, **changes))

    def test_legacy_payload_not_interchangeable(self):
        params = {"budget_id": "123", "name": PARAMS["name"], "nonpolitical": True}
        base = {key: envelope(PARAMS, BASE)[key] for key in old.FIELDS if key != "action_type"}
        legacy_payload = old.payload(CFG, "example", params, base)
        e = envelope(PARAMS, BASE)
        e["payload_sha256"] = old._digest(legacy_payload)
        legacy_approval = self.sign(e)
        self.assertTrue(old.review(CFG, "example", params, base, legacy_approval,
                                   **self.trust)["signature_and_context_valid"])
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            signed.review(CFG, "example", PARAMS, BASE, legacy_approval, **self.trust)

    def test_signature_before_reservation_and_cross_action_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sqlite3"
            identity = "f" * 32
            replay_guard.initialize(path, identity)
            approval = self.sign(envelope(PARAMS, BASE))
            with patch.object(transport, "_http_json") as network, \
                 patch.object(transport, "get_credential") as credential:
                with self.assertRaises(Blocked):
                    signed.reserve_fixture(path, identity, CFG, "example", PARAMS, BASE,
                        dict(approval, signature_b64=base64.b64encode(bytes(64)).decode()), **self.trust)
                result = signed.reserve_fixture(path, identity, CFG, "example", PARAMS, BASE,
                                                approval, **self.trust)
                self.assertEqual(result["replay_reservation"], "OFFLINE_RECORDED")
                self.assertFalse(result["live_write_allowed"])
                with self.assertRaisesRegex(Blocked, "ALREADY_RESERVED"):
                    signed.reserve_fixture(path, identity, CFG, "example", PARAMS, BASE,
                                            approval, **self.trust)
                pause = {"action": "PAUSE"}
                enabled = existing("ENABLED")
                # Even a different valid payload cannot reuse the consumed
                # approval ID or nonce.
                approval2 = self.sign(envelope(pause, enabled))
                with self.assertRaisesRegex(Blocked, "ALREADY_RESERVED"):
                    signed.reserve_fixture(path, identity, CFG, "example", pause, enabled,
                                            approval2, **self.trust)
                network.assert_not_called()
                credential.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)


if __name__ == "__main__":
    unittest.main()
