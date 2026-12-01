"""End-to-end offline capture-to-optimization and daily-slot tests."""
import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ads_optimization_pipeline as pipe, transport, provider_validation
from marketing_engine.ads_pages import _fields, ads_page_digest
from marketing_engine.core import Blocked, canonical, sha
from marketing_engine.report_plans import report_plan
from test_ads_search_candidate import CFG, CUSTOMER
from test_ads_optimization_review import POLICY, REPORT

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
ACCOUNT = "customers/" + CUSTOMER
IDS = ("456", "457")


def capture(op, rows, dates=None):
    start, end = dates if dates else (None, None)
    plan = report_plan(CFG, "example", op, start, end)
    response = {"fieldMask": ",".join(_fields(op)[1]),
                "results": rows, "totalResultsCount": str(len(rows))}
    return {"schema_version": 1, "plan_sha256": plan.digest,
            "pages": [{"request_sha256": ads_page_digest(plan), "response": response}]}


def campaign(ident):
    return {"resourceName": ACCOUNT + "/campaigns/" + ident,
            "id": ident, "name": "Synthetic campaign " + ident, "status": "PAUSED"}


def metric_row(ident, current):
    return {"campaign": campaign(ident),
            "metrics": {"impressions": "10000", "clicks": "100" if current else "250",
                        "costMicros": "300000000", "conversions": "2.5" if current else "5"}}


def bundle():
    a, b = ("2026-11-03", "2026-11-16"), ("2026-10-20", "2026-11-02")
    settings = [{"campaign": dict(campaign(i), advertisingChannelType="SEARCH",
                                  biddingStrategyType="MANUAL_CPC",
                                  campaignBudget=ACCOUNT + "/campaignBudgets/123")}
                for i in IDS]
    account = {"customer": {"resourceName": ACCOUNT, "id": CUSTOMER,
                            "currencyCode": "EUR", "timeZone": "UTC",
                            "manager": False, "testAccount": True}}
    return {"schema_version": 1, "snapshot_date": "2026-12-01",
            "current_period": dict(zip(("start", "end"), a)),
            "previous_period": dict(zip(("start", "end"), b)),
            "captures": {
                "current": capture("ads.campaign_report", [metric_row(i, True) for i in IDS], a),
                "previous": capture("ads.campaign_report", [metric_row(i, False) for i in IDS], b),
                "account": capture("ads.account_settings", [account]),
                "settings": capture("ads.settings", settings)},
            "campaigns": [{"campaign_id": i, "campaign_type": "SEARCH",
                           "quality": copy.deepcopy(REPORT["quality"]),
                           "measurement_qa": {**dict.fromkeys(pipe.MEASUREMENT_CHECKS, "PASS"),
                                              "manifest_sha256": "a" * 64},
                           "policy": copy.deepcopy(POLICY), "recommendation_types": []}
                          for i in IDS]}


def response(data, name):
    return data["captures"][name]["pages"][0]["response"]


def evaluate(data, now=NOW, cfg=CFG):
    return pipe.evaluate_bundle(cfg, "example", canonical(data), now=now)


class OptimizationPipelineTests(unittest.TestCase):
    def test_real_capture_assembly_and_priority_overview(self):
        data = bundle()
        data["campaigns"].reverse()
        raw = canonical(data)
        with patch.object(transport, "_http_json") as network, \
             patch.object(transport, "get_credential") as creds:
            view = pipe.evaluate_bundle(CFG, "example", raw, now=NOW)
            network.assert_not_called()
            creds.assert_not_called()
        self.assertEqual(view["campaign_count"], 2)
        self.assertEqual(view["blocked_campaign_count"], 0)
        self.assertEqual(view["data_quality_review_count"], 0)
        self.assertEqual(view["source_bundle_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual([r["campaign_id"] for r in view["campaigns"]], list(IDS))
        self.assertEqual(set(view["source_receipts"]), set(pipe.SOURCES))
        self.assertTrue(all(r["pagination_status"] == "RECORDED_TOTAL_MATCH"
                            for r in view["source_receipts"].values()))
        expected = {"CPA_ABOVE_DECLARED_TARGET", "PRIMARY_CONVERSIONS_DECLINED",
                    "SEARCH_CTR_BELOW_DECLARED_TARGET", "CONVERSION_VALUE_UNVERIFIED"}
        self.assertEqual({r["code"] for r in view["findings"]}, expected)
        self.assertEqual(view["finding_count"], 8)
        self.assertEqual(view["priority_counts"], {"HIGH": 2, "MEDIUM": 6, "LOW": 0})
        self.assertEqual(view["findings"][0]["priority"], "HIGH")
        self.assertFalse(view["conversion_value_available"])
        self.assertEqual(view["source_authenticity"], "UNVERIFIED")
        for field in ("auto_apply", "live_read_allowed", "live_write_allowed"):
            self.assertIs(view[field], False)
        self.assertEqual(view["production_release"], "BLOCKED")
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)

    def test_missing_campaign_row_is_not_zero_activity(self):
        data = bundle()
        r = response(data, "previous")
        r["results"].pop()
        r["totalResultsCount"] = "1"
        view = evaluate(data)
        self.assertEqual(view["blocked_campaign_count"], 1)
        self.assertEqual(view["campaigns"][1]["findings"][0]["code"], "REPORT_ROW_MISSING")
        self.assertEqual(view["campaigns"][0]["status"], "DECLARED_DATA_REVIEW")

    def test_measurement_failure_and_unknown_suppress_performance_findings(self):
        for state in ("FAIL", "NOT_RUN"):
            with self.subTest(state=state):
                data = bundle()
                data["campaigns"][0]["measurement_qa"]["deduplication"] = state
                data["campaigns"][1]["measurement_qa"]["historical_goal_comparability"] = state
                view = evaluate(data)
                self.assertEqual(view["data_quality_review_count"], 2)
                codes = {r["code"] for r in view["findings"]}
                self.assertIn("TRACKING_UNCERTAIN", codes)
                self.assertIn("PERIOD_OR_DATA_QUALITY_UNCERTAIN", codes)
                self.assertFalse(codes & {"CPA_ABOVE_DECLARED_TARGET", "PRIMARY_CONVERSIONS_DECLINED",
                                          "SEARCH_CTR_BELOW_DECLARED_TARGET", "ROAS_BELOW_DECLARED_TARGET"})

    def test_missing_metrics_status_drift_and_wrong_channel_block_selected_campaign(self):
        for case in ("missing_metric", "status_drift", "channel_mismatch", "submicro_conversion"):
            with self.subTest(case=case):
                data = bundle()
                row = response(data, "current")["results"][0]
                if case == "missing_metric":
                    del row["metrics"]["clicks"]
                elif case == "status_drift":
                    row["campaign"]["status"] = "ENABLED"
                elif case == "channel_mismatch":
                    response(data, "settings")["results"][0]["campaign"]["advertisingChannelType"] = "DISPLAY"
                else:
                    row["metrics"]["conversions"] = "0.0000001"
                view = evaluate(data)
                self.assertEqual(view["blocked_campaign_count"], 1)
                self.assertEqual(view["campaigns"][0]["findings"][0]["code"], "REPORT_INPUT_INVALID")
                self.assertEqual(view["campaigns"][1]["status"], "DECLARED_DATA_REVIEW")

    def test_fraction_rounding_and_nonzero_guard(self):
        self.assertEqual(pipe.fraction_cell("2.5000005"), (2500000, 1))
        self.assertEqual(pipe.fraction_cell("2.5000015"), (2500002, 1))
        self.assertEqual(pipe.fraction_cell("1.5e0"), (1500000, 0))
        for value in ("0.0000001", "-1", "NaN", "", "1e300", True):
            with self.subTest(value=value), self.assertRaises(Blocked):
                pipe.fraction_cell(value)
        data = bundle()
        response(data, "current")["results"][0]["metrics"]["conversions"] = "2.5000005"
        self.assertEqual(evaluate(data)["campaigns"][0]["rounded_conversion_cells"], 1)

    def test_scope_and_capture_tampering_fail(self):
        edits = [
            lambda d: d["captures"]["current"].update(plan_sha256="b" * 64),
            lambda d: response(d, "account")["results"][0]["customer"].update(manager=True),
            lambda d: response(d, "account")["results"][0]["customer"].update(id="1111111111"),
            lambda d: d.update(snapshot_date="2026-11-28"),
            lambda d: d["current_period"].update(start="2026-11-04"),
            lambda d: d["campaigns"].append(copy.deepcopy(d["campaigns"][0])),
            lambda d: d["campaigns"][0]["measurement_qa"].update(manifest_sha256="0" * 64),
            lambda d: d["campaigns"][0]["measurement_qa"].update(consent="UNKNOWN"),
            lambda d: d.update(schema_version=True),
        ]
        for n, edit in enumerate(edits):
            with self.subTest(case=n):
                data = bundle()
                edit(data)
                with self.assertRaises(Blocked):
                    evaluate(data)
        with self.assertRaises(Blocked):
            evaluate(bundle(), cfg=dict(CFG, live_reads_enabled=True))
        with self.assertRaises(Blocked):
            evaluate(bundle(), now=NOW.replace(tzinfo=None))

    def test_daily_run_create_only_and_missing_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "synthetic-bundle.json"
            data.write_bytes(canonical(bundle()))
            with patch.object(pipe, "utc_now", return_value=NOW):
                initial = pipe.daily_status(CFG, "example", root)
                self.assertEqual(initial["current"]["state"], "MISSING")
                self.assertTrue(initial["previous_slot_missing"])
                result = pipe.run_daily(CFG, "example", data, root)
                self.assertEqual(result["status"], "OFFLINE_DAILY_REVIEW_RECORDED")
                self.assertEqual(result["findings"], 8)
                self.assertFalse(result["live_write_allowed"])
                self.assertEqual(result["scheduler"], "NOT_VERIFIED")
                path = pipe.receipt_path(root, pipe.account_key(CFG, "example"), NOW.date())
                original = path.read_bytes()
                with self.assertRaisesRegex(Blocked, "REPORT_OUTPUT_EXISTS"):
                    pipe.run_daily(CFG, "example", data, root)
                self.assertEqual(original, path.read_bytes())
                status = pipe.daily_status(CFG, "example", root)
                self.assertEqual(status["current"]["state"], "REVIEW_REQUIRED")
                self.assertEqual(status["current"]["campaigns"], 2)
            with patch.object(pipe, "utc_now", return_value=NOW + timedelta(days=1)):
                status = pipe.daily_status(CFG, "example", root)
                self.assertEqual(status["previous"]["state"], "REVIEW_REQUIRED")
                self.assertEqual(status["current"]["state"], "MISSING")

    def test_receipt_digest_and_release_claims_cannot_silently_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "synthetic-bundle.json"
            data.write_bytes(canonical(bundle()))
            with patch.object(pipe, "utc_now", return_value=NOW):
                pipe.run_daily(CFG, "example", data, root)
                path = pipe.receipt_path(root, pipe.account_key(CFG, "example"), NOW.date())
                original = json.loads(path.read_bytes())
                for field, value in (("live_write_allowed", True), ("auto_apply", True),
                                     ("production_release", "RELEASED")):
                    changed = copy.deepcopy(original)
                    changed["overview"][field] = value
                    # Recompute the local digest: still must fail blocked-state validation.
                    changed["receipt_sha256"] = sha({k: v for k, v in changed.items()
                                                      if k != "receipt_sha256"})
                    path.write_bytes(canonical(changed))
                    with self.assertRaisesRegex(Blocked, "PIPELINE_RECEIPT_SCOPE"):
                        pipe.daily_status(CFG, "example", root)
                changed = copy.deepcopy(original)
                changed["overview"]["finding_count"] = 0
                path.write_bytes(canonical(changed))
                with self.assertRaisesRegex(Blocked, "PIPELINE_RECEIPT_MISMATCH"):
                    pipe.daily_status(CFG, "example", root)

    def test_clock_rollover_blocks_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "synthetic-bundle.json"
            data.write_bytes(canonical(bundle()))
            with patch.object(pipe, "utc_now", side_effect=[NOW, NOW + timedelta(days=1)]):
                with self.assertRaisesRegex(Blocked, "PIPELINE_CONTEXT_CHANGED"):
                    pipe.run_daily(CFG, "example", data, root)
            self.assertEqual(list(root.glob("review-*.json")), [])


if __name__ == "__main__":
    unittest.main()
