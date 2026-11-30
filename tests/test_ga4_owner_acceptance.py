"""Synthetic owner acceptance, including dependency-free fail-closed checks."""
import copy
import time
import unittest
from unittest.mock import patch

from marketing_engine import ga4_owner_acceptance as a
from marketing_engine.core import Blocked, canonical, sha

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None


class AcceptanceTests(unittest.TestCase):
    def test_unprovisioned_key_blocks_before_read(self):
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", None), \
             patch.object(a.owner, "private_document") as read:
            with self.assertRaisesRegex(Blocked, "NOT_PROVISIONED"):
                a.read_verified("unused", {})
            read.assert_not_called()

    @unittest.skipUnless(Ed25519PrivateKey is not None, "Optional cryptography dependency unavailable")
    def test_signature_and_pinned_key(self):
        sk = Ed25519PrivateKey.generate()
        pk = sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        payload = {"schema_version": 1, "issued_at": 100, "expires_at": 200}
        env = {"schema_version": 1, "payload": payload,
               "signature": sk.sign(a.DOMAIN + canonical(payload)).hex()}
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", pk):
            self.assertEqual(a.verify_envelope(env), payload)
            bad = copy.deepcopy(env)
            bad["payload"]["expires_at"] += 1
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope(bad)
            with self.assertRaisesRegex(Blocked, "ENVELOPE_INVALID"):
                a.verify_envelope(dict(env, public_key=pk.hex()))
        other = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", other):
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope(env)

    def test_observation_must_match_and_be_fresh(self):
        now = int(time.time())
        record = {"schema_version": 1, "record_type": "OWNER_OBSERVED_GA4_PROPERTY_READ_ROLE",
                  "observed_at": now, "source_artifact_sha256": "a"*64,
                  "claims": {"property_id": "123456", "role": "viewer", "read_access_verified": True}}
        a.check_observation(record, record["record_type"], record["claims"], now)
        for value in (False, 1, "true"):
            bad = dict(record, claims=dict(record["claims"], read_access_verified=value))
            with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
                a.check_observation(bad, record["record_type"], record["claims"], now)
        stale = dict(record, observed_at=now-a.MAX_OBSERVATION_AGE-1)
        with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
            a.check_observation(stale, record["record_type"], record["claims"], now)

    def test_expired_acceptance_blocks(self):
        now = int(time.time())
        with self.assertRaisesRegex(Blocked, "EXPIRED"):
            a.verify_documents("unused", {"issued_at": now-2000, "expires_at": now-1}, {}, now=now)

    def test_five_exact_evidence_documents(self):
        now = int(time.time())
        payload = {"issued_at": now, "expires_at": now+600,
                   "project_id": "fixture-project", "project_number": "123456",
                   "oauth_document_sha256": "1"*64, "subject_sha256": "2"*64,
                   "scope_sha256": "3"*64, "commit": "4"*40, "qa_sha256": "5"*64,
                   "runtime_sha256": "6"*64, "risk_sha256": "7"*64}
        ctx = {"policy": {"property_id": "123456"}}
        common = {k: payload[k] for k in ("project_id", "oauth_document_sha256")}
        runtime = {k: payload[k] for k in ("commit", "qa_sha256", "runtime_sha256")}
        disposition = "PATCHED_AND_VERIFIED"
        claims = {
            "project_evidence_sha256": ("OWNER_OBSERVED_GOOGLE_CLOUD_PROJECT_CLIENT",
                dict(common, project_number="123456", desktop_client_verified=True)),
            "principal_evidence_sha256": ("OWNER_OBSERVED_VERIFIED_GOOGLE_SUBJECT",
                dict(common, subject_sha256=payload["subject_sha256"], stable_subject_verified=True)),
            "property_role_evidence_sha256": ("OWNER_OBSERVED_GA4_PROPERTY_READ_ROLE",
                {"subject_sha256": payload["subject_sha256"], "property_id": "123456",
                 "role": "viewer", "read_access_verified": True, "scope_sha256": payload["scope_sha256"]}),
            "runtime_acceptance_sha256": ("OWNER_ACCEPTED_LIVE_RUNTIME",
                dict(runtime, security_disposition=disposition, integrity_verified=True, live_runtime_accepted=True)),
            "live_risk_acceptance_sha256": ("OWNER_EXPLICIT_LIVE_RISK_DECISION",
                dict(runtime, security_disposition=disposition, risk_sha256=payload["risk_sha256"],
                     scope_sha256=payload["scope_sha256"], same_user_process_memory_risk_accepted=True,
                     live_risk_accepted=True, max_reports=1)),
        }
        records = {}
        for field, name in a.EVIDENCE_NAMES.items():
            kind, claim = claims[field]
            record = {"schema_version": 1, "record_type": kind, "observed_at": now,
                      "source_artifact_sha256": "a"*64, "claims": claim}
            records[name] = record
            payload[field] = sha(record)
        def read(root, name):
            return records[name], sha(records[name])
        with patch.object(a.owner, "private_document", side_effect=read):
            a.verify_documents("unused", payload, ctx, now=now)
            for field, name in a.EVIDENCE_NAMES.items():
                original = records[name]
                try:
                    records[name] = dict(original, observed_at=now-1)
                    with self.subTest(field=field), self.assertRaisesRegex(Blocked, "EVIDENCE_CHANGED"):
                        a.verify_documents("unused", payload, ctx, now=now)
                finally:
                    records[name] = original
            for field, claim in (
                ("project_evidence_sha256", "desktop_client_verified"),
                ("principal_evidence_sha256", "stable_subject_verified"),
                ("property_role_evidence_sha256", "read_access_verified"),
                ("runtime_acceptance_sha256", "live_runtime_accepted"),
                ("live_risk_acceptance_sha256", "live_risk_accepted"),
            ):
                name = a.EVIDENCE_NAMES[field]
                original = records[name]
                try:
                    records[name] = dict(original, claims=dict(original["claims"], **{claim: False}))
                    modified = dict(payload, **{field: sha(records[name])})
                    with self.subTest(field=field), self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
                        a.verify_documents("unused", modified, ctx, now=now)
                finally:
                    records[name] = original
            with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
                a.verify_documents("unused", payload, {"policy": {"property_id": "654321"}}, now=now)


if __name__ == "__main__":
    unittest.main()
