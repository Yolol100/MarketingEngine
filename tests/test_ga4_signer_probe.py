"""Offline signer compatibility; never uses an operational private key."""
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ga4_signer_probe as probe

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
except ImportError:
    ec = None


class ProbeTests(unittest.TestCase):
    def test_nonce_and_domain(self):
        nonce = "01" * 32
        self.assertEqual(probe.challenge_digest(nonce), hashlib.sha256(probe.DOMAIN + bytes.fromhex(nonce)).digest())
        for bad in (None, "01", "gg" * 32, "AA" * 32):
            with self.assertRaises(ValueError):
                probe.challenge_digest(bad)

    def test_challenge_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(probe.main(["challenge"]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["purpose"], "SYNTHETIC_COMPATIBILITY_ONLY")
        self.assertEqual(result["digest_sha256"], probe.challenge_digest(result["nonce"]).hex())

    def test_unsafe_input_is_rejected_without_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with patch("marketing_engine.local_exports.os.open") as opened, redirect_stdout(out):
                self.assertEqual(probe.main(["verify", "42"*32, tmp, tmp]), 1)
            opened.assert_not_called()
            self.assertEqual(json.loads(out.getvalue()), {"status": "BLOCKED", "live_acceptance": False})

    @unittest.skipUnless(ec is not None, "Optional cryptography dependency unavailable")
    def test_signature_and_rejections(self):
        key = ec.generate_private_key(ec.SECP256R1())
        pub = key.public_key()
        pem = pub.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        point = pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        nonce = "42" * 32
        sig = key.sign(probe.challenge_digest(nonce), ec.ECDSA(Prehashed(hashes.SHA256())))
        self.assertEqual(probe.verify_proof(pem, nonce, sig), hashlib.sha256(point).hexdigest())
        wrong = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        other_curve = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
        for args in ((pem, "43" * 32, sig), (wrong, nonce, sig), (pem, nonce, b"\x00" * 8),
                     (pem, nonce, sig + b"\x00"), (private, nonce, sig), (other_curve, nonce, sig),
                     (pem + private, nonce, sig)):
            with self.subTest(case=args[0] == pem), self.assertRaises(ValueError):
                probe.verify_proof(*args)
        with tempfile.TemporaryDirectory() as tmp:
            pub_path, sig_path = Path(tmp) / "public.pem", Path(tmp) / "signature.der"
            pub_path.write_bytes(pem)
            sig_path.write_bytes(sig)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(probe.main(["verify", nonce, str(pub_path), str(sig_path)]), 0)
            result = json.loads(out.getvalue())
            self.assertFalse(result["hardware_attestation_verified"])
            self.assertFalse(result["live_acceptance"])
            sig_path.write_bytes(b"x" * 73)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(probe.main(["verify", nonce, str(pub_path), str(sig_path)]), 1)
            self.assertEqual(json.loads(out.getvalue()), {"status": "BLOCKED", "live_acceptance": False})


if __name__ == "__main__":
    unittest.main()
