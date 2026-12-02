"""Windows Hello RSA challenge compatibility, strictly separate from live approval.

No enrollment, native prompt, credentials, transport, attestation verification
or production trust anchor. The caller's expected challenge and public-key
fingerprint are fixture inputs, not proof of trusted provisioning.
"""
import hashlib
import hmac
import json
import re
import secrets

DOMAIN = b"MarketingEngine/windows-hello-probe/v1\0"
PURPOSE = "OFFLINE_COMPATIBILITY_ONLY"
TTL = 300
FIELDS = {"schema_version", "purpose", "nonce", "intent_sha256", "issued_at", "expires_at"}


def hex64(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def challenge_message(challenge):
    if (type(challenge) is not dict or set(challenge) != FIELDS
            or type(challenge["schema_version"]) is not int or challenge["schema_version"] != 1
            or challenge["purpose"] != PURPOSE
            or not hex64(challenge["nonce"]) or not hex64(challenge["intent_sha256"])
            or type(challenge["issued_at"]) is not int or type(challenge["expires_at"]) is not int
            or not 0 <= challenge["issued_at"] < challenge["expires_at"] <= 2**63 - 1
            or challenge["expires_at"] - challenge["issued_at"] != TTL):
        raise ValueError("HELLO_PROBE_CHALLENGE_INVALID")
    return DOMAIN + json.dumps(challenge, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")


def make_challenge(intent_sha256, now):
    """Caller must retain the exact expected challenge outside the response."""
    if not hex64(intent_sha256) or type(now) is not int:
        raise ValueError("HELLO_PROBE_INPUT")
    result = {"schema_version": 1, "purpose": PURPOSE, "nonce": secrets.token_hex(32),
              "intent_sha256": intent_sha256, "issued_at": now, "expires_at": now + TTL}
    challenge_message(result)
    return result


def verify_proof(expected_challenge, public_der, pinned_key_sha256, signature, *, now):
    """Verify RSA PKCS#1 v1.5 SHA-256 over the exact message, NOT a prehash.

    The exact expected challenge and pin must be retained separately from the
    response. A successful result is never owner authorization. The probe does
    not persist or consume nonces, or validate the hardware attestation chain.
    """
    message = challenge_message(expected_challenge)
    if (type(now) is not int or not expected_challenge["issued_at"] <= now < expected_challenge["expires_at"]):
        raise ValueError("HELLO_PROBE_EXPIRED")
    if (type(public_der) is not bytes or not 1 <= len(public_der) <= 1024
            or not hex64(pinned_key_sha256) or type(signature) is not bytes
            or not 256 <= len(signature) <= 512):
        raise ValueError("HELLO_PROBE_KEY_OR_SIGNATURE_INVALID")
    if not hmac.compare_digest(hashlib.sha256(public_der).hexdigest(), pinned_key_sha256):
        raise ValueError("HELLO_PROBE_KEY_PIN_MISMATCH")
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    try:
        key = serialization.load_der_public_key(public_der)
        if (not isinstance(key, rsa.RSAPublicKey)
                or key.key_size not in (2048, 3072, 4096)
                or key.public_numbers().e != 65537
                or len(signature) != key.key_size // 8
                or key.public_bytes(serialization.Encoding.DER,
                                    serialization.PublicFormat.SubjectPublicKeyInfo) != public_der):
            raise ValueError("HELLO_PROBE_KEY_OR_SIGNATURE_INVALID")
        key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("HELLO_PROBE_SIGNATURE_FAILED") from exc
    return {"status": "SYNTHETIC_FORMAT_AND_SIGNATURE_MATCH",
            "key_pin_matched": True, "challenge_matched": True,
            "hardware_attestation_verified": False,
            "independent_account_verified": False, "owner_presence_verified": False,
            "durable_replay_verified": False, "live_acceptance": False,
            "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}
