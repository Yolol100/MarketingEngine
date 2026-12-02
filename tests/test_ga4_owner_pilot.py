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
from marketing_engine import ga4_owner_release as release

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
        self.assertEqual(result["automated_code_qa"], "PASS", result)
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

    def test_private_document_uses_checked_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = root / "synthetic.json"
            doc.write_bytes(b'{"synthetic":true}')
            self.assertEqual(p.private_document(root, doc.name)[0], {"synthetic": True})
            with patch("marketing_engine.local_exports._same_open_file", return_value=False):
                with self.assertRaisesRegex(Blocked, "OWNER_PRIVATE_DOCUMENT_INVALID"):
                    p.private_document(root, doc.name)
            doc.write_bytes(b'{')
            with self.assertRaisesRegex(Blocked, "OWNER_PRIVATE_DOCUMENT_INVALID"):
                p.private_document(root, doc.name)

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
            cfg = {"live_reads_enabled": False, "clients": {
                "example": {"ga4_property_id": "123"}
            }}
            doc = {"installed": {"client_id": "synthetic"}}
            policy = {"project_id": "synthetic", "client": "pilot", "property_id": "456"}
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
                self.assertEqual(snap["registry_scope_status"], "SEPARATE_PILOT_ONLY")
                cfg["clients"]["example"]["ga4_property_id"] = "456"
                binding["config_sha256"] = sha(cfg)
                with self.assertRaisesRegex(Blocked, "REGISTRY_CROSS_CLIENT"):
                    p.snapshot(root, COMMIT, evidence)
                cfg["clients"]["example"]["ga4_property_id"] = "123"
                binding["config_sha256"] = sha(cfg)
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

    def test_registry_scope_status_separate_or_exact(self):
        policy = {"client": "pilot", "property_id": "456"}
        cases = [
            ({"other": {"ga4_property_id": "123"}}, "SEPARATE_PILOT_ONLY"),
            ({"pilot": {"public_origin": "https://example.com"}}, "REGISTRY_GA4_NOT_CONFIGURED"),
            ({"pilot": {"ga4_property_id": "456"}}, "REGISTRY_TARGET_MATCHED"),
        ]
        for clients, expected in cases:
            with self.subTest(clients=clients):
                cfg = {"clients": clients}
                original = copy.deepcopy(cfg)
                self.assertEqual(p.registry_scope_status(cfg, policy), expected)
                self.assertEqual(cfg, original)

    def test_registry_scope_status_rejects_conflicts(self):
        policy = {"client": "pilot", "property_id": "456"}
        for clients, error in [
            ({"other": {"ga4_property_id": "456"}}, "REGISTRY_CROSS_CLIENT"),
            ({"other": {"ga4_property_id": "000456"}}, "REGISTRY_CROSS_CLIENT"),
            ({"pilot": {"ga4_property_id": "0456"}}, "REGISTRY_TARGET_MISMATCH"),
            ({"other": {"ga4_property_id": 456}}, "REGISTRY_INVALID"),
            ({"pilot": {"ga4_property_id": "123"}}, "REGISTRY_TARGET_MISMATCH"),
            ({"pilot": {"ga4_property_id": "456"}, "other": {"ga4_property_id": "456"}}, "REGISTRY_CROSS_CLIENT"),
            ({"other": None}, "REGISTRY_INVALID"),
        ]:
            with self.subTest(clients=clients), self.assertRaisesRegex(Blocked, error):
                p.registry_scope_status({"clients": clients}, policy)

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

    def test_main_inspection_requires_exact_main_ref_integration_source_and_ci(self):
        commit = release.MAIN_INTEGRATION_MERGE
        main_repo = {"id": release.REPO_ID, "full_name": "Yolol100/MarketingEngine", "private": False}
        integration = {
            "number": 4, "state": "closed", "merged": True, "merged_at": "2026-11-30T17:04:51Z",
            "merge_commit_sha": commit,
            "base": {"repo": main_repo, "ref": "main", "sha": release.MAIN_INTEGRATION_BASE},
            "head": {"repo": main_repo, "ref": release.MAIN_INTEGRATION_BRANCH,
                     "sha": release.MAIN_INTEGRATION_HEAD},
        }
        main_run = dict(run(), head_branch="main", head_sha=commit)
        main_jobs = jobs()
        for job in main_jobs["jobs"]:
            job["head_sha"] = commit
        native = {"name": next(iter(release.MAIN_WINDOWS_STEPS)),
                  "status": "completed", "conclusion": "success"}
        for job in main_jobs["jobs"]:
            if job["name"] == "offline-tests (windows-latest, 3.11)":
                job["steps"].append(native)
        class Fixture:
            def get(self, path):
                if path == "/git/ref/heads/main":
                    return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": commit}}
                if path == "/pulls/4":
                    return integration
                if path == "/compare/" + commit + "..." + commit:
                    return {"status": "identical", "ahead_by": 0, "behind_by": 0,
                            "merge_base_commit": {"sha": commit}}
                if path == "/commits/" + commit:
                    return {"sha": commit, "commit": {"tree": {"sha": TREE}}}
                if path == "/git/trees/" + TREE + "?recursive=1":
                    return {"sha": TREE, "truncated": False, "tree": []}
                if path == "/actions/runs?head_sha=" + commit + "&event=push&per_page=10":
                    return {"total_count": 1, "workflow_runs": [main_run]}
                if path == "/actions/runs/99":
                    return main_run
                if path == "/actions/runs/99/jobs?per_page=10":
                    return main_jobs
                raise AssertionError("Unexpected API request: " + path)
        with patch.object(release, "remote_files", return_value=(TREE, {})), \
             patch.object(release, "check_source", return_value={"files": 127}):
            result = release.inspect_main(commit, api=Fixture())
        self.assertEqual(result["automated_code_qa"], "PASS", result)
        self.assertEqual(result["review_policy"], "OWNER_CI_ONLY")
        self.assertEqual(result["code_review"], "NOT_REQUIRED_OWNER_POLICY")
        self.assertEqual(result["main_detail"]["integration"]["status"], "MERGED_TO_MAIN")
        self.assertEqual(result["ci_detail"]["status"], "SUCCESS")
        self.assertEqual(result["ci_detail"]["run_id"], 99)
        self.assertEqual(len(result["evidence_sha256"]), 64)
        self.assertFalse(result["live_write_allowed"])

    def test_main_inspection_rejects_ref_pr_ancestry_and_native_step_drift(self):
        commit = release.MAIN_INTEGRATION_MERGE
        repo = {"id": release.REPO_ID, "full_name": "Yolol100/MarketingEngine", "private": False}
        integration = {"number": 4, "state": "closed", "merged": True,
            "merged_at": "2026-11-30T17:04:51Z", "merge_commit_sha": commit,
            "base": {"repo": repo, "ref": "main", "sha": release.MAIN_INTEGRATION_BASE},
            "head": {"repo": repo, "ref": release.MAIN_INTEGRATION_BRANCH,
                     "sha": release.MAIN_INTEGRATION_HEAD}}
        main_run = dict(run(), head_branch="main", head_sha=commit)
        main_jobs = jobs()
        for job in main_jobs["jobs"]:
            job["head_sha"] = commit
        native = {"name": next(iter(release.MAIN_WINDOWS_STEPS)),
                  "status": "completed", "conclusion": "success"}
        for job in main_jobs["jobs"]:
            if job["name"] == "offline-tests (windows-latest, 3.11)":
                job["steps"].append(native)
        class Fixture:
            def __init__(self, mode): self.mode = mode
            def get(self, path):
                if path == "/git/ref/heads/main":
                    sha_value = "f"*40 if self.mode == "ref" else commit
                    return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": sha_value}}
                if path == "/pulls/4":
                    return dict(integration, merged=False) if self.mode == "pr" else integration
                if path == "/compare/" + commit + "..." + commit:
                    if self.mode == "ancestry":
                        return {"status": "diverged", "ahead_by": 1, "behind_by": 1,
                                "merge_base_commit": {"sha": "f"*40}}
                    return {"status": "identical", "ahead_by": 0, "behind_by": 0,
                            "merge_base_commit": {"sha": commit}}
                if path == "/commits/" + commit:
                    return {"sha": commit, "commit": {"tree": {"sha": TREE}}}
                if path == "/git/trees/" + TREE + "?recursive=1":
                    return {"sha": TREE, "truncated": False, "tree": []}
                if path == "/actions/runs?head_sha=" + commit + "&event=push&per_page=10":
                    return {"total_count": 1, "workflow_runs": [main_run]}
                if path == "/actions/runs/99":
                    return main_run
                if path == "/actions/runs/99/jobs?per_page=10":
                    data = copy.deepcopy(main_jobs)
                    if self.mode == "native":
                        for job in data["jobs"]:
                            if job["name"] == "offline-tests (windows-latest, 3.11)":
                                job["steps"] = [step for step in job["steps"]
                                                if step["name"] not in release.MAIN_WINDOWS_STEPS]
                    return data
                raise AssertionError("Unexpected API request: " + path)
        with patch.object(release, "remote_files", return_value=(TREE, {})), \
             patch.object(release, "check_source", return_value={"files": 127}):
            for mode, gate in (("ref", "main"), ("pr", "main"), ("ancestry", "main"),
                               ("native", "ci")):
                with self.subTest(mode=mode):
                    result = release.inspect_main(commit, api=Fixture(mode))
                    self.assertEqual(result[gate], "BLOCKED")
                    self.assertEqual(result["automated_code_qa"], "BLOCKED")

    def test_main_workflow_blob_pin_is_separate_from_pilot_workflow(self):
        data = {"sha": COMMIT, "commit": {"tree": {"sha": TREE}}}
        tree = {"sha": TREE, "truncated": False, "tree": [
            {"path": release.WORKFLOW_PATH, "type": "blob", "mode": "100644",
             "sha": release.MAIN_WORKFLOW_BLOB, "size": 12}]}
        self.assertEqual(release.remote_files(
            data, tree, COMMIT, workflow_blob=release.MAIN_WORKFLOW_BLOB)[0], TREE)
        with self.assertRaisesRegex(Blocked, "WORKFLOW_CHANGED"):
            release.remote_files(data, tree, COMMIT)

    def test_no_live_route_or_transport(self):
        self.assertFalse(p.OWNER_PILOT_LIVE_RELEASED)
        self.assertFalse(p.pilot.CURRENT_PROFILE_GA4_RELEASED)
        self.assertFalse(p.transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(p.provider_validation.VALIDATION_TRANSPORT_RELEASED)
