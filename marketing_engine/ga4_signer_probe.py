"""Synthetic compatibility check for an existing external P-256 signer.

This module cannot provision a key, authorize a report or verify hardware
attestation. It has no provider transport and uses a separate probe domain.
"""
import argparse
import hashlib
import json
import re
import secrets
from pathlib import Path

from .core import Blocked, read_private_input

DOMAIN = b"MarketingEngine/external-signer-probe/v1\0"


def challenge_digest(nonce):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("INVALID_PROBE_NONCE")
    return hashlib.sha256(DOMAIN + bytes.fromhex(nonce)).digest()


def verify_proof(public_pem, nonce, signature):
    """Prove signature compatibility, not owner identity or hardware trust."""
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import (
        Prehashed, decode_dss_signature, encode_dss_signature,
    )

    digest = challenge_digest(nonce)
    if not isinstance(public_pem, bytes) or len(public_pem) > 4096 or not re.fullmatch(
        rb"-----BEGIN PUBLIC KEY-----\r?\n[A-Za-z0-9+/=\r\n]+-----END PUBLIC KEY-----\r?\n?",
        public_pem,
    ):
        raise ValueError("INVALID_PROBE_PUBLIC_KEY")
    if not isinstance(signature, bytes) or not 8 <= len(signature) <= 72:
        raise ValueError("INVALID_PROBE_SIGNATURE")
    try:
        key = serialization.load_pem_public_key(public_pem)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("INVALID_PROBE_PUBLIC_KEY")
        point = key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        r, s = decode_dss_signature(signature)
        if encode_dss_signature(r, s) != signature:
            raise ValueError("INVALID_PROBE_SIGNATURE")
        key.verify(signature, digest, ec.ECDSA(Prehashed(hashes.SHA256())))
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("EXTERNAL_SIGNER_PROBE_FAILED") from exc
    return hashlib.sha256(point).hexdigest()


def read_bounded(path, limit):
    return read_private_input(path, limit, "PROBE_INPUT_INVALID")[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("challenge")
    verify = sub.add_parser("verify")
    verify.add_argument("nonce")
    verify.add_argument("public_pem", type=Path)
    verify.add_argument("signature_der", type=Path)
    args = parser.parse_args(argv)
    if args.command == "challenge":
        nonce = secrets.token_hex(32)
        print(json.dumps({"nonce": nonce, "digest_sha256": challenge_digest(nonce).hex(),
                          "purpose": "SYNTHETIC_COMPATIBILITY_ONLY"}))
        return 0
    try:
        fingerprint = verify_proof(read_bounded(args.public_pem, 4096), args.nonce,
                                   read_bounded(args.signature_der, 72))
    except (Blocked, OSError, ValueError, ImportError):
        print(json.dumps({"status": "BLOCKED", "live_acceptance": False}))
        return 1
    print(json.dumps({"status": "FORMAT_AND_SIGNATURE_MATCH", "public_key_sha256": fingerprint,
                      "hardware_attestation_verified": False, "live_acceptance": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
