"""All campaign creation intents use the existing approval and replay contract."""
import base64
import copy
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ads_campaign_approval as shared, ads_search_approval as search
from marketing_engine import approval_bridge as approval, replay_guard, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, BASE, PARAMS, CUSTOMER, BUDGET
from test_ads_retail_candidate import CFG as RETAIL_CFG, MERCHANT, SHOPPING, PMAX as RETAIL
from test_ads_visual_candidate import DISPLAY, DEMAND
from test_ads_app_pmax_candidate import APP, PMAX

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CASES = [(CFG, PARAMS, None), (RETAIL_CFG, SHOPPING, MERCHANT),
         (RETAIL_CFG, RETAIL, MERCHANT), (CFG, DISPLAY, None),
         (CFG, DEMAND, None), (CFG, APP, None), (CFG, PMAX, None)]


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def envelope(cfg, params, merchant, baseline=BASE):
    p = shared.payload(cfg, "example", params, baseline, merchant=merchant)
    return {**{key: p[key] for key in approval.FIELDS}, "schema_version": "1.0",
            "approval_id": "fixture_campaign_approval", "actor_id": "fixture_actor",
            "issuer_key_id": "fixture_issuer", "approver_role": "fixture_budget_owner",
            "nonce": "a" * 32, "issued_at": NOW.isoformat(),
            "expires_at": (NOW + timedelta(minutes=15)).isoformat(),
            "payload_sha256": hashlib.sha256(canonical(p)).hexdigest()}


class SharedCampaignContextTests(unittest.TestCase):
    def test_all_types_bound_and_search_unchanged(self):
        digests = set()
        for cfg, params, merchant in CASES:
            p = shared.payload(cfg, "example", params, BASE, merchant=merchant)
            self.assertEqual(p["action_type"], "CREATE_PAUSED")
            self.assertEqual(p["target_resource_id"], BUDGET)
            self.assertEqual(p["ads_customer_id"], CUSTOMER)
            self.assertEqual(p["operation_environment"], "TEST")
            self.assertFalse(p["request"]["body"]["validateOnly"])
            self.assertFalse(p["request"]["body"]["partialFailure"])
            digests.add(approval._digest(p))
            if "action" in params:
                self.assertEqual(p, search.payload(cfg, "example", params, BASE))
            else:
                self.assertEqual(p["campaign_type"], params["campaign_type"])
                self.assertEqual(p["intent_kind"], "CAMPAIGN_BUNDLE_V1")
        self.assertEqual(len(digests), len(CASES))

    def test_unknown_types_extra_inputs_and_budget_ceiling_block(self):
        for cfg, params, merchant in CASES:
            base = copy.deepcopy(BASE)
            base["max_monthly_budget_micros"] = 10**15 + 1
            with self.subTest(params=params.get("campaign_type")), self.assertRaises(Blocked):
                shared.payload(cfg, "example", params, base, merchant=merchant)
        for params, merchant in [(dict(DISPLAY, validateOnly=False), None),
                                 (dict(PMAX, campaign_type="VIDEO"), None),
                                 (DISPLAY, MERCHANT), (SHOPPING, None),
                                 (dict(SHOPPING, action="CREATE_PAUSED_SEARCH"), MERCHANT)]:
            with self.assertRaises(Blocked):
                shared.payload(RETAIL_CFG, "example", params, BASE, merchant=merchant)

    def test_create_only_and_paused_defense(self):
        p, counts = shared.visual.build(CFG, "example", DISPLAY, BASE)
        edits = [
            lambda b: b.update(validateOnly=False),
            lambda b: b.update(partialFailure=True),
            lambda b: b["mutateOperations"][0]["campaignOperation"]["create"].update(status="ENABLED"),
            lambda b: b["mutateOperations"][0]["campaignOperation"]["create"].update(campaignBudget="other"),
            lambda b: b["mutateOperations"][1]["adGroupOperation"]["create"].update(status="ENABLED"),
            lambda b: b["mutateOperations"].append({"campaignBudgetOperation": {"create": {}}}),
            lambda b: b["mutateOperations"].append({"campaignOperation": {"remove": "other"}}),
            lambda b: b["mutateOperations"].append(copy.deepcopy(b["mutateOperations"][0])),
        ]
        for edit in edits:
            b = copy.deepcopy(p.body)
            edit(b)
            with patch.object(shared.visual, "build", return_value=(replace(p, body=b), counts)):
                with self.assertRaises(Blocked):
                    shared.payload(CFG, "example", DISPLAY, BASE)
        with patch.object(shared.visual, "build", return_value=(replace(p, url="https://example.org/"), counts)):
            with self.assertRaises(Blocked):
                shared.payload(CFG, "example", DISPLAY, BASE)

    def test_missing_crypto_fails_closed(self):
        e = dict(envelope(CFG, DISPLAY, None), signature_b64=base64.b64encode(bytes(64)).decode())
        with patch.dict("sys.modules", {"cryptography.exceptions": None}):
            with self.assertRaisesRegex(Blocked, "CRYPTO_UNAVAILABLE"):
                shared.review(CFG, "example", DISPLAY, BASE, e,
                              trusted_public_keys={"fixture_issuer": bytes(32)},
                              authenticated_actor_id="fixture_actor",
                              expected_approver_role="fixture_budget_owner", now=NOW)


@unittest.skipUnless(Ed25519PrivateKey is not None, "Optional cryptography unavailable")
class SharedCampaignSignatureTests(unittest.TestCase):
    def setUp(self):
        key = Ed25519PrivateKey.generate()
        self.sign = lambda e: dict(e, signature_b64=base64.b64encode(key.sign(canonical(e))).decode())
        self.trust = {"trusted_public_keys": {"fixture_issuer": key.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw)}, "authenticated_actor_id": "fixture_actor",
            "expected_approver_role": "fixture_budget_owner", "now": NOW}

    def test_all_supported_campaign_signatures_and_ios(self):
        ios = copy.deepcopy(APP)
        ios["app"].update(store="APPLE_APP_STORE", app_id="123456789")
        ios["download_conversion"].update(store="APPLE_APP_STORE", app_id="123456789")
        for cfg, params, merchant in CASES + [(CFG, ios, None)]:
            with self.subTest(kind=params.get("campaign_type")):
                e = self.sign(envelope(cfg, params, merchant))
                r = shared.review(cfg, "example", params, BASE, e, merchant=merchant, **self.trust)
                self.assertTrue(r["signature_and_context_valid"])
                self.assertFalse(r["live_write_allowed"])
                self.assertFalse(r["external_identity_verified"])
                self.assertEqual(r["mutation_execution"], "NOT_RUN")
                self.assertNotIn(CUSTOMER, json.dumps(r))

    def test_tampering_and_cross_type_signatures_block(self):
        e = self.sign(envelope(CFG, DISPLAY, None))
        for params in (dict(DISPLAY, name="Changed"), DEMAND, PMAX, APP, PARAMS):
            with self.assertRaises(Blocked):
                shared.review(CFG, "example", params, BASE, e, **self.trust)
        changed = copy.deepcopy(DISPLAY)
        # The image declaration changes, but the provider asset reference does not.
        changed["images"]["logo"]["width"] = 256
        changed["images"]["logo"]["height"] = 256
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            shared.review(CFG, "example", changed, BASE, e, **self.trust)
        cfg = copy.deepcopy(CFG)
        cfg["clients"]["example"]["ads_login_customer_id"] = "1111111111"
        base = dict(BASE, login_customer_id="1111111111")
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            shared.review(cfg, "example", DISPLAY, base, e, **self.trust)
        for trust in (dict(self.trust, now=NOW + timedelta(minutes=15)),
                      dict(self.trust, trusted_public_keys={}),
                      dict(self.trust, authenticated_actor_id="another_actor")):
            with self.assertRaises(Blocked):
                shared.review(CFG, "example", DISPLAY, BASE, e, **trust)

    def test_one_replay_ledger_across_builders_no_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sqlite3"
            identity = "f" * 32
            replay_guard.initialize(path, identity)
            first = self.sign(envelope(CFG, PARAMS, None))
            second = self.sign(envelope(RETAIL_CFG, SHOPPING, MERCHANT))
            with patch.object(transport, "_http_json") as send, \
                 patch.object(transport, "get_credential") as credential:
                with self.assertRaises(Blocked):
                    shared.reserve_fixture(path, identity, CFG, "example", PARAMS, BASE,
                        dict(first, signature_b64=base64.b64encode(bytes(64)).decode()), **self.trust)
                r = search.reserve_fixture(path, identity, CFG, "example", PARAMS, BASE,
                                           first, **self.trust)
                self.assertEqual(r["replay_reservation"], "OFFLINE_RECORDED")
                with self.assertRaisesRegex(Blocked, "ALREADY_RESERVED"):
                    shared.reserve_fixture(path, identity, RETAIL_CFG, "example", SHOPPING,
                                           BASE, second, merchant=MERCHANT, **self.trust)
                unique = envelope(RETAIL_CFG, SHOPPING, MERCHANT)
                unique.update(approval_id="fixture_campaign_unique", nonce="b"*32)
                r = shared.reserve_fixture(path, identity, RETAIL_CFG, "example", SHOPPING,
                    BASE, self.sign(unique), merchant=MERCHANT, **self.trust)
                self.assertEqual(r["replay_reservation"], "OFFLINE_RECORDED")
                self.assertFalse(r["live_write_allowed"])
                send.assert_not_called()
                credential.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)


if __name__ == "__main__":
    unittest.main()
