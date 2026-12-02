"""Synthetic provider API tests; never creates hardware keys."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from scripts import windows_signer_capabilities as cap


class Provider:
    def __init__(self, *, open_status=0, property_status=0, flags=1,
                 p256_status=0, rsa_status=0, free_status=0):
        self.open_status = open_status
        self.property_status = property_status
        self.flags = flags
        self.p256_status = p256_status
        self.rsa_status = rsa_status
        self.free_status = free_status
        self.calls = []

    def open(self, name):
        self.calls.append(("open", name))
        return self.open_status, 42

    def implementation(self, handle):
        self.calls.append(("implementation", handle))
        return self.property_status, self.flags

    def supports(self, handle, name):
        self.calls.append(("supports", handle, name))
        return self.p256_status if name == "ECDSA_P256" else self.rsa_status

    def free(self, handle):
        self.calls.append(("free", handle))
        return self.free_status


class WindowsSignerCapabilityTests(unittest.TestCase):
    def test_hardware_report_is_not_attestation(self):
        provider = Provider()
        result = cap.probe(provider)
        self.assertEqual(result["status"], "P256_PROVIDER_REPORTED_ONLY")
        self.assertTrue(result["hardware_reported"])
        self.assertFalse(result["software_reported"])
        self.assertEqual(result["algorithm_status"], {"ECDSA_P256": "00000000", "RSA": "00000000"})
        self.assertEqual(provider.calls, [("open", cap.PROVIDER), ("implementation", 42),
                                         ("supports", 42, "ECDSA_P256"), ("supports", 42, "RSA"), ("free", 42)])
        for key in ("key_created", "attestation_verified",
                    "independent_owner_control_verified", "live_acceptance"):
            self.assertIs(result[key], False)

    def test_missing_provider_does_not_query_or_free(self):
        provider = Provider(open_status=0x80090029)
        result = cap.probe(provider)
        self.assertEqual(result["open_status"], "80090029")
        self.assertEqual(result["status"], "CAPABILITY_UNAVAILABLE")
        self.assertEqual(provider.calls, [("open", cap.PROVIDER)])

    def test_fail_closed_on_unverified_or_conflicting_capabilities(self):
        for kwargs in ({"flags": 0}, {"flags": 2}, {"flags": 3},
                       {"flags": None}, {"flags": True},
                       {"property_status": 1}, {"p256_status": -2146893815},
                       {"free_status": 1}):
            with self.subTest(kwargs=kwargs):
                provider = Provider(**kwargs)
                result = cap.probe(provider)
                self.assertEqual(result["status"], "CAPABILITY_UNAVAILABLE")
                self.assertFalse(result["live_acceptance"])
                self.assertEqual(provider.calls[-1], ("free", 42))

    def test_provider_is_released_on_exception(self):
        provider = Provider()
        with patch.object(provider, "supports", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                cap.probe(provider)
        self.assertEqual(provider.calls[-1], ("free", 42))

    def test_non_windows_cli_has_no_native_access(self):
        with patch.object(cap.sys, "platform", "linux"), patch.object(cap, "WindowsCng") as native:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cap.main(), 2)
            native.assert_not_called()
            result = json.loads(out.getvalue())
            self.assertFalse(result["live_acceptance"])
            self.assertFalse(result["attestation_verified"])

    def test_windows_cli_fixture_status(self):
        with patch.object(cap.sys, "platform", "win32"), patch.object(cap, "WindowsCng", return_value=Provider()):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cap.main(), 0)
            self.assertEqual(json.loads(out.getvalue())["status"], "P256_PROVIDER_REPORTED_ONLY")


if __name__ == "__main__":
    unittest.main()
