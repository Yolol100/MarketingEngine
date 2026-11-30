"""Offline only: release-bound identity, signatures, runtime drift and replay."""
import base64
import copy
import hashlib
import tempfile
import subprocess
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from marketing_engine import ga4_release_guard as g
from marketing_engine.core import Blocked, canonical, sha

try:
    from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
    from cryptography.hazmat.primitives import hashes, serialization
except ImportError:
    ed25519 = None

NOW = 1795992000
PROJECT = "synthetic-project"
DOC = {"installed": {"project_id": PROJECT, "client_id": "123456-fixture.apps.googleusercontent.com",
    "client_secret": "fixture-only", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": g.TOKEN_URL, "redirect_uris": ["http://localhost"]}}
CFG = {"schema_version": 1, "live_reads_enabled": False, "clients": {"example": {"ga4_property_id": "0"}}}
SCOPE = "1" * 64
SUB = "fixture-subject-123"
NONCE = "a" * 43
TOKEN = "fixture-access-token"


def approval():
    return {"schema_version": 2, "approval_id": "a" * 32, "scope_sha256": SCOPE,
        "config_sha256": sha(CFG), "oauth_client_sha256": g.digest_text(DOC["installed"]["client_id"]),
        "oauth_document_sha256": sha(DOC), "project_evidence_sha256": "2" * 64,
        "project_id": PROJECT, "project_number": "123456",
        "subject_sha256": g.subject_digest(SUB), "principal_evidence_sha256": "3" * 64,
        "review_evidence_sha256": "4" * 64, "commit": "5" * 40, "runtime_sha256": "6" * 64,
        "issued_at": NOW, "expires_at": NOW + 900, "identity_scope_approved": True,
        "same_user_risk_accepted": True, "max_reports": 1}


class ReleaseGateTests(unittest.TestCase):
    def test_unprovisioned_trust_anchor_blocks(self):
        self.assertIsNone(g.TRUSTED_REVIEWER_KEY)
        with self.assertRaisesRegex(Blocked, "TRUST_ANCHOR_NOT_PROVISIONED"):
            g.verify_approval(approval(), SCOPE, CFG, DOC, PROJECT, now=NOW)

    def test_runtime_fingerprint_rejects_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "file.py").write_text("x=1", encoding="utf-8")
            before = g.inventory_digest([("fixture", root, set())])
            (root / "file.py").write_text("x=2", encoding="utf-8")
            self.assertNotEqual(before, g.inventory_digest([("fixture", root, set())]))
            with patch.object(g, "runtime_digest", return_value="a"*64):
                with self.assertRaisesRegex(Blocked, "GA4_RUNTIME_DRIFT"):
                    g.verify_runtime(approval())

    def test_one_shot_success_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with g.single_run(root, SCOPE):
                g.verify_lease(root, SCOPE)
                with self.assertRaisesRegex(Blocked, "GA4_ALREADY_CONSUMED"):
                    with g.single_run(root, "9"*64):
                        self.fail("concurrent reservation entered")
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())
            with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
                with g.single_run(root, SCOPE):
                    self.fail("stop bypassed")
            (root / "STOP_ALL_READS.flag").unlink()
            with self.assertRaisesRegex(Blocked, "GA4_ALREADY_CONSUMED"):
                with g.single_run(root, SCOPE):
                    self.fail("replayed reservation entered")

    def test_failure_cancel_and_incomplete_lease(self):
        for exc in (Blocked("FIXTURE"), TimeoutError(), KeyboardInterrupt()):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with self.assertRaises(type(exc)):
                    with g.single_run(root, SCOPE):
                        raise exc
                self.assertTrue((root / "STOP_ALL_READS.flag").exists())
                g.verify_lease(root, SCOPE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / g.LEASE_NAME).touch()
            with self.assertRaisesRegex(Blocked, "GA4_ALREADY_CONSUMED"):
                with g.single_run(root, SCOPE):
                    self.fail("incomplete crash record reused")

    def test_lease_tamper_and_preserve_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with g.single_run(root, SCOPE):
                (root / g.LEASE_NAME).write_text("tampered", encoding="ascii")
                with self.assertRaisesRegex(Blocked, "GA4_LEASE_CHANGED"):
                    g.verify_lease(root, SCOPE)
                (root / "STOP_ALL_READS.flag").write_bytes(b"operator stop")
            self.assertEqual((root / "STOP_ALL_READS.flag").read_bytes(), b"operator stop")

    def test_live_attempt_rearms_on_success_and_all_failure_types(self):
        for exc in (None, Blocked("PRELEASE_FIXTURE"), TimeoutError(), KeyboardInterrupt()):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                if exc is None:
                    with g.live_attempt(root):
                        self.assertFalse((root / "STOP_ALL_READS.flag").exists())
                else:
                    with self.subTest(exc=type(exc).__name__), self.assertRaises(type(exc)):
                        with g.live_attempt(root):
                            raise exc
                marker = root / "STOP_ALL_READS.flag"
                self.assertTrue(marker.is_file())
                self.assertEqual(marker.read_bytes(), b"GA4_ONE_SHOT_STOPPED\n")

    def test_hard_exit_before_lease_prevents_reentry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = (
                "import os, sys; from pathlib import Path; "
                "from marketing_engine.ga4_release_guard import live_attempt\n"
                "with live_attempt(Path(sys.argv[1])): os._exit(73)"
            )
            result = subprocess.run([sys.executable, "-B", "-c", child, tmp],
                                    cwd=g.ROOT, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 73, result.stderr)
            self.assertTrue((root / g.ATTEMPT_NAME).is_file())
            self.assertFalse((root / g.LEASE_NAME).exists())
            self.assertFalse((root / "STOP_ALL_READS.flag").exists())
            with self.assertRaisesRegex(Blocked, "GA4_ATTEMPT_ALREADY_CONSUMED"):
                with g.live_attempt(root):
                    self.fail("hard-exit attempt reused")
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())

    def test_incomplete_attempt_blocks_and_rearms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / g.ATTEMPT_NAME).touch()
            with self.assertRaisesRegex(Blocked, "GA4_ATTEMPT_ALREADY_CONSUMED"):
                with g.live_attempt(root):
                    self.fail("incomplete attempt reused")
            self.assertEqual((root / g.ATTEMPT_NAME).read_bytes(), b"")
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())

    def test_live_attempt_preserves_existing_operator_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "STOP_ALL_READS.flag"
            marker.write_bytes(b"operator stop: preserve exact bytes\r\n")
            before = marker.read_bytes()
            with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
                with g.live_attempt(root):
                    self.fail("existing operator stop must block entry")
            self.assertEqual(marker.read_bytes(), before)

    def test_live_attempt_preserves_stop_created_during_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "STOP_ALL_READS.flag"
            with g.live_attempt(root):
                marker.write_bytes(b"operator stop created during run")
            self.assertEqual(marker.read_bytes(), b"operator stop created during run")

    def test_live_attempt_rejects_checkout_as_profile(self):
        with self.assertRaisesRegex(Blocked, "PRIVATE_PATH_IN_CHECKOUT"):
            with g.live_attempt(g.ROOT):
                self.fail("repository must never be used as private profile")

    def test_acl_failure_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("clients.json","ga4-pilot.json","oauth-desktop.json",g.APPROVAL_NAME):
                (root / name).touch()
            with patch.object(g, "powershell_executable", return_value=Path("system-powershell")), \
                 patch.object(g, "local_path", side_effect=lambda p, **kw: Path(p)), \
                 patch.object(g.subprocess, "run", return_value=Mock(returncode=1, stdout=b"", stderr=b"denied")):
                with self.assertRaisesRegex(Blocked, "GA4_OPERATIONAL_ACL_BLOCKED"):
                    g.audit_profile(root)

    def test_exact_identity_scopes_only(self):
        data = {"access_token": TOKEN, "id_token": "fixture-id", "refresh_token": "fixture-refresh",
                "scope": " ".join(sorted(g.AUTH_SCOPES)), "token_type":"Bearer"}
        self.assertEqual(g.token_grant(data, g.AUTH_SCOPES), (TOKEN, "fixture-id"))
        self.assertNotIn("refresh_token", data)
        self.assertEqual(g.AUTH_SCOPES, frozenset({"openid", "email", "https://www.googleapis.com/auth/analytics.readonly"}))
        alias = " ".join(g.EMAIL_SCOPE_ALIAS if s == "email" else s for s in sorted(g.AUTH_SCOPES))
        self.assertEqual(g.token_grant(dict(data, scope=alias), g.AUTH_SCOPES), (TOKEN, "fixture-id"))
        for scope in ("openid", "openid https://www.googleapis.com/auth/analytics.readonly",
                      " ".join(sorted(g.AUTH_SCOPES)) + " profile",
                      " ".join(sorted(g.AUTH_SCOPES)) + " https://www.googleapis.com/auth/analytics",
                      " ".join(sorted(g.AUTH_SCOPES)) + " https://www.googleapis.com/auth/gmail.readonly"):
            with self.assertRaises(Blocked):
                g.token_grant(dict(data, scope=scope), g.AUTH_SCOPES)

    def test_authorization_url_exact_minimal_google_oidc_scopes(self):
        from urllib.parse import urlsplit, parse_qs
        with patch.object(g.webbrowser, "open", return_value=False) as browser:
            with self.assertRaisesRegex(Blocked, "OWNER_BROWSER_UNAVAILABLE"):
                g.get_code(DOC["installed"], g.AUTH_SCOPES, NONCE)
            query = parse_qs(urlsplit(browser.call_args.args[0]).query)
            self.assertEqual(query["scope"], ["openid email https://www.googleapis.com/auth/analytics.readonly"])
            self.assertEqual(query["nonce"], [NONCE])
            self.assertEqual(query["include_granted_scopes"], ["false"])
            self.assertEqual(query["code_challenge_method"], ["S256"])
        with patch.object(g.webbrowser, "open") as browser:
            with self.assertRaisesRegex(Blocked, "GA4_OIDC_SCOPE_INVALID"):
                g.get_code(DOC["installed"], g.AUTH_SCOPES | {"profile"}, NONCE)
            browser.assert_not_called()

    def test_discovery_cannot_redirect_keys(self):
        opener = Mock()
        discovery = {"issuer":"https://accounts.google.com", "authorization_endpoint":g.AUTH_URL,
                     "token_endpoint":g.TOKEN_URL, "jwks_uri":"https://example.invalid/keys"}
        with patch.object(g, "request_json", return_value=discovery) as request:
            with self.assertRaisesRegex(Blocked, "OIDC_DISCOVERY_MISMATCH"):
                g.verify_google_grant(opener, "fake", TOKEN, DOC["installed"]["client_id"], NONCE, SCOPE)
            request.assert_called_once()


@unittest.skipUnless(ed25519 is not None, "Optional cryptography dependency unavailable")
class ReleaseSignatureTests(unittest.TestCase):
    def setUp(self):
        self.signer = ed25519.Ed25519PrivateKey.generate()
        self.pub = self.signer.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def signed(self, obj):
        return dict(obj, signature_b64=base64.b64encode(self.signer.sign(canonical(obj))).decode("ascii"))

    def test_signed_client_project_scope_and_expiry(self):
        record = self.signed(approval())
        with patch.object(g, "TRUSTED_REVIEWER_KEY", self.pub):
            self.assertEqual(g.verify_approval(record, SCOPE, CFG, DOC, PROJECT, now=NOW), sha(record))
            for changed in ("client_id", "client_secret", "project_id"):
                doc = copy.deepcopy(DOC)
                doc["installed"][changed] = "654321-other.apps.googleusercontent.com" if changed=="client_id" else "changed"
                with self.subTest(changed=changed), self.assertRaises(Blocked):
                    g.verify_approval(record, SCOPE, CFG, doc, PROJECT, now=NOW)
            # A syntactically valid, freshly signed association must still
            # agree with both the approved project and exact client.
            for field, value in (("project_id", "different-project"), ("project_number", "654321")):
                with self.subTest(field=field), self.assertRaisesRegex(Blocked, "GA4_PROJECT_ASSOCIATION_MISMATCH"):
                    g.verify_approval(self.signed(dict(approval(), **{field: value})),
                                      SCOPE, CFG, DOC, PROJECT, now=NOW)
            for number in (None, True, 123456, "", "0123456", "-1", "9223372036854775808", "1"*20):
                with self.subTest(number=number), self.assertRaisesRegex(Blocked, "GA4_PROJECT_EVIDENCE_INVALID"):
                    g.verify_approval(self.signed(dict(approval(), project_number=number)),
                                      SCOPE, CFG, DOC, PROJECT, now=NOW)
            # Relabeling a local OAuth document and recomputing its digest
            # cannot substitute a different project for the signed association.
            relabeled = copy.deepcopy(DOC)
            relabeled["installed"]["project_id"] = "different-project"
            wrong = self.signed(dict(approval(), oauth_document_sha256=sha(relabeled)))
            with self.assertRaisesRegex(Blocked, "GA4_PROJECT_ASSOCIATION_MISMATCH"):
                g.verify_approval(wrong, SCOPE, CFG, relabeled, "different-project", now=NOW)
            legacy = dict(approval(), schema_version=1)
            del legacy["project_id"], legacy["project_number"]
            with self.assertRaisesRegex(Blocked, "GA4_APPROVAL_INVALID"):
                g.verify_approval(self.signed(legacy), SCOPE, CFG, DOC, PROJECT, now=NOW)
            for item in (dict(record, commit="f"*40), dict(record, subject_sha256="0"*64),
                         dict(record, project_number="654321"),
                         dict(record, identity_scope_approved=False)):
                with self.assertRaises(Blocked):
                    g.verify_approval(item, SCOPE, CFG, DOC, PROJECT, now=NOW)
            with self.assertRaises(Blocked):
                g.verify_approval(record, "f"*64, CFG, DOC, PROJECT, now=NOW)
            with self.assertRaises(Blocked):
                g.verify_approval(record, SCOPE, CFG, DOC, PROJECT, now=NOW+900)
            with self.assertRaises(Blocked):
                g.verify_approval(record, SCOPE, dict(CFG, live_reads_enabled=True), DOC, PROJECT, now=NOW)

    def test_wrong_reviewer_key(self):
        other = ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        with patch.object(g, "TRUSTED_REVIEWER_KEY", other):
            with self.assertRaisesRegex(Blocked, "GA4_APPROVAL_SIGNATURE_INVALID"):
                g.verify_approval(self.signed(approval()), SCOPE, CFG, DOC, PROJECT, now=NOW)

    def test_cryptographic_google_identity_and_negative_claims(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        numbers = private.public_key().public_numbers()
        def encint(i):
            return g.b64url(i.to_bytes((i.bit_length()+7)//8, "big"))
        jwks = {"keys":[{"kid":"fixture","kty":"RSA","alg":"RS256","use":"sig",
                         "n":encint(numbers.n), "e":encint(numbers.e)}]}
        client_id = DOC["installed"]["client_id"]
        claims = {"iss":"https://accounts.google.com", "aud":client_id, "azp":client_id,
                  "sub":SUB, "iat":NOW-10, "exp":NOW+1800, "nonce":NONCE,
                  "at_hash":g.b64url(hashlib.sha256(TOKEN.encode("ascii")).digest()[:16])}
        def jwt(payload, header=None):
            parts = g.b64url(canonical(header or {"alg":"RS256","kid":"fixture","typ":"JWT"}))+"."+g.b64url(canonical(payload))
            return parts+"."+g.b64url(private.sign(parts.encode("ascii"),padding.PKCS1v15(),hashes.SHA256()))
        def verify(token, keys=jwks):
            g.verify_id_token(token, TOKEN, client_id, NONCE, g.subject_digest(SUB), keys, now=NOW)
        valid = jwt(claims)
        verify(valid)
        for key, val in (("iss","https://example.invalid"),("aud","other-client"),("azp","other-client"),
                         ("sub","other-user"),("nonce","wrong"),("at_hash","wrong"),("exp",NOW),("iat",NOW+120)):
            with self.subTest(key=key), self.assertRaises(Blocked):
                verify(jwt(dict(claims, **{key:val})))
        with self.assertRaises(Blocked):
            verify(jwt(claims, {"alg":"none","kid":"fixture"}))
        with self.assertRaises(Blocked):
            verify(valid.rsplit(".",1)[0]+"."+g.b64url(b"\x00"*256))
        with self.assertRaises(Blocked):
            verify(valid, {"keys":[]})
