"""Owner challenge and crash-safe stopped reservation, synthetic only."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import ga4_owner_pilot as p, ga4_release_guard as g
from marketing_engine.core import Blocked, sha
from test_ga4_owner_release import COMMIT, TREE, pr, run, jobs

NOW = 1795992000
SNAP = {"mode": p.MODE, "max_reports": 1, "technical_release": "BLOCKED",
        "scope_sha256": "a" * 64}
def intent():
    i = p.challenge(copy.deepcopy(SNAP), NOW)
    return i, "AUTHORIZE " + sha(i)

class OwnerPilotTests(unittest.TestCase):
    def test_ci_only_no_review_request(self):
        class Fixture:
            def get(self, path):
                if path == "/pulls/3": return pr()
                if path.startswith("/commits/"): return {"sha": COMMIT, "commit": {"tree": {"sha": TREE}}}
                if path.startswith("/git/trees/"): return {"sha": TREE}
                if path.startswith("/actions/runs?"): return {"total_count": 1, "workflow_runs": [run()]}
                if "/jobs?" in path: return jobs()
                if path.startswith("/actions/runs/"): return run()
                raise AssertionError("Unexpected API call: " + path)
        with patch.object(p.qa, "remote_files", return_value=(TREE, {})), patch.object(p.qa, "check_source", return_value={"files": 1}):
            result = p.qa.inspect(COMMIT, api=Fixture(), require_review=False)
        self.assertEqual(result["automated_code_qa"], "PASS")
        self.assertEqual(result["code_review"], "NOT_REQUIRED_OWNER_POLICY")
        self.assertEqual(result["technical_release"], "BLOCKED")

    def test_risk_binding_is_not_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = "ga4-same-user-risk-acceptance-20260101.json"
            risk = {"schema_version": 1, "record_type": "RISK_ACCEPTANCE_ONLY_NOT_RELEASE",
                    "repository": "Yolol100/MarketingEngine",
                    "same_user_process_memory_risk_accepted": True, "same_user_isolation_provided": False,
                    "device": "MSI", "candidate_commit": COMMIT,
                    "technical_release": "BLOCKED", "oauth_authorized": False, "max_reports": 1}
            raw = json.dumps(risk).encode()
            (root / name).write_bytes(raw)
            binding = {"schema_version": 1, "record_type": "SCOPE_BINDING_ONLY_NOT_RELEASE",
                       "risk_file": name, "risk_sha256": hashlib.sha256(raw).hexdigest(),
                       "scope_sha256": "1"*64, "config_sha256": "2"*64, "oauth_document_sha256": "3"*64}
            self.assertEqual(p.check_risk(root, binding), binding["risk_sha256"])
            (root / name).write_bytes(raw + b" ")
            with self.assertRaisesRegex(Blocked, "RISK_ACCEPTANCE_INVALID"):
                p.check_risk(root, binding)
            with self.assertRaisesRegex(Blocked, "SCOPE_BINDING_INVALID"):
                p.check_risk(root, dict(binding, risk_file="../" + name))

    def test_confirmation_exact_context_and_expiry(self):
        i, answer = intent()
        self.assertEqual(p.verify_confirmation(i, answer, SNAP, NOW), sha(i))
        for current, text, now in ((SNAP, "wrong", NOW),
                                    (dict(SNAP, scope_sha256="b"*64), answer, NOW),
                                    (SNAP, answer, NOW+300), (SNAP, answer, NOW-1)):
            with self.assertRaises(Blocked):
                p.verify_confirmation(i, text, current, now)

    def test_stop_stays_until_reservation_and_one_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stop = root / "STOP_ALL_READS.flag"
            stop.write_bytes(b"operator stop")
            i, answer = intent()
            with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW) as lease:
                self.assertEqual(stop.read_bytes(), b"operator stop")
                self.assertTrue((root / g.ATTEMPT_NAME).exists())
                self.assertTrue((root / g.LEASE_NAME).exists())
                with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
                    lease.claim_report(now=NOW)
                # Synthetic operator transition only.
                stop.unlink()
                lease.claim_report(now=NOW)
                with self.assertRaisesRegex(Blocked, "REPORT_ALREADY_CLAIMED"):
                    lease.claim_report(now=NOW)
                stop.write_bytes(b"new operator stop")
                with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
                    lease.check(now=NOW)
            self.assertEqual(stop.read_bytes(), b"new operator stop")
            with self.assertRaisesRegex(Blocked, "LEASE_INACTIVE"):
                lease.check(now=NOW)
            with self.assertRaisesRegex(Blocked, "ALREADY_USED"):
                with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW):
                    self.fail("replay")

    def test_no_stop_no_reservation_wrong_confirmation_no_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            i, answer = intent()
            with self.assertRaisesRegex(Blocked, "STOP_REQUIRED"):
                with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW): pass
            self.assertFalse((root / g.ATTEMPT_NAME).exists())
            (root / "STOP_ALL_READS.flag").touch()
            with self.assertRaisesRegex(Blocked, "CONSENT_DENIED"):
                with p.reserve_before_stop_transition(root, i, "wrong", SNAP, now=NOW): pass
            self.assertFalse((root / g.ATTEMPT_NAME).exists())

    def test_prelease_failure_consumes_attempt_stop_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stop = root / "STOP_ALL_READS.flag"
            stop.write_bytes(b"operator stop")
            i, answer = intent()
            original = p.exclusive_record
            def fail(root, name, content):
                if name == g.LEASE_NAME: raise OSError("fixture")
                return original(root, name, content)
            with patch.object(p, "exclusive_record", side_effect=fail), self.assertRaises(OSError):
                with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW): pass
            self.assertTrue((root / g.ATTEMPT_NAME).exists())
            self.assertFalse((root / g.LEASE_NAME).exists())
            self.assertEqual(stop.read_bytes(), b"operator stop")
            with self.assertRaisesRegex(Blocked, "ALREADY_USED"):
                with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW): pass

    def test_hard_exit_before_and_after_stop_transition(self):
        for clear in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                stop = root / "STOP_ALL_READS.flag"
                stop.write_bytes(b"operator stop")
                child = (
                    "import os,sys; from pathlib import Path; "
                    "from marketing_engine import ga4_owner_pilot as p; from marketing_engine.core import sha\n"
                    "r=Path(sys.argv[1]); s={'mode':p.MODE,'max_reports':1,'technical_release':'BLOCKED'}; i=p.challenge(s)\n"
                    "with p.reserve_before_stop_transition(r,i,'AUTHORIZE '+sha(i),s):\n"
                    " if sys.argv[2]=='1': (r/'STOP_ALL_READS.flag').unlink()\n"
                    " os._exit(73)\n"
                )
                result = subprocess.run([sys.executable, "-B", "-c", child, tmp, str(int(clear))],
                                        cwd=g.ROOT, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 73, result.stderr)
                self.assertTrue((root / g.ATTEMPT_NAME).exists())
                self.assertTrue((root / g.LEASE_NAME).exists())
                self.assertEqual(stop.exists(), not clear)
                g.rearm_stop(root)
                i, answer = intent()
                with self.assertRaisesRegex(Blocked, "ALREADY_USED"):
                    with p.reserve_before_stop_transition(root, i, answer, SNAP, now=NOW): pass

    def test_snapshot_rejects_scope_config_and_oauth_drift(self):
        evidence = {"commit": COMMIT, "automated_code_qa": "PASS",
                    "review_policy": "OWNER_CI_ONLY", "code_review": "NOT_REQUIRED_OWNER_POLICY",
                    "evidence_sha256": "f"*64}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "STOP_ALL_READS.flag").touch()
            cfg = {"live_reads_enabled": False}
            doc = {"installed": {"client_id": "synthetic"}}
            policy = {"project_id": "synthetic"}
            binding = {"scope_sha256": "a"*64, "config_sha256": sha(cfg),
                       "oauth_document_sha256": sha(doc)}
            with patch.object(p.gate, "audit_profile"), patch.object(p, "load_config", return_value=(root/"clients.json", cfg)), \
                 patch.object(p, "private_document", return_value=(binding, "c"*64)), patch.object(p, "check_risk", return_value="d"*64), \
                 patch.object(p.pilot, "read_local", side_effect=lambda x: policy if x.name == p.pilot.POLICY_NAME else doc), \
                 patch.object(p.pilot, "build_scope", return_value=(None, "a"*64)), patch.object(p.gate, "inspect_desktop_client"), \
                 patch.object(p, "runtime_digest", return_value="e"*64):
                snap = p.snapshot(root, COMMIT, evidence)
                self.assertEqual(snap["scope_sha256"], binding["scope_sha256"])
                self.assertEqual(snap["technical_release"], "BLOCKED")
                for field in ("scope_sha256", "config_sha256", "oauth_document_sha256"):
                    original = binding[field]
                    binding[field] = "0"*64
                    with self.assertRaisesRegex(Blocked, "SCOPE_DRIFT"):
                        p.snapshot(root, COMMIT, evidence)
                    binding[field] = original
                with self.assertRaisesRegex(Blocked, "QA_NOT_CLEAR"):
                    p.snapshot(root, COMMIT, dict(evidence, automated_code_qa="BLOCKED"))
                (root / g.ATTEMPT_NAME).touch()
                with self.assertRaisesRegex(Blocked, "ALREADY_USED"):
                    p.snapshot(root, COMMIT, evidence)

    def test_exact_crypto_version_encoding(self):
        actual = (0x30500090, "OpenSSL 3.5.9 29 Sep 2026",
                  0x40000030, "OpenSSL 4.0.3 29 Sep 2026")
        p.verify_crypto_versions(*actual)
        for index, changed in ((0, 0x30500080), (0, 0x305000a0),
                               (1, "OpenSSL 3.5.90 fixture"), (1, "OpenSSL 3.5.9-dev fixture"),
                               (2, 0x40000040), (3, "OpenSSL 4.0.30 fixture"),
                               (3, None)):
            args = list(actual)
            args[index] = changed
            with self.subTest(index=index, changed=changed), self.assertRaisesRegex(
                    Blocked, "CRYPTO_RUNTIME_MISMATCH"):
                p.verify_crypto_versions(*args)

    def test_no_live_route_or_transport(self):
        self.assertFalse(p.OWNER_PILOT_LIVE_RELEASED)
        self.assertFalse(p.pilot.CURRENT_PROFILE_GA4_RELEASED)
        self.assertFalse(p.transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(p.provider_validation.VALIDATION_TRANSPORT_RELEASED)
