"""Synthetic tests for the separate Windows Hello protocol probe."""
import hashlib
import unittest
from unittest.mock import patch

from marketing_engine import windows_hello_probe as hello

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
except ImportError:
    rsa = None

NOW = 1796083200
INTENT = "a" * 64


class HelloChallengeTests(unittest.TestCase):
    def test_canonical_domain_and_fresh_nonce(self):
        with patch.object(hello.secrets, "token_hex", side_effect=["1" * 64, "2" * 64]):
            a = hello.make_challenge(INTENT, NOW)
            b = hello.make_challenge(INTENT, NOW)
        self.assertNotEqual(a, b)
        self.assertEqual(a["expires_at"], NOW + 300)
        message = hello.challenge_message(a)
        self.assertTrue(message.startswith(b"MarketingEngine/windows-hello-probe/v1\0"))
        self.assertEqual(message, hello.challenge_message(dict(reversed(list(a.items())))))
        self.assertNotEqual(message, hello.challenge_message(b))

    def test_invalid_challenge_fields(self):
        base = hello.make_challenge(INTENT, NOW)
        for changes in ({"schema_version": True}, {"purpose": "LIVE"},
                        {"nonce": "A" * 64}, {"intent_sha256": "x"},
                        {"issued_at": True}, {"expires_at": NOW + 301},
                        {"extra": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                hello.challenge_message(dict(base, **changes))
        with self.assertRaises(ValueError):
            hello.make_challenge(INTENT, True)


@unittest.skipUnless(rsa is not None, "Optional cryptography unavailable")
class HelloSignatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @staticmethod
    def public(key):
        return key.public_key().public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)

    def setUp(self):
        self.challenge = hello.make_challenge(INTENT, NOW)
        self.der = self.public(self.key)
        self.pin = hashlib.sha256(self.der).hexdigest()
        self.sig = self.key.sign(hello.challenge_message(self.challenge),
                                 padding.PKCS1v15(), hashes.SHA256())

    def verify(self, **kwargs):
        args = {"expected_challenge": self.challenge, "public_der": self.der,
                "pinned_key_sha256": self.pin, "signature": self.sig, "now": NOW}
        args.update(kwargs)
        return hello.verify_proof(**args)

    def test_exact_signature_is_not_release(self):
        result = self.verify()
        self.assertTrue(result["key_pin_matched"])
        self.assertTrue(result["challenge_matched"])
        for field in ("hardware_attestation_verified", "independent_account_verified",
                      "owner_presence_verified", "durable_replay_verified", "live_acceptance",
                      "live_read_allowed", "live_write_allowed"):
            self.assertIs(result[field], False)
        self.assertEqual(result["production_release"], "BLOCKED")
        # This probe deliberately does not consume nonces; replay prevention
        # belongs to a later authenticated acceptance protocol.
        self.assertFalse(self.verify()["durable_replay_verified"])

    def test_challenge_drift_and_time_rejection(self):
        for kwargs in (
                {"expected_challenge": dict(self.challenge, intent_sha256="b" * 64)},
                {"expected_challenge": dict(self.challenge, nonce="f" * 64)},
                {"expected_challenge": dict(self.challenge, issued_at=NOW-1, expires_at=NOW+299)},
                {"now": NOW - 1}, {"now": NOW + 300}, {"now": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.verify(**kwargs)
        self.assertTrue(self.verify(now=NOW + 299)["challenge_matched"])

    def test_wrong_key_pin_and_signature(self):
        wrong = self.public(self.other)
        for kwargs in ({"public_der": wrong}, {"pinned_key_sha256": "0" * 64},
                       {"signature": bytes(256)}, {"signature": self.sig + b"x"},
                       {"public_der": self.der + b"x",
                        "pinned_key_sha256": hashlib.sha256(self.der + b"x").hexdigest()}):
            with self.subTest(keys=list(kwargs)), self.assertRaises(ValueError):
                self.verify(**kwargs)

    def test_other_algorithms_and_signature_encodings_rejected(self):
        message = hello.challenge_message(self.challenge)
        pss = self.key.sign(message, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                salt_length=32), hashes.SHA256())
        # Windows Hello signs the supplied message. An accidental second
        # SHA256 on a prehashed message must not verify.
        double = self.key.sign(hashlib.sha256(message).digest(), padding.PKCS1v15(), hashes.SHA256())
        for sig in (pss, double):
            with self.assertRaises(ValueError):
                self.verify(signature=sig)
        for key in (rsa.generate_private_key(public_exponent=65537, key_size=1024),
                    ec.generate_private_key(ec.SECP256R1())):
            der = self.public(key)
            with self.assertRaises(ValueError):
                self.verify(public_der=der, pinned_key_sha256=hashlib.sha256(der).hexdigest())
        private = self.key.private_bytes(serialization.Encoding.DER,
                                         serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption())
        with self.assertRaises(ValueError):
            self.verify(public_der=private, pinned_key_sha256=hashlib.sha256(private).hexdigest())

    def test_missing_crypto_fails_closed(self):
        with patch.dict("sys.modules", {"cryptography.exceptions": None}):
            with self.assertRaises(ImportError):
                self.verify()


if __name__ == "__main__":
    unittest.main()
