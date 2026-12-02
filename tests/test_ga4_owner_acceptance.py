"""Synthetic owner acceptance and HSM evidence validation."""
import copy
import hashlib
import time
import unittest
from unittest.mock import patch

from marketing_engine import ga4_owner_acceptance as a
from marketing_engine.core import Blocked, canonical, sha

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
except ImportError:
    ec = None


class AcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ec is not None:
            cls.private = ec.generate_private_key(ec.SECP256R1())
            cls.public = cls.private.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)

    def signature(self, payload):
        digest = hashlib.sha256(a.DOMAIN + canonical(payload)).digest()
        return self.private.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256()))).hex()

    def test_unprovisioned_key_blocks_before_read(self):
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", None), \
             patch.object(a.owner, "private_document") as read:
            with self.assertRaisesRegex(Blocked, "NOT_PROVISIONED"):
                a.read_verified("unused", {})
            read.assert_not_called()

    @unittest.skipUnless(ec is not None, "Optional cryptography dependency unavailable")
    def test_public_key_export_accepts_only_p256_public_pem(self):
        pem = self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.assertEqual(a.public_key_bytes_from_pem(pem), self.public)
        other = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaisesRegex(Blocked, "PUBLIC_KEY_INVALID"):
            a.public_key_bytes_from_pem(other)
        private_pem = self.private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        with self.assertRaisesRegex(Blocked, "PUBLIC_KEY_INVALID"):
            a.public_key_bytes_from_pem(private_pem)

    @unittest.skipUnless(ec is not None, "Optional cryptography dependency unavailable")
    def test_signature_and_pinned_key(self):
        payload = {"schema_version": 1, "issued_at": 100, "expires_at": 200}
        env = {"schema_version": 1, "payload": payload, "signature": self.signature(payload)}
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", self.public):
            self.assertEqual(a.verify_envelope(env), payload)
            bad = copy.deepcopy(env)
            bad["payload"]["expires_at"] += 1
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope(bad)
            with self.assertRaisesRegex(Blocked, "ENVELOPE_INVALID"):
                a.verify_envelope(dict(env, public_key=self.public.hex()))
        other = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", other):
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope(env)

    @unittest.skipUnless(ec is not None, "Optional cryptography dependency unavailable")
    def test_rejects_malformed_der_and_non_p256_key(self):
        payload = {"schema_version": 1, "issued_at": 100, "expires_at": 200}
        env = {"schema_version": 1, "payload": payload, "signature": "00"*8}
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", self.public):
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope(env)
            with self.assertRaisesRegex(Blocked, "ENVELOPE_INVALID"):
                a.verify_envelope(dict(env, signature="zz"*70))
        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", b"\x04"+b"\x00"*64):
            with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
                a.verify_envelope({"schema_version": 1, "payload": payload,
                                   "signature": self.signature(payload)})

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
        # A receipt is still signed when the underlying observation expires.
        # Check the clock at use, not only the signature's issuance.
        boundary = dict(record, observed_at=now-a.MAX_OBSERVATION_AGE)
        a.check_observation(boundary, record["record_type"], record["claims"], now, now=now)
        with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
            a.check_observation(boundary, record["record_type"], record["claims"], now, now=now+1)
        with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
            a.check_observation(dict(record, observed_at=now+1), record["record_type"],
                                record["claims"], now, now=now+2)
        stale = dict(record, observed_at=now-a.MAX_OBSERVATION_AGE-1)
        with self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
            a.check_observation(stale, record["record_type"], record["claims"], now)

    def test_expired_acceptance_blocks(self):
        now = int(time.time())
        with self.assertRaisesRegex(Blocked, "EXPIRED"):
            a.verify_documents("unused", {"issued_at": now-2000, "expires_at": now-1}, {}, now=now)

    @unittest.skipUnless(ec is not None, "Optional cryptography dependency unavailable")
    def test_six_exact_evidence_documents(self):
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
            "hsm_key_evidence_sha256": ("OWNER_OBSERVED_HSM_P256_KEY_VERSION",
                {"project_id": payload["project_id"], "algorithm": a.OWNER_ACCEPTANCE_ALGORITHM,
                 "protection_level": "HSM", "key_version_state": "ENABLED",
                 "key_version_name_sha256": "b"*64, "hsm_attestation_sha256": "c"*64,
                 "hsm_attestation_verified": True,
                 "public_key_sha256": hashlib.sha256(self.public).hexdigest()}),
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

        with patch.object(a, "OWNER_ACCEPTANCE_PUBLIC_KEY", self.public), \
             patch.object(a.owner, "private_document", side_effect=read):
            self.assertEqual(a.verify_documents("unused", payload, ctx, now=now), payload["expires_at"])
            for field, name in a.EVIDENCE_NAMES.items():
                original = records[name]
                try:
                    records[name] = dict(original, observed_at=now-1)
                    with self.subTest(field=field), self.assertRaisesRegex(Blocked, "EVIDENCE_CHANGED"):
                        a.verify_documents("unused", payload, ctx, now=now)
                finally:
                    records[name] = original
            # Rebind hashes to emulate a correctly signed envelope whose
            # observations are stale at use or malformed. No private files or
            # actual Google/HSM operations are involved.
            for field, name in a.EVIDENCE_NAMES.items():
                original = records[name]
                try:
                    records[name] = dict(original, observed_at=now-a.MAX_OBSERVATION_AGE)
                    modified = dict(payload, **{field: sha(records[name])})
                    self.assertEqual(a.verify_documents("unused", modified, ctx, now=now), now+1)
                    with self.subTest(stale=field), self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
                        a.verify_documents("unused", modified, ctx, now=now+1)
                    for value in (None, [], "not-an-object", 0, True):
                        records[name] = dict(original, claims=value)
                        modified = dict(payload, **{field: sha(records[name])})
                        with self.subTest(malformed=field, value=value), self.assertRaisesRegex(Blocked, "OBSERVATION_INVALID"):
                            a.verify_documents("unused", modified, ctx, now=now)
                finally:
                    records[name] = original
            for field, claim in (
                ("project_evidence_sha256", "desktop_client_verified"),
                ("principal_evidence_sha256", "stable_subject_verified"),
                ("property_role_evidence_sha256", "read_access_verified"),
                ("hsm_key_evidence_sha256", "hsm_attestation_verified"),
                ("hsm_key_evidence_sha256", "protection_level"),
                ("hsm_key_evidence_sha256", "key_version_state"),
                ("hsm_key_evidence_sha256", "algorithm"),
                ("hsm_key_evidence_sha256", "public_key_sha256"),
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
