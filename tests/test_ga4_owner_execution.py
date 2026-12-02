"""End-to-end owner candidate tests: synthetic profiles, browser and responses."""
import copy
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from marketing_engine import ga4_owner_execution as x
from marketing_engine import ga4_owner_pilot as p, ga4_release_guard as g
from marketing_engine import current_profile_ga4 as pilot
from marketing_engine.core import Blocked, canonical, sha
from test_current_profile_ga4 import POLICY, REPLY

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
except ImportError:
    rsa = None

COMMIT = "1" * 40
QA = "2" * 64
RUNTIME = "3" * 64
CLIENT = "123456-fixture.apps.googleusercontent.com"
SUBJECT = "synthetic-subject"
TOKEN = "synthetic-access-token"


def fixture():
    plan, digest = pilot.build_scope(POLICY)
    ctx = {"policy": copy.deepcopy(POLICY), "plan": plan, "document": {
        "installed": {"client_id": CLIENT, "client_secret": "synthetic-secret"}},
        "scope_sha256": digest, "binding_sha256": "4"*64, "risk_sha256": "5"*64,
        "config_sha256": "6"*64, "oauth_document_sha256": "7"*64}
    evidence = {"commit": COMMIT, "automated_code_qa": "PASS",
                "review_policy": "OWNER_CI_ONLY", "code_review": "NOT_REQUIRED_OWNER_POLICY",
                "evidence_sha256": QA}
    now = int(time.time())
    accept = {"schema_version": 1, "commit": COMMIT, "qa_sha256": QA,
              "runtime_sha256": RUNTIME, "project_id": POLICY["project_id"],
              "project_number": "123456", "subject_sha256": g.subject_digest(SUBJECT),
              "project_evidence_sha256": "8"*64, "principal_evidence_sha256": "9"*64,
              "property_role_evidence_sha256": "a"*64, "hsm_key_evidence_sha256": "d"*64,
              "runtime_acceptance_sha256": "b"*64, "live_risk_acceptance_sha256": "c"*64,
              "issued_at": now, "expires_at": now+1200, "max_reports": 1}
    for name in ("scope_sha256", "binding_sha256", "risk_sha256",
                 "config_sha256", "oauth_document_sha256"):
        accept[name] = ctx[name]
    return ctx, evidence, accept


class OwnerExecutionBoundaryTests(unittest.TestCase):
    def test_disabled_before_any_local_io_or_google(self):
        with patch.object(pilot, "profile_root") as root, \
             patch.object(x.qa, "inspect_main") as qa, patch.object(g, "get_code") as code, \
             patch.object(pilot, "request_json") as req:
            with self.assertRaisesRegex(Blocked, "OWNER_PILOT_LIVE_NOT_RELEASED"):
                x.run_owner()
            root.assert_not_called()
            qa.assert_not_called()
            code.assert_not_called()
            req.assert_not_called()

    def test_unprovisioned_technical_authority_cannot_run(self):
        with self.assertRaisesRegex(Blocked, "OWNER_TECHNICAL_ACCEPTANCE_NOT_PROVISIONED"):
            x.verified_acceptance()
        ctx, evidence, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as s:
            root = Path(tmp)
            (root / "STOP_ALL_READS.flag").touch()
            for obj, name, val in ((p, "OWNER_PILOT_LIVE_RELEASED", True),
                    (pilot, "owner_terminal_ready", True), (p, "require_launcher", None),
                    (pilot, "profile_root", root), (x.qa, "detached_commit", COMMIT),
                    (x.qa, "inspect_main", evidence), (p, "bound_context", ctx),
                    (p, "runtime_digest", RUNTIME)):
                if name == "OWNER_PILOT_LIVE_RELEASED":
                    s.enter_context(patch.object(obj, name, val))
                else:
                    s.enter_context(patch.object(obj, name, return_value=val))
            code = s.enter_context(patch.object(g, "get_code"))
            req = s.enter_context(patch.object(pilot, "request_json"))
            ask = s.enter_context(patch("builtins.input"))
            with self.assertRaisesRegex(Blocked, "ACCEPTANCE_NOT_PROVISIONED"):
                x.run_owner()
            code.assert_not_called()
            req.assert_not_called()
            ask.assert_not_called()
            self.assertTrue((root / "STOP_ALL_READS.flag").exists())
            self.assertFalse((root / g.ATTEMPT_NAME).exists())

    def test_exact_technical_acceptance_bindings(self):
        ctx, evidence, a = fixture()
        self.assertEqual(x.validate_acceptance(a, COMMIT, evidence, ctx, RUNTIME), sha(a))
        for field in ("commit", "qa_sha256", "runtime_sha256", "scope_sha256",
                      "binding_sha256", "risk_sha256", "config_sha256",
                      "oauth_document_sha256", "project_id", "project_number",
                      "project_evidence_sha256", "principal_evidence_sha256",
                      "property_role_evidence_sha256", "hsm_key_evidence_sha256",
                      "runtime_acceptance_sha256", "live_risk_acceptance_sha256", "max_reports"):
            mutated = dict(a, **{field: "wrong"})
            with self.subTest(field=field), self.assertRaises(Blocked):
                x.validate_acceptance(mutated, COMMIT, evidence, ctx, RUNTIME)
        with self.assertRaisesRegex(Blocked, "EXPIRED"):
            x.validate_acceptance(a, COMMIT, evidence, ctx, RUNTIME, now=a["expires_at"])
        with self.assertRaisesRegex(Blocked, "QA_NOT_CLEAR"):
            x.validate_acceptance(a, COMMIT, dict(evidence, automated_code_qa="BLOCKED"), ctx, RUNTIME)

    def test_challenge_is_exact_and_short_lived(self):
        _, _, a = fixture()
        snap = {"mode": x.MODE, "max_reports": 1, "scope_sha256": "a"*64,
                "acceptance_valid_until": a["expires_at"]}
        now = a["issued_at"]
        intent = x.challenge(snap, a, now=now)
        answer = "AUTHORIZE READ " + sha(intent)
        self.assertEqual(x.confirm(intent, answer, snap, now=now), sha(intent))
        self.assertEqual(intent["expires_at"], now+x.MAX_TTL)
        near = dict(snap, acceptance_valid_until=now+1)
        short = x.challenge(near, a, now=now)
        self.assertEqual(short["expires_at"], now+1)
        with self.assertRaisesRegex(Blocked, "INTENT_EXPIRED"):
            x.confirm(short, "AUTHORIZE READ "+sha(short), near, now=now+1)
        for deadline in (now, now-1, a["expires_at"]+1, None, True):
            with self.subTest(deadline=deadline), self.assertRaisesRegex(Blocked, "ACCEPTANCE_EXPIRED"):
                x.challenge(dict(snap, acceptance_valid_until=deadline), a, now=now)
        for fresh, response, t in ((dict(snap, scope_sha256="b"*64), answer, now),
                                  (snap, "wrong", now), (snap, answer, now-1),
                                  (snap, answer, intent["expires_at"])):
            with self.assertRaises(Blocked):
                x.confirm(intent, response, fresh, now=t)


@unittest.skipUnless(rsa is not None, "Optional cryptography dependency unavailable")
class OwnerExecutionCryptoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        n = cls.key.public_key().public_numbers()
        cls.jwks = {"keys": [{"kid": "fixture", "alg": "RS256", "kty": "RSA", "use": "sig",
                              "n": g.b64url(n.n.to_bytes(256, "big")),
                              "e": g.b64url(n.e.to_bytes(3, "big"))}]}

    def sign(self, nonce, *, wrong_subject=False, wrong_nonce=False, wrong_signature=False):
        now = int(time.time())
        head = g.b64url(canonical({"alg": "RS256", "kid": "fixture", "typ": "JWT"}))
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT, "azp": CLIENT,
                  "iat": now, "exp": now+300, "nonce": "wrong" if wrong_nonce else nonce,
                  "sub": "wrong-subject" if wrong_subject else SUBJECT,
                  "at_hash": g.b64url(hashlib.sha256(TOKEN.encode()).digest()[:16])}
        payload = g.b64url(canonical(claims))
        sig = self.key.sign((head+"."+payload).encode("ascii"),
                            padding.PKCS1v15(), hashes.SHA256())
        if wrong_signature:
            sig = bytes([sig[0]^1])+sig[1:]
        return head+"."+payload+"."+g.b64url(sig)

    def execute(self, scenario=None, expected=None):
        ctx, evidence, accept = fixture()
        calls, queries, identity_calls, callback_polls = [], [], [], []
        drift = {"context": False, "runtime": False, "acceptance": False}
        # Controlled clock, never touch the OS clock or real provider.
        clock = [accept["issued_at"]]
        deadline = accept["issued_at"]+30 if scenario and scenario.startswith("expire_") else accept["expires_at"]
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as s:
            root = Path(tmp)
            stop = root / "STOP_ALL_READS.flag"
            stop.write_bytes(b"fixture operator stop")
            class FixtureServer:
                server_port = 12345
                outcome = None
                def __enter__(self):
                    if scenario == "acceptance_before_browser":
                        drift["acceptance"] = True
                    if scenario == "context_before_browser":
                        drift["context"] = True
                    return self
                def __exit__(self, *exc): return False
                def handle_request(self):
                    callback_polls.append(1)
                    if scenario == "acceptance_during_wait" and len(callback_polls) == 1:
                        drift["acceptance"] = True
                        return
                    self.outcome = ("accepted", "fixture-code")
            def fake_browser(url, new=2):
                self.assertEqual(urlsplit(url).scheme + "://" + urlsplit(url).netloc + urlsplit(url).path,
                                 g.AUTH_URL)
                q = parse_qs(urlsplit(url).query)
                self.assertEqual(set(q["scope"][0].split()), set(pilot.SCOPE))
                self.assertEqual(q["access_type"], ["online"])
                self.assertEqual(q["code_challenge_method"], ["S256"])
                self.assertEqual(q["client_id"], [CLIENT])
                self.assertEqual(q["redirect_uri"], ["http://127.0.0.1:12345/"])
                self.assertNotIn("client_secret", q)
                queries.append(q)
                if scenario == "stop_browser": stop.write_bytes(b"new operator stop")
                if scenario == "expire_browser": clock[0] = deadline
                if scenario == "acceptance_browser": drift["acceptance"] = True
                return True
            def request(opener, req, timeout=30):
                calls.append(req)
                if req.full_url == g.TOKEN_URL:
                    self.assertEqual(req.get_method(), "POST")
                    body = parse_qs(req.data.decode())
                    self.assertEqual(body["grant_type"], ["authorization_code"])
                    self.assertEqual(body["code"], ["fixture-code"])
                    self.assertEqual(g.challenge(body["code_verifier"][0]), queries[0]["code_challenge"][0])
                    self.assertFalse((root / p.REPORT_NAME).exists())
                    if scenario == "context_drift": drift["context"] = True
                    if scenario == "acceptance_token": drift["acceptance"] = True
                    grant = {"access_token": TOKEN, "token_type": "Bearer",
                             "id_token": self.sign(queries[0]["nonce"][0],
                                wrong_subject=scenario=="wrong_subject",
                                wrong_nonce=scenario=="wrong_nonce",
                                wrong_signature=scenario=="wrong_signature"),
                             "scope": " ".join(sorted(pilot.SCOPE)), "refresh_token": "fixture-refresh"}
                    if scenario == "wrong_scope": grant["scope"] = "https://www.googleapis.com/auth/analytics"
                    return grant
                self.assertEqual(req.full_url, ctx["plan"].url)
                self.assertEqual(req.get_method(), "POST")
                self.assertEqual(req.get_header("Authorization"), "Bearer "+TOKEN)
                self.assertEqual(json.loads(req.data), ctx["plan"].body)
                self.assertTrue((root / p.REPORT_NAME).exists())
                if scenario == "report_timeout": raise TimeoutError("fixture")
                if scenario == "stop_report": stop.write_bytes(b"new operator stop")
                if scenario == "expire_report": clock[0] = deadline
                if scenario == "report_tamper": (root/p.REPORT_NAME).write_bytes(b"tampered")
                if scenario == "runtime_drift": drift["runtime"] = True
                if scenario == "acceptance_report": drift["acceptance"] = True
                data = copy.deepcopy(REPLY)
                if scenario == "wrong_timezone": data["metadata"]["timeZone"] = "Asia/Tokyo"
                return data
            def identity_request(opener, req, timeout=30):
                self.assertIsNone(req.get_header("Authorization"))
                identity_calls.append(req.full_url)
                if req.full_url == g.DISCOVERY:
                    if scenario == "stop_discovery": stop.write_bytes(b"new operator stop")
                    if scenario == "expire_discovery": clock[0] = deadline
                    if scenario == "acceptance_discovery": drift["acceptance"] = True
                    return {"issuer": "https://accounts.google.com", "authorization_endpoint": g.AUTH_URL,
                            "token_endpoint": g.TOKEN_URL, "jwks_uri": g.JWKS}
                self.assertEqual(req.full_url, g.JWKS)
                if scenario == "acceptance_jwks": drift["acceptance"] = True
                return copy.deepcopy(self.jwks)
            def answer(prompt):
                if prompt.startswith("Enter AUTHORIZE READ "):
                    if scenario == "cancel_owner": return ""
                    if scenario == "changed_stop": stop.write_bytes(b"new operator stop")
                    return prompt.split(" or cancel:")[0].removeprefix("Enter ")
                self.assertTrue(prompt.startswith("After the authorized stop transition, enter CONTINUE "))
                self.assertTrue(stop.exists())
                self.assertTrue((root/g.ATTEMPT_NAME).exists())
                self.assertTrue((root/g.LEASE_NAME).exists())
                if scenario == "cancel_transition": return ""
                if scenario != "stop_not_cleared":
                    stop.unlink()  # synthetic operator transition in temp directory only
                return prompt.split(" or cancel:")[0].split("enter ", 1)[1]
            def read_context(_):
                out = copy.deepcopy(ctx)
                if drift["context"]: out["scope_sha256"] = "f"*64
                return out
            s.enter_context(patch.object(p, "OWNER_PILOT_LIVE_RELEASED", True))
            for obj, name, value in ((pilot, "owner_terminal_ready", True),
                    (p, "require_launcher", None), (pilot, "profile_root", root),
                    (x.qa, "detached_commit", COMMIT), (x.qa, "inspect_main", evidence)):
                s.enter_context(patch.object(obj, name, return_value=value))
            def read_acceptance(*args, **kwargs):
                # Model a validly signed replacement or withdrawn evidence.
                # No production key, actual file or provider is used.
                if drift["acceptance"]:
                    if scenario == "acceptance_discovery":
                        raise Blocked("OWNER_ACCEPTANCE_EVIDENCE_CHANGED")
                    return dict(accept, principal_evidence_sha256="e"*64), deadline
                return accept, deadline
            s.enter_context(patch.object(x, "verified_acceptance", side_effect=read_acceptance))
            s.enter_context(patch.object(p, "bound_context", side_effect=read_context))
            s.enter_context(patch.object(p, "runtime_digest", side_effect=lambda _: "d"*64 if drift["runtime"] else RUNTIME))
            s.enter_context(patch.object(g, "CallbackServer", return_value=FixtureServer()))
            s.enter_context(patch.object(g.webbrowser, "open", side_effect=fake_browser))
            s.enter_context(patch.object(g, "request_json", side_effect=identity_request))
            s.enter_context(patch.object(pilot, "request_json", side_effect=request))
            s.enter_context(patch.object(x, "build_opener", return_value=object()))
            real_request = x.Request
            def build_request(url, *args, **kwargs):
                req = real_request(url, *args, **kwargs)
                if scenario == "acceptance_before_report" and url == ctx["plan"].url:
                    drift["acceptance"] = True
                return req
            s.enter_context(patch.object(x, "Request", side_effect=build_request))
            s.enter_context(patch.object(x.time, "time", side_effect=lambda: clock[0]))
            s.enter_context(patch("builtins.input", side_effect=answer))
            s.enter_context(patch("builtins.print"))
            if expected is None:
                result = x.run_owner()
                self.assertTrue(stop.exists())
                with self.assertRaisesRegex(Blocked, "ALREADY_USED"):
                    x.run_owner()
            else:
                with self.assertRaises(expected):
                    x.run_owner()
                result = None
            self.assertTrue(stop.exists())
            if scenario in ("stop_browser", "stop_discovery", "stop_report", "changed_stop"):
                self.assertEqual(stop.read_bytes(), b"new operator stop")
            if scenario in ("cancel_owner", "changed_stop"):
                self.assertFalse((root/g.ATTEMPT_NAME).exists())
                self.assertFalse((root/g.LEASE_NAME).exists())
            else:
                self.assertTrue((root/g.ATTEMPT_NAME).exists())
                self.assertTrue((root/g.LEASE_NAME).exists())
            report_count = sum(r.full_url == ctx["plan"].url for r in calls)
            # The reservation remains consumed if authorization is withdrawn
            # after preparation, even though no actual report was sent.
            self.assertEqual((root/p.REPORT_NAME).exists(),
                             report_count == 1 or scenario == "acceptance_before_report")
            if scenario == "acceptance_during_wait":
                self.assertEqual(len(callback_polls), 1)
            self.assertLessEqual(report_count, 1)
            return result, len(calls), len(identity_calls), len(queries)

    def test_signed_identity_exact_report_and_replay(self):
        out, requests, identity, browser = self.execute()
        self.assertEqual((requests, identity, browser), (2, 2, 1))
        self.assertEqual(out["summary"]["sessions"], 120)
        self.assertEqual(out["summary"]["active_users"], 95)
        self.assertEqual(out["summary"]["key_events"], 8.5)
        self.assertFalse(out["tokens_persisted"])
        self.assertFalse(out["live_write_allowed"])
        self.assertNotIn(TOKEN, json.dumps(out))
        self.assertNotIn("fixture-refresh", json.dumps(out))

    def test_owner_cancel_or_changed_stop_prevents_any_request(self):
        for scenario in ("cancel_owner", "changed_stop", "cancel_transition", "stop_not_cleared"):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, Blocked)[1:], (0, 0, 0))

    def test_new_stop_prevents_next_network_stage(self):
        for scenario, expected in (("stop_browser", (0,0,1)), ("stop_discovery", (1,1,1)),
                                   ("stop_report", (2,2,1))):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, Blocked)[1:], expected)

    def test_observation_deadline_blocks_next_stage_and_disclosure(self):
        for scenario, expected in (("expire_browser", (0,0,1)),
                                   ("expire_discovery", (1,1,1)),
                                   ("expire_report", (2,2,1))):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, Blocked)[1:], expected)

    def test_changed_evidence_blocks_every_following_network_stage(self):
        for scenario, expected in (("acceptance_before_browser", (0,0,0)),
                                   ("context_before_browser", (0,0,0)),
                                   ("acceptance_during_wait", (0,0,1)),
                                   ("acceptance_before_report", (1,2,1)),
                                   ("acceptance_browser", (0,0,1)),
                                   ("acceptance_token", (1,0,1)),
                                   ("acceptance_discovery", (1,1,1)),
                                   ("acceptance_jwks", (1,2,1)),
                                   ("acceptance_report", (2,2,1))):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, Blocked)[1:], expected)

    def test_wrong_scope_signature_nonce_or_subject_never_reports(self):
        for scenario in ("wrong_scope", "wrong_subject", "wrong_nonce", "wrong_signature"):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, Blocked)[1], 1)

    def test_drift_timeout_and_invalid_report_never_retries_or_outputs(self):
        for scenario, error, count in (("context_drift", Blocked, 1), ("runtime_drift", Blocked, 2),
                                       ("report_tamper", Blocked, 2), ("wrong_timezone", Blocked, 2),
                                       ("report_timeout", TimeoutError, 2)):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.execute(scenario, error)[1], count)
