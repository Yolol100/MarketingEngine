"""Offline fixtures only. No real auth, customer IDs or provider requests."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from marketing_engine import current_profile_ga4 as pilot
from marketing_engine.core import Blocked
from marketing_engine import ga4_release_guard as gate
from contextlib import ExitStack

POLICY = {"schema_version": 1, "client": "example", "project_id": "synthetic-project",
          "property_id": "123456", "start": "2026-01-01", "end": "2026-01-27", "reporting_timezone": "Europe/Amsterdam"}
REPLY = {"metricHeaders": [{"name": n} for n in pilot.METRICS],
         "rowCount": 1, "rows": [{"metricValues": [{"value": "120"}, {"value": "95"}, {"value": "8.5"}]}],
         "metadata": {"timeZone": "Europe/Amsterdam", "subjectToThresholding": False,
                      "dataLossFromOtherRow": False, "samplingMetadatas": []}}


class CurrentProfileGA4Tests(unittest.TestCase):
    def test_profile_root_ignores_missing_and_spoofed_localappdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            actual = Path(tmp) / "actual-local-appdata"
            expected = actual / "Webactueel" / "MarketingEngine"
            expected.mkdir(parents=True)
            spoofed = Path(tmp) / "spoofed-local-appdata"
            (spoofed / "Webactueel" / "MarketingEngine").mkdir(parents=True)
            with patch.object(pilot, "windows_local_app_data", return_value=actual):
                with patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(pilot.profile_root(), expected.resolve())
                with patch.dict(os.environ, {"LOCALAPPDATA": str(spoofed)}, clear=True):
                    self.assertEqual(pilot.profile_root(), expected.resolve())

    def test_profile_root_blocks_if_both_windows_apis_fail_even_with_env_value(self):
        with patch.object(pilot.sys, "platform", "win32"), \
             patch.object(pilot.ctypes, "WinDLL", side_effect=OSError("fixture"), create=True), \
             patch.dict(os.environ, {"LOCALAPPDATA": "C:\\spoofed\\Local"}):
            with self.assertRaisesRegex(Blocked, "WINDOWS_PROFILE_PATH_UNAVAILABLE"):
                pilot.windows_local_app_data()

    def test_profile_root_rejects_non_windows_known_folder_lookup(self):
        with patch.object(pilot.sys, "platform", "linux"):
            with self.assertRaisesRegex(Blocked, "WINDOWS_PROFILE_REQUIRED"):
                pilot.windows_local_app_data()

    @unittest.skipUnless(pilot.sys.platform == "win32", "Windows Known Folder API only")
    def test_windows_local_app_data_is_current_user_known_folder(self):
        resolved = pilot.windows_local_app_data()
        self.assertTrue(resolved.is_absolute())
        self.assertTrue(resolved.is_dir())
        with patch.dict(os.environ, {"LOCALAPPDATA": str(Path(resolved.anchor) / "spoofed")}):
            self.assertEqual(pilot.windows_local_app_data(), resolved)

    def test_release_default_and_preview(self):
        self.assertFalse(pilot.CURRENT_PROFILE_GA4_RELEASED)
        p = pilot.preview(POLICY)
        self.assertEqual(p["release"], "BLOCKED")
        self.assertEqual(p["metrics"], list(pilot.METRICS))
        self.assertNotIn(POLICY["property_id"], json.dumps(p))
        self.assertNotIn(POLICY["project_id"], json.dumps(p))

    def test_release_blocks_before_local_io_or_auth(self):
        with patch.object(pilot, "load_config") as cfg, patch.object(pilot, "get_code") as auth:
            with self.assertRaisesRegex(Blocked, "CURRENT_PROFILE_GA4_NOT_RELEASED"):
                pilot.run_once(Path("not-accessed"), "x")
            cfg.assert_not_called()
            auth.assert_not_called()

    def test_scope_digest_binds_each_field(self):
        _, digest = pilot.build_scope(POLICY)
        for k, v in (("client", "other"), ("property_id", "999999"), ("project_id", "other-project"),
                     ("start", "2026-01-02"), ("end", "2026-01-26"), ("reporting_timezone", "Europe/London")):
            with self.subTest(field=k):
                self.assertNotEqual(digest, pilot.build_scope(dict(POLICY, **{k:v}))[1])

    def test_invalid_policy(self):
        for changes in ({"operation": "ads.summary"}, {"property_id": "0"}, {"property_id": "1:mutate"},
                        {"schema_version": True}, {"end": "2999-01-01"}, {"end": "2026-02-15"},
                        {"client": "bad/path"}, {"reporting_timezone": ""}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                pilot.build_scope(dict(POLICY, **changes))

    def test_exact_request(self):
        plan, _ = pilot.build_scope(POLICY)
        self.assertEqual(plan.url, "https://analyticsdata.googleapis.com/v1beta/properties/123456:runReport")
        self.assertEqual(plan.method, "POST")
        self.assertEqual(plan.body, {"dateRanges": [{"startDate": POLICY["start"], "endDate": POLICY["end"]}],
                                    "metrics": [{"name": n} for n in pilot.METRICS], "limit": "1"})

    def test_stop_and_scope_drift_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {"schema_version": 1, "live_reads_enabled": False, "clients": {"example": {"ga4_property_id": "0"}}}
            (root / "clients.json").write_text(json.dumps(cfg), encoding="utf-8")
            (root / pilot.POLICY_NAME).write_text(json.dumps(POLICY), encoding="utf-8")
            _, digest = pilot.build_scope(POLICY)
            # Only in-process synthetic guard test; no provider transport is invoked.
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), patch.object(gate, "audit_profile"):
                marker = root / "STOP_ALL_READS.flag"
                marker.touch()
                with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
                    pilot.guard(root, digest)
                marker.unlink()
                self.assertEqual(pilot.guard(root, digest)[1].target, POLICY["property_id"])
                with self.assertRaisesRegex(Blocked, "PILOT_SCOPE_CHANGED"):
                    pilot.guard(root, "wrong")
                cfg["live_reads_enabled"] = True
                (root / "clients.json").write_text(json.dumps(cfg), encoding="utf-8")
                with self.assertRaisesRegex(Blocked, "GENERIC_TRANSPORT_MUST_REMAIN_DISABLED"):
                    pilot.guard(root, digest)

    def test_report(self):
        plan, _ = pilot.build_scope(POLICY)
        out = pilot.summarize_report(plan, copy.deepcopy(REPLY), POLICY["reporting_timezone"])
        self.assertEqual((out["sessions"], out["active_users"], out["key_events"]), (120, 95, 8.5))
        self.assertEqual(out["report_quality"], "NO_LISTED_FLAGS")

    def test_wrong_shape_timezone_and_partial(self):
        plan, _ = pilot.build_scope(POLICY)
        for changes in ({"rowCount": 2}, {"rowCount": True}, {"rows": None},
                        {"metricHeaders": []}, {"metadata": {"timeZone": "Asia/Tokyo"}},
                        {"metadata": {}}, {"dimensionHeaders": [{"name": "date"}]},
                        {"nextPageToken": "synthetic"}, {"totals": [{"metricValues": []}]}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                pilot.summarize_report(plan, dict(REPLY, **changes), POLICY["reporting_timezone"])

    def test_empty_does_not_become_zero(self):
        plan, _ = pilot.build_scope(POLICY)
        data = dict(REPLY, rowCount=0, rows=[])
        out = pilot.summarize_report(plan, data, POLICY["reporting_timezone"])
        self.assertEqual(out["report_quality"], "EMPTY_NOT_ZERO")
        self.assertNotIn("sessions", out)

    def test_quality_limits(self):
        plan, _ = pilot.build_scope(POLICY)
        for extra in ({"subjectToThresholding": True}, {"dataTruncationReasons": ["SYNTHETIC"]},
                      {"schemaRestrictionResponse": {"activeMetricRestrictions": [{"metricName": "sessions"}]}}):
            with self.subTest(extra=extra):
                data = dict(REPLY, metadata=dict(REPLY["metadata"], **extra))
                self.assertEqual(pilot.summarize_report(plan, data, POLICY["reporting_timezone"])["report_quality"], "LIMITATION_INDICATED")

    def test_owner_cancel_prevents_oauth(self):
        result, calls = self.simulate_owner([], expected_error=Blocked, cancel=True)
        self.assertIsNone(result)
        self.assertEqual(calls, [])

    def test_stop_after_consent_prevents_token_exchange(self):
        _, calls = self.simulate_owner([], fail_checkpoint=4, expected_error=Blocked)
        self.assertEqual(calls, [])

    def test_metric_values_strictly_nonnegative_and_bounded(self):
        plan, _ = pilot.build_scope(POLICY)
        for idx, value in ((0, "-1"), (1, True), (0, "1"*21), (2, "-0.5"), (2, "NaN"), (2, None), (2, "1e999")):
            data = copy.deepcopy(REPLY)
            data["rows"][0]["metricValues"][idx]["value"] = value
            with self.subTest(idx=idx, value=value), self.assertRaises(Blocked):
                pilot.summarize_report(plan, data, POLICY["reporting_timezone"])

    def simulate_owner(self, responses, *, fail_checkpoint=None, expected_error=None, cancel=False, identity_error=False):
        plan, digest = pilot.build_scope(POLICY)
        approval_digest = "a" * 64
        client = {"installed": {"client_id":"synthetic-client", "client_secret":"synthetic-secret"}}
        approval = {"subject_sha256": "b" * 64}
        context = (POLICY, plan, approval, client, approval_digest)
        calls = 0
        def checkpoint(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == fail_checkpoint:
                raise Blocked("READS_STOPPED")
            return context
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            for obj, name, kw in [
                (pilot, "CURRENT_PROFILE_GA4_RELEASED", {"new": True}),
                (pilot, "checkpoint", {"side_effect": checkpoint}),
                (pilot, "owner_terminal_ready", {"return_value": True}),
                (gate, "require_launcher", {}),
                (gate, "audit_profile", {}),
                (gate, "verify_runtime", {}),
                (gate, "verify_google_grant", {"side_effect": Blocked("OIDC_PRINCIPAL_MISMATCH") if identity_error else None}),
                (pilot, "build_opener", {}),
            ]:
                stack.enter_context(patch.object(obj, name, **kw))
            stack.enter_context(patch("builtins.input", return_value="" if cancel else "READ " + approval_digest))
            stack.enter_context(patch("builtins.print"))
            code_flow = stack.enter_context(patch.object(pilot, "get_code",
                return_value=("code", "verifier", "http://127.0.0.1:12345/")))
            request = stack.enter_context(patch.object(pilot, "request_json", side_effect=responses))
            if expected_error is None:
                out = pilot.run_once(root, digest)
            else:
                with self.assertRaises(expected_error):
                    pilot.run_once(root, digest)
                out = None
            if cancel:
                code_flow.assert_not_called()
            else:
                code_flow.assert_called_once()
                self.assertEqual(code_flow.call_args.args[:2], (client["installed"], pilot.SCOPE))
                self.assertRegex(code_flow.call_args.args[2], r"^[A-Za-z0-9_-]{43}$")
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())
            self.assertTrue((root / gate.LEASE_NAME).is_file())
            gate.verify_lease(root, approval_digest)
            return out, request.call_args_list

    @staticmethod
    def grant():
        return {"access_token": "synthetic-access-token", "id_token": "synthetic-id-token",
                "refresh_token": "synthetic-refresh-token", "scope": " ".join(sorted(pilot.SCOPE)),
                "token_type": "Bearer"}

    def test_wrong_authenticated_principal_blocks_report(self):
        _, calls = self.simulate_owner([self.grant()], identity_error=True, expected_error=Blocked)
        self.assertEqual(len(calls), 1)

    def test_runtime_gate_prevents_oauth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                 patch.object(pilot, "owner_terminal_ready", return_value=True), \
                 patch.object(gate, "require_launcher", side_effect=Blocked("GA4_EXACT_LAUNCHER_REQUIRED")), \
                 patch.object(pilot, "get_code") as auth, patch.object(pilot, "checkpoint") as check:
                with self.assertRaisesRegex(Blocked, "GA4_EXACT_LAUNCHER_REQUIRED"):
                    pilot.run_once(root, "x")
                auth.assert_not_called()
                check.assert_not_called()
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())

    def test_complete_mock_flow_fixed_requests_and_no_token_output(self):
        grant = self.grant()
        result, calls = self.simulate_owner([grant,copy.deepcopy(REPLY)])
        self.assertEqual(len(calls),2)
        auth, report = [c.args[1] for c in calls]
        self.assertEqual(auth.full_url,pilot.TOKEN_URL)
        self.assertEqual(report.full_url,"https://analyticsdata.googleapis.com/v1beta/properties/123456:runReport")
        self.assertEqual(report.get_method(),"POST")
        self.assertEqual(json.loads(report.data),pilot.build_scope(POLICY)[0].body)
        self.assertEqual(report.get_header("Authorization"),"Bearer synthetic-access-token")
        self.assertNotIn("refresh_token",grant)
        self.assertNotIn("synthetic-access-token",json.dumps(result))
        self.assertNotIn("synthetic-refresh-token",json.dumps(result))
        self.assertFalse(result["tokens_persisted"])
        self.assertFalse(result["live_write_allowed"])
        self.assertEqual(result["summary"]["sessions"],120)

    def test_unexpected_granted_scope_blocks_report(self):
        grant = dict(self.grant(), scope="https://www.googleapis.com/auth/analytics")
        out,calls = self.simulate_owner([grant],expected_error=Blocked)
        self.assertIsNone(out)
        self.assertEqual(len(calls),1)

    def test_stop_after_token_blocks_report(self):
        plan,_ = pilot.build_scope(POLICY)
        grant = self.grant()
        out,calls = self.simulate_owner([grant],fail_checkpoint=5,expected_error=Blocked)
        self.assertIsNone(out)
        self.assertEqual(len(calls),1)

    def test_stop_after_report_blocks_output(self):
        plan,_ = pilot.build_scope(POLICY)
        grant = self.grant()
        out,calls = self.simulate_owner([grant,copy.deepcopy(REPLY)],fail_checkpoint=7,expected_error=Blocked)
        self.assertIsNone(out)
        self.assertEqual(len(calls),2)

    def test_provider_failure_does_not_retry(self):
        from urllib.error import HTTPError
        for status in (401,403,429,503):
            grant = self.grant()
            with self.subTest(status=status):
                error = HTTPError("https://analyticsdata.googleapis.com/",status,"synthetic",None,None)
                try:
                    out,calls = self.simulate_owner([grant,error],expected_error=HTTPError)
                finally:
                    error.close()
                self.assertIsNone(out)
                self.assertEqual(len(calls),2)

    def test_provider_timeout_does_not_retry(self):
        grant = self.grant()
        out,calls = self.simulate_owner([grant,TimeoutError()],expected_error=TimeoutError)
        self.assertIsNone(out)
        self.assertEqual(len(calls),2)



    def test_main_rearms_real_profile_not_spoofed_localappdata(self):
        for env in ({}, {"LOCALAPPDATA": "spoofed"}):
            with tempfile.TemporaryDirectory() as tmp:
                actual = Path(tmp) / "actual-local-appdata"
                actual_profile = actual / "Webactueel" / "MarketingEngine"
                actual_profile.mkdir(parents=True)
                spoofed = Path(tmp) / "spoofed-local-appdata"
                spoofed_profile = spoofed / "Webactueel" / "MarketingEngine"
                spoofed_profile.mkdir(parents=True)
                local_env = {} if not env else {"LOCALAPPDATA": str(spoofed)}
                with self.subTest(localappdata="missing" if not env else "spoofed"), \
                     patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                     patch.object(pilot, "windows_local_app_data", return_value=actual), \
                     patch.dict(os.environ, local_env, clear=True), \
                     patch.object(pilot, "read_local", return_value=POLICY), \
                     patch.object(pilot, "_run_once_in_attempt", side_effect=Blocked("SYNTHETIC_PRELEASE_FAILURE")), \
                     patch("sys.argv", ["ga4_pilot_launcher.py", "--run"]), \
                     patch("builtins.print"):
                    self.assertEqual(pilot.main(), 2)
                self.assertTrue((actual_profile / "STOP_ALL_READS.flag").is_file())
                self.assertFalse((spoofed_profile / "STOP_ALL_READS.flag").exists())

    def test_noninteractive_terminal_blocks_before_auth(self):
        plan, digest = pilot.build_scope(POLICY)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                 patch.object(pilot, "owner_terminal_ready", return_value=False), \
                 patch.object(pilot, "read_local") as local, patch.object(pilot, "get_code") as auth:
                with self.assertRaisesRegex(Blocked, "OWNER_INTERACTIVE_WINDOWS_TERMINAL_REQUIRED"):
                    pilot.run_once(root, digest)
                local.assert_not_called()
                auth.assert_not_called()
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())

    def test_main_rearms_stop_when_first_checkpoint_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                 patch.object(pilot, "profile_root", return_value=root), \
                 patch.object(pilot, "read_local", return_value=POLICY), \
                 patch.object(pilot, "_run_once_in_attempt", side_effect=Blocked("SYNTHETIC_PRELEASE_FAILURE")), \
                 patch("sys.argv", ["ga4_pilot_launcher.py", "--run"]), \
                 patch("builtins.print"):
                self.assertEqual(pilot.main(), 2)
            marker = root / "STOP_ALL_READS.flag"
            self.assertTrue(marker.is_file())
            self.assertEqual(marker.read_bytes(), b"GA4_ONE_SHOT_STOPPED\n")

    def test_main_rearms_stop_when_policy_read_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                 patch.object(pilot, "profile_root", return_value=root), \
                 patch.object(pilot, "read_local", side_effect=Blocked("SYNTHETIC_POLICY_FAILURE")), \
                 patch.object(pilot, "_run_once_in_attempt") as run, \
                 patch("sys.argv", ["ga4_pilot_launcher.py", "--run"]), \
                 patch("builtins.print"):
                self.assertEqual(pilot.main(), 2)
            run.assert_not_called()
            self.assertTrue((root / "STOP_ALL_READS.flag").is_file())

    def test_main_preserves_existing_operator_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "STOP_ALL_READS.flag"
            marker.write_bytes(b"operator-owned stop\\r\\n")
            before = marker.read_bytes()
            with patch.object(pilot, "CURRENT_PROFILE_GA4_RELEASED", True), \
                 patch.object(pilot, "profile_root", return_value=root), \
                 patch.object(pilot, "read_local") as read, \
                 patch("sys.argv", ["ga4_pilot_launcher.py", "--run"]), \
                 patch("builtins.print"):
                self.assertEqual(pilot.main(), 2)
            read.assert_not_called()
            self.assertEqual(marker.read_bytes(), before)

    def test_tls_initialization_remains_real_on_host(self):
        # The authorization seam must not falsify sys.platform for ssl/urllib.
        import ssl
        import sys
        host_platform = sys.platform
        grant = self.grant()
        with patch.object(pilot.ssl, "create_default_context", wraps=ssl.create_default_context) as tls:
            result, _ = self.simulate_owner([grant,copy.deepcopy(REPLY)])
            tls.assert_called_once()
        self.assertEqual(sys.platform, host_platform)
        self.assertEqual(result["summary"]["sessions"],120)



if __name__ == "__main__":
    unittest.main()
