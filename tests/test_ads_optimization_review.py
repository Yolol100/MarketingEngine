"""Offline optimization tests: explicit thresholds, no provider execution."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_optimization_review as opt, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, CUSTOMER, CAMPAIGN

POLICY = {"minimum_days": 14, "conversion_lag_days": 14,
          "minimum_spend_micros": 100000000, "minimum_clicks": 50,
          "minimum_impressions": 1000, "minimum_conversions_millionths": 2000000,
          "target_cpa_micros": 100000000, "target_roas_bps": 20000,
          "search_min_ctr_bps": 200, "decline_bps": 2000}
REPORT = {
    "customer_id": CUSTOMER, "campaign": CAMPAIGN, "currency": "EUR",
    "campaign_type": "SEARCH", "account_timezone": "Europe/Amsterdam",
    "as_of_date": "2026-12-01", "snapshot_date": "2026-12-01",
    "metric_basis": "ADS_INTERACTION_DATE_PRIMARY_CONVERSIONS", "scope_sha256": "a"*64,
    "current": {"start": "2026-11-03", "end": "2026-11-16", "impressions": 10000,
                "clicks": 100, "cost_micros": 300000000, "conversions_millionths": 2500000,
                "conversion_value_micros": 400000000},
    "previous": {"start": "2026-10-20", "end": "2026-11-02", "impressions": 10000,
                 "clicks": 250, "cost_micros": 300000000, "conversions_millionths": 5000000,
                 "conversion_value_micros": 900000000},
    "quality": {"complete": True, "comparable": True, "conversion_lag_reviewed": True,
                "tracking_status": "OK", "value_measurement_reviewed": True,
                "same_goal_and_attribution": True, "learning_or_recent_changes": False,
                "policy_issue_count": 0, "limited_by_budget": False},
    "recommendation_types": [],
}


def codes(result):
    return {row["code"] for row in result["findings"]}


class OptimizationReviewTests(unittest.TestCase):
    def run_review(self, report=None, policy=None, cfg=CFG):
        return opt.evaluate(cfg, "example", copy.deepcopy(REPORT if report is None else report),
                            copy.deepcopy(POLICY if policy is None else policy))

    def test_fractional_conversions_cpa_roas_ctr_and_decline(self):
        r = self.run_review()
        self.assertTrue(r["declared_performance_comparable"])
        self.assertEqual(codes(r), {"CPA_ABOVE_DECLARED_TARGET", "ROAS_BELOW_DECLARED_TARGET",
                                  "PRIMARY_CONVERSIONS_DECLINED", "SEARCH_CTR_BELOW_DECLARED_TARGET"})
        self.assertEqual(r["findings_count"], 4)
        self.assertTrue(all(row["action"] == "REVIEW_ONLY" for row in r["findings"]))

    def test_equal_thresholds_not_false_alarms(self):
        q = copy.deepcopy(REPORT)
        q["current"].update(clicks=200, cost_micros=400000000,
                            conversions_millionths=4000000, conversion_value_micros=800000000)
        self.assertEqual(codes(self.run_review(q)), set())

    def test_zero_conversion_sample_and_non_search_ctr(self):
        q = copy.deepcopy(REPORT)
        q["current"]["conversions_millionths"] = 0
        r = self.run_review(q)
        self.assertIn("SPEND_WITHOUT_PRIMARY_CONVERSIONS", codes(r))
        self.assertNotIn("CPA_ABOVE_DECLARED_TARGET", codes(r))
        self.assertNotIn("ROAS_BELOW_DECLARED_TARGET", codes(r))
        q["current"]["clicks"] = 1
        r = self.run_review(q)
        self.assertNotIn("SPEND_WITHOUT_PRIMARY_CONVERSIONS", codes(r))
        self.assertIn("INSUFFICIENT_PERFORMANCE_SAMPLE", codes(r))
        q["campaign_type"] = "STANDARD_PMAX"
        self.assertNotIn("SEARCH_CTR_BELOW_DECLARED_TARGET", codes(self.run_review(q)))

    def test_quality_learning_and_conversion_lag_suppress_performance_findings(self):
        base = codes(self.run_review())
        for change in ({"complete": False}, {"comparable": False},
                       {"conversion_lag_reviewed": False}, {"same_goal_and_attribution": False},
                       {"tracking_status": "UNKNOWN"}, {"tracking_status": "ISSUE"},
                       {"learning_or_recent_changes": True}):
            q = copy.deepcopy(REPORT)
            q["quality"].update(change)
            r = self.run_review(q)
            self.assertFalse(r["declared_performance_comparable"])
            self.assertFalse(codes(r) & base)
            self.assertTrue(r["findings"])
        r = self.run_review(policy=dict(POLICY, conversion_lag_days=30))
        self.assertFalse(r["declared_performance_comparable"])
        self.assertIn("PERIOD_OR_DATA_QUALITY_UNCERTAIN", codes(r))

    def test_unverified_value_prevents_roas_and_declared_policy_signals(self):
        q = copy.deepcopy(REPORT)
        q["quality"].update(value_measurement_reviewed=False, policy_issue_count=2,
                            limited_by_budget=True)
        r = self.run_review(q)
        self.assertNotIn("ROAS_BELOW_DECLARED_TARGET", codes(r))
        self.assertIn("CONVERSION_VALUE_UNVERIFIED", codes(r))
        self.assertIn("POLICY_ISSUES", codes(r))
        self.assertIn("DECLARED_BUDGET_LIMITATION", codes(r))
        self.assertFalse(r["budget_changed"])
        self.assertEqual(r["findings"][0]["priority"], "HIGH")

    def test_provider_recommendations_only_classified_never_applied(self):
        q = copy.deepcopy(REPORT)
        q["recommendation_types"] = ["CAMPAIGN_BUDGET", "MOVE_UNUSED_BUDGET", "KEYWORD",
                                    "USE_BROAD_MATCH_KEYWORD", "SET_TARGET_CPA",
                                    "SITELINK_ASSET", "FUTURE_UNRECOGNIZED_TYPE"]
        r = self.run_review(q)
        self.assertTrue({"GOOGLE_BUDGET_RECOMMENDATION_REVIEW", "GOOGLE_TARGETING_RECOMMENDATION_REVIEW",
                         "GOOGLE_BID_RECOMMENDATION_REVIEW", "GOOGLE_CREATIVE_RECOMMENDATION_REVIEW",
                         "GOOGLE_OTHER_RECOMMENDATION_REVIEW"} <= codes(r))
        self.assertFalse(r["auto_apply"])
        self.assertFalse(r["provider_recommendation_applied"])
        self.assertFalse(r["scheduler_verified"])

    def test_invalid_scope_dates_and_numbers_rejected(self):
        for changes in ({"customer_id": "1111111111"}, {"campaign": "customers/1111111111/campaigns/456"},
                        {"metric_basis": "ADS_CONVERSION_DATE"}, {"campaign_type": "VIDEO"},
                        {"snapshot_date": "2026-11-28"}, {"snapshot_date": "2026-12-02"},
                        {"scope_sha256": "0"*64}, {"recommendation_types": ["KEYWORD", "KEYWORD"]},
                        {"recommendation_types": ["not-a-type"]}, {"currency": "eur"}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.run_review(dict(REPORT, **changes))
        for changes in ({"start": "2026-11-04"}, {"end": "2026-11-17"}, {"start": "2026-02-30"},
                        {"cost_micros": True}, {"conversions_millionths": 2.5},
                        {"conversion_value_micros": -1}):
            q = copy.deepcopy(REPORT)
            q["current"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.run_review(q)
        for changes in ({"target_cpa_micros": 0}, {"target_roas_bps": True},
                        {"minimum_days": 6}, {"minimum_conversions_millionths": 500000},
                        {"conversion_lag_days": 1}, {"decline_bps": 10000}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.run_review(policy=dict(POLICY, **changes))
        with self.assertRaises(Blocked):
            self.run_review(cfg=dict(CFG, live_reads_enabled=True))

    def test_redacted_bound_receipt_and_no_network_or_credentials(self):
        with patch.object(transport, "_http_json") as send, \
             patch.object(transport, "get_credential") as credentials:
            r = self.run_review()
            q = copy.deepcopy(REPORT)
            q["scope_sha256"] = "b"*64
            updated = self.run_review(q)
            self.assertNotEqual(r["review_sha256"], updated["review_sha256"])
            self.assertEqual(r["findings"], updated["findings"])
            for field in ("auto_apply", "live_read_allowed", "live_write_allowed",
                          "budget_changed", "actual_data_quality_verified"):
                self.assertIs(r[field], False)
            for private in (CUSTOMER, CAMPAIGN, "Europe/Amsterdam", "2026-11-16", "300000000"):
                self.assertNotIn(private, json.dumps(r))
            self.assertEqual(r["mutation_execution"], "NOT_RUN")
            self.assertEqual(r["production_release"], "BLOCKED")
            send.assert_not_called()
            credentials.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)


if __name__ == "__main__":
    unittest.main()
