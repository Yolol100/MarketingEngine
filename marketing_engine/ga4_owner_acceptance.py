"""Owner-attested technical evidence, not OAuth consent or a release switch.

A source-pinned owner public key is the trust anchor. Never trust a key
from an envelope, environment, editable profile or command-line argument.
Evidence is an owner attestation of real observations, not a provider
signature or an independent security review. No signing key is created,
stored or read here.
"""
import re
import time

from . import ga4_owner_pilot as owner, ga4_release_guard as gate
from .core import Blocked, canonical, private_path

OWNER_ACCEPTANCE_PUBLIC_KEY = None  # Provision only from owner-controlled public key.
ENVELOPE_NAME = "ga4-owner-technical-acceptance.json"
DOMAIN = b"MarketingEngine/owner-technical-acceptance/v1\0"
MAX_OBSERVATION_AGE = 86400
EVIDENCE_NAMES = {
    "project_evidence_sha256": "ga4-owner-evidence-project.json",
    "principal_evidence_sha256": "ga4-owner-evidence-principal.json",
    "property_role_evidence_sha256": "ga4-owner-evidence-property.json",
    "runtime_acceptance_sha256": "ga4-owner-evidence-runtime.json",
    "live_risk_acceptance_sha256": "ga4-owner-evidence-live-risk.json",
}


def need(condition, code):
    if not condition:
        raise Blocked(code)


def require_key():
    key = OWNER_ACCEPTANCE_PUBLIC_KEY
    need(type(key) is bytes and len(key) == 32,
         "OWNER_TECHNICAL_ACCEPTANCE_NOT_PROVISIONED")
    return key


def verify_envelope(envelope):
    key = require_key()
    need(type(envelope) is dict and set(envelope) == {"schema_version", "payload", "signature"}
         and type(envelope["schema_version"]) is int and envelope["schema_version"] == 1
         and type(envelope["payload"]) is dict
         and isinstance(envelope["signature"], str)
         and re.fullmatch(r"[0-9a-f]{128}", envelope["signature"]),
         "OWNER_ACCEPTANCE_ENVELOPE_INVALID")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Blocked("OWNER_ACCEPTANCE_CRYPTO_UNAVAILABLE") from None
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(
            bytes.fromhex(envelope["signature"]), DOMAIN + canonical(envelope["payload"]))
    except (InvalidSignature, ValueError, TypeError):
        raise Blocked("OWNER_ACCEPTANCE_SIGNATURE_INVALID") from None
    return envelope["payload"]


def check_observation(record, kind, claims, issued_at):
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
         and issued_at - MAX_OBSERVATION_AGE <= record["observed_at"] <= issued_at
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
        docs[field] = record
    common = {k: payload[k] for k in ("project_id", "oauth_document_sha256")}
    check_observation(docs["project_evidence_sha256"], "OWNER_OBSERVED_GOOGLE_CLOUD_PROJECT_CLIENT",
                      {**common, "project_number": payload["project_number"],
                       "desktop_client_verified": True}, payload["issued_at"])
    check_observation(docs["principal_evidence_sha256"], "OWNER_OBSERVED_VERIFIED_GOOGLE_SUBJECT",
                      {**common, "subject_sha256": payload["subject_sha256"],
                       "stable_subject_verified": True}, payload["issued_at"])
    role = docs["property_role_evidence_sha256"].get("claims", {}).get("role")
    need(role in ("viewer", "analyst", "marketer", "editor", "administrator"),
         "OWNER_ACCEPTANCE_PROPERTY_ROLE_INVALID")
    check_observation(docs["property_role_evidence_sha256"], "OWNER_OBSERVED_GA4_PROPERTY_READ_ROLE",
                      {"subject_sha256": payload["subject_sha256"],
                       "property_id": ctx["policy"]["property_id"], "role": role,
                       "read_access_verified": True, "scope_sha256": payload["scope_sha256"]},
                      payload["issued_at"])
    runtime = {k: payload[k] for k in ("commit", "qa_sha256", "runtime_sha256")}
    # A risk decision must be explicit and bind the same disposition. Do
    # not infer it from an offline test receipt or a version string.
    disposition = docs["runtime_acceptance_sha256"].get("claims", {}).get("security_disposition")
    need(disposition in ("PATCHED_AND_VERIFIED", "DOCUMENTED_RESIDUAL_RISK_ACCEPTED"),
         "OWNER_ACCEPTANCE_RUNTIME_SECURITY_OPEN")
    check_observation(docs["runtime_acceptance_sha256"], "OWNER_ACCEPTED_LIVE_RUNTIME",
                      {**runtime, "security_disposition": disposition,
                       "integrity_verified": True, "live_runtime_accepted": True},
                      payload["issued_at"])
    check_observation(docs["live_risk_acceptance_sha256"], "OWNER_EXPLICIT_LIVE_RISK_DECISION",
                      {**runtime, "security_disposition": disposition,
                       "risk_sha256": payload["risk_sha256"], "scope_sha256": payload["scope_sha256"],
                       "same_user_process_memory_risk_accepted": True,
                       "live_risk_accepted": True, "max_reports": 1}, payload["issued_at"])


def read_verified(root, ctx):
    # Even an otherwise valid file cannot choose its own trust anchor.
    require_key()
    root = private_path(root)
    gate.audit_profile(root, prepared_only=True)
    envelope, _ = owner.private_document(root, ENVELOPE_NAME)
    payload = verify_envelope(envelope)
    verify_documents(root, payload, ctx)
    return payload
