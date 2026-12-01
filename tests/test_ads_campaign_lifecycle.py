"""Synthetic lifecycle coverage; no credentials, provider calls or production writes."""
import base64
import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ads_campaign_lifecycle as life, ads_campaign_approval as shared
from marketing_engine import approval_bridge as approval, replay_guard, transport, provider_validation
from marketing_engine import ads_search_candidate as search
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, BASE, CUSTOMER, LOGIN, BUDGET, CAMPAIGN, existing

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def baseline(kind, status):
    b = existing(status)
    b["campaign"]["channel"] = life.CHANNELS[kind]
    return b


def params(kind, action):
    p = {"action": action, "campaign_type": kind, "observation": {
        "observed_campaign_type": kind, "experiment_type": "BASE",
        "has_active_experiment": False, "dependent_campaign_count": 0,
        "snapshot_sha256": "a" * 64}}
    if action == "CAMPAIGN_RESUME_REVIEW":
        p["readiness"] = {**{key: True for key in life.READINESS_FLAGS},
                          "enabled_child_groups": 1, "eligible_creatives": 1,
                          "qa_manifest_sha256": "b" * 64}
    elif action == "CAMPAIGN_RENAME_REVIEW":
        p.update(name="Renamed synthetic", budget_name_sync_acknowledged=True)
    elif action == "CAMPAIGN_REMOVE_REVIEW":
        p["impact"] = {"dependencies_reviewed": True,
                       "nonshared_budget_removal_acknowledged": True,
                       "irreversible_removal_acknowledged": True,
                       "backup_manifest_sha256": "c" * 64}
    return p


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def envelope(p, b):
    payload = shared.payload(CFG, "example", p, b)
    return {**{key: payload[key] for key in approval.FIELDS},
            "schema_version": "1.0", "approval_id": "fixture_lifecycle_approval",
            "actor_id": "fixture_actor", "issuer_key_id": "fixture_issuer",
            "approver_role": "fixture_budget_owner", "nonce": "a" * 32,
            "issued_at": NOW.isoformat(),
            "expires_at": (NOW + timedelta(minutes=15)).isoformat(),
            "payload_sha256": hashlib.sha256(canonical(payload)).hexdigest()}


class CampaignLifecycleTests(unittest.TestCase):
    def test_four_actions_for_seven_variants(self):
        cases = [
            ("CAMPAIGN_PAUSE", "ENABLED",
             {"update": {"resourceName": CAMPAIGN, "status": "PAUSED"}, "updateMask": "status"}),
            ("CAMPAIGN_RESUME_REVIEW", "PAUSED",
             {"update": {"resourceName": CAMPAIGN, "status": "ENABLED"}, "updateMask": "status"}),
            ("CAMPAIGN_RENAME_REVIEW", "PAUSED",
             {"update": {"resourceName": CAMPAIGN, "name": "Renamed synthetic"}, "updateMask": "name"}),
            ("CAMPAIGN_REMOVE_REVIEW", "PAUSED", {"remove": CAMPAIGN}),
        ]
        for kind in life.CHANNELS:
            for action, state, op in cases:
                with self.subTest(kind=kind, action=action):
                    p, b = params(kind, action), baseline(kind, state)
                    plan, counts = life.build(CFG, "example", p, b)
                    self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/campaigns:mutate")
                    self.assertEqual(plan.login_customer_id, LOGIN)
                    self.assertEqual(plan.body, {"operations": [op], "partialFailure": False,
                                                 "validateOnly": True})
                    self.assertEqual(counts, {"operations": 1})
                    self.assertFalse(life.review(CFG, "example", p, b)["live_write_allowed"])
                    wrong = baseline(kind, "PAUSED" if state == "ENABLED" else "ENABLED")
                    with self.assertRaises(Blocked):
                        life.build(CFG, "example", p, wrong)

    def test_scope_and_dependency_checks(self):
        p = params("APP_INSTALL", "CAMPAIGN_PAUSE")
        b = baseline("APP_INSTALL", "ENABLED")
        for key, value in (("observed_campaign_type", "SEARCH"), ("experiment_type", "EXPERIMENT"),
                           ("has_active_experiment", True), ("dependent_campaign_count", 1),
                           ("dependent_campaign_count", False), ("snapshot_sha256", "0" * 64)):
            q = copy.deepcopy(p)
            q["observation"][key] = value
            with self.subTest(key=key), self.assertRaises(Blocked):
                life.build(CFG, "example", q, b)
        for key, value in (("channel", "SEARCH"), ("nonpolitical", False),
                           ("status", "REMOVED"),
                           ("resource_name", "customers/1111111111/campaigns/456"),
                           ("resource_name", f"customers/{CUSTOMER}/campaigns/{2**63}")):
            other = copy.deepcopy(b)
            other["campaign"][key] = value
            with self.subTest(key=key), self.assertRaises(Blocked):
                life.build(CFG, "example", p, other)
        for key, value in (("explicitly_shared", True), ("reference_count", 2),
                           ("status", "REMOVED"), ("period", "CUSTOM_PERIOD")):
            other = copy.deepcopy(b)
            other["budget"][key] = value
            with self.subTest(key=key), self.assertRaises(Blocked):
                life.build(CFG, "example", p, other)
        for changes in ({"campaign_type": "VIDEO"}, {"validateOnly": False}, {"action": "CHANGE_BUDGET"}):
            with self.assertRaises(Blocked):
                life.build(CFG, "example", dict(p, **changes), b)
        with self.assertRaises(Blocked):
            life.build(CFG, "example", p, dict(b, environment="PRODUCTION"))
        # The old Search path remains SEARCH-only.
        with self.assertRaises(Blocked):
            search.build(CFG, "example", {"action": "PAUSE"}, b)

    def test_readiness_and_removal_impact_required(self):
        b = baseline("STANDARD_PMAX", "PAUSED")
        resume = params("STANDARD_PMAX", "CAMPAIGN_RESUME_REVIEW")
        for key, value in [(k, False) for k in life.READINESS_FLAGS] + [
                ("enabled_child_groups", 0), ("eligible_creatives", True),
                ("qa_manifest_sha256", "0"*64)]:
            p = copy.deepcopy(resume)
            p["readiness"][key] = value
            with self.subTest(key=key), self.assertRaises(Blocked):
                life.build(CFG, "example", p, b)
        remove = params("STANDARD_PMAX", "CAMPAIGN_REMOVE_REVIEW")
        for key in ("dependencies_reviewed", "nonshared_budget_removal_acknowledged",
                    "irreversible_removal_acknowledged"):
            p = copy.deepcopy(remove)
            p["impact"][key] = False
            with self.assertRaises(Blocked):
                life.build(CFG, "example", p, b)
        r = life.review(CFG, "example", remove, b)
        self.assertEqual(r["risk"], "IRREVERSIBLE_CAMPAIGN_AND_NONSHARED_BUDGET_REMOVAL")
        self.assertIsNone(r["v1_approval_action"])
        rename = params("STANDARD_PMAX", "CAMPAIGN_RENAME_REVIEW")
        with self.assertRaises(Blocked):
            life.build(CFG, "example", dict(rename, budget_name_sync_acknowledged=False), b)
        for p in (rename, remove):
            with self.assertRaisesRegex(Blocked, "ACTION_NOT_IN_V1"):
                shared.payload(CFG, "example", p, b)

    def test_no_transport_and_redaction(self):
        for action, state in (("CAMPAIGN_PAUSE", "ENABLED"), ("CAMPAIGN_RESUME_REVIEW", "PAUSED"),
                              ("CAMPAIGN_REMOVE_REVIEW", "PAUSED"), ("CAMPAIGN_RENAME_REVIEW", "PAUSED")):
            p, b = params("STANDARD_DISPLAY", action), baseline("STANDARD_DISPLAY", state)
            plan, _ = life.build(CFG, "example", p, b)
            r = life.review(CFG, "example", p, b)
            self.assertEqual(r["provider_validation"], "NOT_RUN")
            self.assertFalse(r["request_body_exported"])
            self.assertFalse(r["live_write_allowed"])
            for private in (CUSTOMER, LOGIN, BUDGET, CAMPAIGN, "Renamed synthetic"):
                self.assertNotIn(private, json.dumps(r))
            with patch.object(transport, "REAL_TRANSPORT_RELEASED", True), \
                 patch.object(provider_validation, "VALIDATION_TRANSPORT_RELEASED", True), \
                 patch.object(transport, "_http_json") as send:
                with self.assertRaises(Blocked):
                    transport._send_validate_only(plan, "fixture")
                with self.assertRaises(Blocked):
                    transport._send_verified(plan, "googleads.googleapis.com", "fixture")
                send.assert_not_called()

    def test_missing_crypto_fails_closed(self):
        p, b = params("STANDARD_DISPLAY", "CAMPAIGN_PAUSE"), baseline("STANDARD_DISPLAY", "ENABLED")
        e = dict(envelope(p, b), signature_b64=base64.b64encode(bytes(64)).decode())
        with patch.dict("sys.modules", {"cryptography.exceptions": None}):
            with self.assertRaisesRegex(Blocked, "CRYPTO_UNAVAILABLE"):
                shared.review(CFG, "example", p, b, e, trusted_public_keys={"fixture_issuer": bytes(32)},
                              authenticated_actor_id="fixture_actor", expected_approver_role="fixture_budget_owner",
                              now=NOW)


@unittest.skipUnless(Ed25519PrivateKey is not None, "Optional cryptography unavailable")
class LifecycleSignatureTests(unittest.TestCase):
    def setUp(self):
        key = Ed25519PrivateKey.generate()
        self.sign = lambda e: dict(e, signature_b64=base64.b64encode(key.sign(canonical(e))).decode())
        self.trust = {"trusted_public_keys": {"fixture_issuer": key.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw)}, "authenticated_actor_id": "fixture_actor",
            "expected_approver_role": "fixture_budget_owner", "now": NOW}

    def test_pause_resume_signatures_for_every_variant(self):
        for kind in life.CHANNELS:
            for action, state, expected in (("CAMPAIGN_PAUSE", "ENABLED", "PAUSE"),
                                            ("CAMPAIGN_RESUME_REVIEW", "PAUSED", "ACTIVATE")):
                p, b = params(kind, action), baseline(kind, state)
                e = self.sign(envelope(p, b))
                self.assertEqual(e["action_type"], expected)
                self.assertEqual(e["target_resource_id"], CAMPAIGN)
                self.assertTrue(shared.review(CFG, "example", p, b, e, **self.trust)
                                ["signature_and_context_valid"])
                self.assertFalse(shared.review(CFG, "example", p, b, e, **self.trust)["live_write_allowed"])

    def test_exact_declarations_and_cross_action_replay(self):
        p, b = params("STANDARD_PMAX", "CAMPAIGN_RESUME_REVIEW"), baseline("STANDARD_PMAX", "PAUSED")
        e = self.sign(envelope(p, b))
        q = copy.deepcopy(p)
        q["readiness"]["qa_manifest_sha256"] = "d"*64
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            shared.review(CFG, "example", q, b, e, **self.trust)
        q = params("RETAIL_PMAX_FEED_ONLY", "CAMPAIGN_RESUME_REVIEW")
        with self.assertRaisesRegex(Blocked, "PAYLOAD_MISMATCH"):
            shared.review(CFG, "example", q, b, e, **self.trust)
        with tempfile.TemporaryDirectory() as directory:
            path, identity = Path(directory) / "fixture.sqlite3", "f" * 32
            replay_guard.initialize(path, identity)
            result = shared.reserve_fixture(path, identity, CFG, "example", p, b, e, **self.trust)
            self.assertFalse(result["live_write_allowed"])
            q, enabled = params("STANDARD_PMAX", "CAMPAIGN_PAUSE"), baseline("STANDARD_PMAX", "ENABLED")
            with self.assertRaisesRegex(Blocked, "ALREADY_RESERVED"):
                shared.reserve_fixture(path, identity, CFG, "example", q, enabled,
                                       self.sign(envelope(q, enabled)), **self.trust)


if __name__ == "__main__":
    unittest.main()
