"""Owner-attested technical evidence, not OAuth consent or a release switch.

The source-pinned public key is for a Cloud KMS HSM EC_SIGN_P256_SHA256
key. Ed25519 is software-only in Cloud KMS and is not accepted here. The
private key is generated and retained by Cloud HSM, never by this app.
"""
import hashlib
import re
import time

from . import ga4_owner_pilot as owner, ga4_release_guard as gate
from .core import Blocked, canonical, private_path

# 65-byte X9.62 uncompressed P-256 point; provision only from owner HSM.
OWNER_ACCEPTANCE_PUBLIC_KEY = None
OWNER_ACCEPTANCE_ALGORITHM = "EC_SIGN_P256_SHA256"
ENVELOPE_NAME = "ga4-owner-technical-acceptance.json"
DOMAIN = b"MarketingEngine/owner-technical-acceptance/v1\0"
MAX_OBSERVATION_AGE = 86400
EVIDENCE_NAMES = {
    "project_evidence_sha256": "ga4-owner-evidence-project.json",
    "principal_evidence_sha256": "ga4-owner-evidence-principal.json",
    "property_role_evidence_sha256": "ga4-owner-evidence-property.json",
    "hsm_key_evidence_sha256": "ga4-owner-evidence-hsm-key.json",
    "runtime_acceptance_sha256": "ga4-owner-evidence-runtime.json",
    "live_risk_acceptance_sha256": "ga4-owner-evidence-live-risk.json",
}


def need(condition, code):
    if not condition:
        raise Blocked(code)


def require_key():
    key = OWNER_ACCEPTANCE_PUBLIC_KEY
    need(type(key) is bytes and len(key) == 65 and key[0] == 4,
         "OWNER_TECHNICAL_ACCEPTANCE_NOT_PROVISIONED")
    return key


def public_key_bytes_from_pem(pem):
    """Convert a Cloud KMS P-256 public PEM to its pinned X9.62 point.

    Private keys, Ed25519, P-384 and other curves are deliberately rejected.
    """
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = serialization.load_pem_public_key(pem)
        need(isinstance(key, ec.EllipticCurvePublicKey)
             and isinstance(key.curve, ec.SECP256R1),
             "OWNER_ACCEPTANCE_PUBLIC_KEY_INVALID")
        raw = key.public_bytes(serialization.Encoding.X962,
                               serialization.PublicFormat.UncompressedPoint)
        need(len(raw) == 65 and raw[0] == 4,
             "OWNER_ACCEPTANCE_PUBLIC_KEY_INVALID")
        return raw
    except Blocked:
        raise
    except (ImportError, ValueError, TypeError):
        raise Blocked("OWNER_ACCEPTANCE_PUBLIC_KEY_INVALID") from None


def verify_envelope(envelope):
    key = require_key()
    need(type(envelope) is dict and set(envelope) == {"schema_version", "payload", "signature"}
         and type(envelope["schema_version"]) is int and envelope["schema_version"] == 1
         and type(envelope["payload"]) is dict
         and isinstance(envelope["signature"], str)
         and re.fullmatch(r"(?:[0-9a-f]{2}){8,72}", envelope["signature"]),
         "OWNER_ACCEPTANCE_ENVELOPE_INVALID")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import (
            Prehashed, decode_dss_signature, encode_dss_signature,
        )
    except ImportError:
        raise Blocked("OWNER_ACCEPTANCE_CRYPTO_UNAVAILABLE") from None
    try:
        public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        signature = bytes.fromhex(envelope["signature"])
        r, s = decode_dss_signature(signature)
        need(encode_dss_signature(r, s) == signature,
             "OWNER_ACCEPTANCE_SIGNATURE_INVALID")
        digest = hashlib.sha256(DOMAIN + canonical(envelope["payload"])).digest()
        public_key.verify(signature, digest, ec.ECDSA(Prehashed(hashes.SHA256())))
    except (InvalidSignature, ValueError, TypeError, OverflowError):
        raise Blocked("OWNER_ACCEPTANCE_SIGNATURE_INVALID") from None
    return envelope["payload"]


def check_observation(record, kind, claims, issued_at, *, now=None):
    now = issued_at if now is None else now
    # Evidence documents must be explicit owner observations, not bare PASS
    # receipts. The signature attests that their real sources were checked.
    # No token, secret, email or raw subject is needed in these files.
    need(type(record) is dict and set(record) == {
        "schema_version", "record_type", "observed_at", "source_artifact_sha256", "claims"
    } and type(record["schema_version"]) is int and record["schema_version"] == 1
         and record["record_type"] == kind
         and isinstance(record["source_artifact_sha256"], str)
         and gate.HEX64.fullmatch(record["source_artifact_sha256"])
         and type(record["observed_at"]) is int
         and now - MAX_OBSERVATION_AGE <= record["observed_at"] <= issued_at <= now
         and type(record["claims"]) is dict
         and canonical(record["claims"]) == canonical(claims),
         "OWNER_ACCEPTANCE_OBSERVATION_INVALID")


def verify_documents(root, payload, ctx, *, now=None):
    now = int(time.time()) if now is None else now
    need(type(payload) is dict
         and type(payload.get("issued_at")) is int and type(payload.get("expires_at")) is int
         and payload["issued_at"] <= now < payload["expires_at"]
         and 0 < payload["expires_at"] - payload["issued_at"] <= 1800,
         "OWNER_TECHNICAL_ACCEPTANCE_EXPIRED")
    for field in ("project_id", "project_number", "commit", "qa_sha256", "runtime_sha256",
                  "scope_sha256", "risk_sha256", "oauth_document_sha256", "subject_sha256"):
        need(isinstance(payload.get(field), str), "OWNER_ACCEPTANCE_ENVELOPE_INVALID")
    docs = {}
    for field, name in EVIDENCE_NAMES.items():
        expected = payload.get(field)
        need(isinstance(expected, str) and gate.HEX64.fullmatch(expected),
             "OWNER_ACCEPTANCE_EVIDENCE_MISSING")
        record, digest = owner.private_document(root, name)
        need(digest == expected, "OWNER_ACCEPTANCE_EVIDENCE_CHANGED")
        need(type(record) is dict and type(record.get("claims")) is dict,
             "OWNER_ACCEPTANCE_OBSERVATION_INVALID")
        docs[field] = record
    common = {k: payload[k] for k in ("project_id", "oauth_document_sha256")}
    check_observation(docs["project_evidence_sha256"], "OWNER_OBSERVED_GOOGLE_CLOUD_PROJECT_CLIENT",
                      {**common, "project_number": payload["project_number"],
                       "desktop_client_verified": True}, payload["issued_at"], now=now)
    check_observation(docs["principal_evidence_sha256"], "OWNER_OBSERVED_VERIFIED_GOOGLE_SUBJECT",
                      {**common, "subject_sha256": payload["subject_sha256"],
                       "stable_subject_verified": True}, payload["issued_at"], now=now)
    role = docs["property_role_evidence_sha256"].get("claims", {}).get("role")
    need(role in ("viewer", "analyst", "marketer", "editor", "administrator"),
         "OWNER_ACCEPTANCE_PROPERTY_ROLE_INVALID")
    check_observation(docs["property_role_evidence_sha256"], "OWNER_OBSERVED_GA4_PROPERTY_READ_ROLE",
                      {"subject_sha256": payload["subject_sha256"],
                       "property_id": ctx["policy"]["property_id"], "role": role,
                       "read_access_verified": True, "scope_sha256": payload["scope_sha256"]},
                      payload["issued_at"], now=now)
    hsm_claims = docs["hsm_key_evidence_sha256"].get("claims", {})
    key_version_hash = hsm_claims.get("key_version_name_sha256")
    attestation_hash = hsm_claims.get("hsm_attestation_sha256")
    need(isinstance(key_version_hash, str) and gate.HEX64.fullmatch(key_version_hash)
         and isinstance(attestation_hash, str) and gate.HEX64.fullmatch(attestation_hash),
         "OWNER_ACCEPTANCE_HSM_EVIDENCE_INVALID")
    check_observation(docs["hsm_key_evidence_sha256"], "OWNER_OBSERVED_HSM_P256_KEY_VERSION",
                      {"project_id": payload["project_id"],
                       "algorithm": OWNER_ACCEPTANCE_ALGORITHM,
                       "protection_level": "HSM", "key_version_state": "ENABLED",
                       "key_version_name_sha256": key_version_hash,
                       "hsm_attestation_sha256": attestation_hash,
                       "hsm_attestation_verified": True,
                       "public_key_sha256": hashlib.sha256(require_key()).hexdigest()},
                      payload["issued_at"], now=now)
    runtime = {k: payload[k] for k in ("commit", "qa_sha256", "runtime_sha256")}
    disposition = docs["runtime_acceptance_sha256"].get("claims", {}).get("security_disposition")
    need(disposition in ("PATCHED_AND_VERIFIED", "DOCUMENTED_RESIDUAL_RISK_ACCEPTED"),
         "OWNER_ACCEPTANCE_RUNTIME_SECURITY_OPEN")
    check_observation(docs["runtime_acceptance_sha256"], "OWNER_ACCEPTED_LIVE_RUNTIME",
                      {**runtime, "security_disposition": disposition,
                       "integrity_verified": True, "live_runtime_accepted": True},
                      payload["issued_at"], now=now)
    check_observation(docs["live_risk_acceptance_sha256"], "OWNER_EXPLICIT_LIVE_RISK_DECISION",
                      {**runtime, "security_disposition": disposition,
                       "risk_sha256": payload["risk_sha256"], "scope_sha256": payload["scope_sha256"],
                       "same_user_process_memory_risk_accepted": True,
                       "live_risk_accepted": True, "max_reports": 1}, payload["issued_at"], now=now)
    # Observation ages are inclusive integer seconds. The earliest following
    # second (or signed envelope expiry) is the exclusive use deadline.
    return min(payload["expires_at"], *(record["observed_at"] + MAX_OBSERVATION_AGE + 1
                                        for record in docs.values()))


def read_verified(root, ctx, *, include_deadline=False):
    # Even an otherwise valid file cannot choose its own trust anchor.
    require_key()
    root = private_path(root)
    gate.audit_profile(root, prepared_only=True)
    envelope, _ = owner.private_document(root, ENVELOPE_NAME)
    payload = verify_envelope(envelope)
    deadline = verify_documents(root, payload, ctx)
    need(int(time.time()) < deadline, "OWNER_TECHNICAL_ACCEPTANCE_EXPIRED")
    return (payload, deadline) if include_deadline else payload
