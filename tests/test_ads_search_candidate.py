"""Synthetic tests for offline paused Search and lifecycle candidates."""
import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from marketing_engine import ads_search_candidate as search, transport, provider_validation
from marketing_engine.core import Blocked

CUSTOMER = "1234567890"
LOGIN = "9876543210"
BUDGET = f"customers/{CUSTOMER}/campaignBudgets/123"
CAMPAIGN = f"customers/{CUSTOMER}/campaigns/456"
CFG = {"schema_version": 1, "live_reads_enabled": False, "clients": {
    "example": {"ads_customer_id": CUSTOMER, "ads_login_customer_id": LOGIN,
                "public_origin": "https://example.com"},
}}
BASE = {"schema_version": 1, "environment": "TEST", "customer_id": CUSTOMER,
        "login_customer_id": LOGIN, "currency": "EUR",
        "max_daily_budget_micros": 1000000, "max_monthly_budget_micros": 31000000,
        "budget": {"resource_name": BUDGET, "amount_micros": 1000000,
                   "period": "DAILY", "status": "ENABLED", "type": "STANDARD",
                   "explicitly_shared": False, "reference_count": 0,
                   "aligned_bidding_strategy_id": None},
        "campaign": None}
PARAMS = {"action": "CREATE_PAUSED_SEARCH", "name": "Synthetic campaign",
          "nonpolitical": True, "geo_ids": ["2528"], "language_ids": [],
          "negative_keywords": [{"text": "free", "match_type": "EXACT"}],
          "ad_groups": [{"name": "Example group", "cpc_bid_micros": 100000,
                         "keywords": [{"text": "example service", "match_type": "PHRASE"}],
                         "headlines": ["Example service", "Request a quote", "Compare options"],
                         "descriptions": ["See available options.", "Request a quote online."],
                         "final_url": "https://example.com/service"}]}


def existing(state="PAUSED"):
    base = copy.deepcopy(BASE)
    base["budget"]["reference_count"] = 1
    base["campaign"] = {"resource_name": CAMPAIGN, "name": "Existing synthetic",
                        "status": state, "channel": "SEARCH",
                        "budget_resource": BUDGET, "nonpolitical": True}
    return base


class SearchCandidateTests(unittest.TestCase):
    def test_complete_paused_dependency_tree(self):
        plan, counts = search.build(CFG, "example", PARAMS, BASE)
        self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
        self.assertEqual(plan.login_customer_id, LOGIN)
        self.assertEqual(plan.operation, search.OPERATION)
        self.assertIs(plan.body["validateOnly"], True)
        self.assertIs(plan.body["partialFailure"], False)
        self.assertEqual(counts, {"campaigns": 1, "ad_groups": 1, "positive_keywords": 1,
                                  "responsive_search_ads": 1, "geo_targets": 1,
                                  "languages": 0, "negative_keywords": 1, "operations": 6})
        ops = plan.body["mutateOperations"]
        rows = [(next(iter(op)), next(iter(op.values()))["create"]) for op in ops]
        campaign = rows[0][1]
        self.assertEqual(campaign["resourceName"], f"customers/{CUSTOMER}/campaigns/-1")
        self.assertEqual(campaign["campaignBudget"], BUDGET)
        self.assertEqual(campaign["geoTargetTypeSetting"]["positiveGeoTargetType"], "PRESENCE")
        self.assertIs(campaign["networkSettings"]["targetContentNetwork"], False)
        self.assertIs(campaign["networkSettings"]["targetPartnerSearchNetwork"], False)
        for kind, body in rows:
            if kind in ("campaignOperation", "adGroupOperation", "adGroupCriterionOperation", "adGroupAdOperation"):
                self.assertEqual(body["status"], "PAUSED")
            if kind == "adGroupOperation":
                self.assertEqual(body["campaign"], campaign["resourceName"])
                self.assertEqual(body["cpcBidMicros"], "100000")
        self.assertEqual(rows[2][1]["adGroup"], rows[1][1]["resourceName"])
        self.assertEqual(rows[3][1]["adGroup"], rows[1][1]["resourceName"])
        self.assertTrue(rows[-1][1]["negative"])
        self.assertFalse(any("language" in body for _, body in rows))
        self.assertNotIn("campaignBudgetOperation", [kind for kind, _ in rows])

    def test_lifecycle_candidates_and_state_guards(self):
        cases = [
            ({"action": "RENAME_PAUSED", "name": "Changed"}, "PAUSED",
             {"update": {"resourceName": CAMPAIGN, "name": "Changed"}, "updateMask": "name"}),
            ({"action": "PAUSE"}, "ENABLED",
             {"update": {"resourceName": CAMPAIGN, "status": "PAUSED"}, "updateMask": "status"}),
            ({"action": "ENABLE_REVIEW"}, "PAUSED",
             {"update": {"resourceName": CAMPAIGN, "status": "ENABLED"}, "updateMask": "status"}),
            ({"action": "REMOVE_PAUSED_REVIEW"}, "PAUSED", {"remove": CAMPAIGN}),
        ]
        for params, state, op in cases:
            with self.subTest(params=params):
                plan, _ = search.build(CFG, "example", params, existing(state))
                self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/campaigns:mutate")
                self.assertEqual(plan.body, {"operations": [op], "validateOnly": True, "partialFailure": False})
                receipt = search.review(CFG, "example", params, existing(state))
                self.assertFalse(receipt["live_write_allowed"])
                self.assertEqual(receipt["signed_owner_approval"], "NOT_RUN")
                with self.assertRaises(Blocked):
                    search.build(CFG, "example", params, existing("ENABLED" if state == "PAUSED" else "PAUSED"))

    def test_account_and_budget_boundaries(self):
        for key, value in (("environment", "PRODUCTION"), ("schema_version", True),
                           ("customer_id", "1111111111"), ("login_customer_id", None),
                           ("max_daily_budget_micros", True), ("max_monthly_budget_micros", 1000)):
            with self.subTest(key=key), self.assertRaises(Blocked):
                search.build(CFG, "example", PARAMS, dict(BASE, **{key: value}))
        for key, value in (("resource_name", "customers/1111111111/campaignBudgets/123"),
                           ("amount_micros", 1000001), ("period", "CUSTOM_PERIOD"),
                           ("status", "REMOVED"), ("type", "FIXED_CPA"),
                           ("explicitly_shared", True), ("reference_count", 1),
                           ("aligned_bidding_strategy_id", "42")):
            with self.subTest(key=key):
                baseline = copy.deepcopy(BASE)
                baseline["budget"][key] = value
                with self.assertRaises(Blocked):
                    search.build(CFG, "example", PARAMS, baseline)
        with self.assertRaises(Blocked):
            search.build(dict(CFG, live_reads_enabled=True), "example", PARAMS, BASE)
        other = existing()
        other["campaign"]["budget_resource"] = "customers/1234567890/campaignBudgets/999"
        with self.assertRaises(Blocked):
            search.build(CFG, "example", {"action": "ENABLE_REVIEW"}, other)

    def test_reject_unknown_and_unsafe_parameters(self):
        edits = [
            lambda p: p.update(nonpolitical=False),
            lambda p: p.update(validateOnly=False),
            lambda p: p.update(geo_ids=[]),
            lambda p: p.update(geo_ids=["2528", "2528"]),
            lambda p: p.update(language_ids=["../1010"]),
            lambda p: p.update(language_ids=["1010"]),
            lambda p: p.update(ad_groups=[]),
            lambda p: p.update(name="bad\u202ename"),
            lambda p: p["ad_groups"][0].update(cpc_bid_micros=True),
            lambda p: p["ad_groups"][0].update(cpc_bid_micros=1000001),
            lambda p: p["ad_groups"][0].update(headlines=["One", "Two"]),
            lambda p: p["ad_groups"][0].update(headlines=["One", "ONE", "Three"]),
            lambda p: p["ad_groups"][0].update(descriptions=["x" * 91, "Other"]),
            lambda p: p["ad_groups"][0].update(keywords=[{"text": "bad!", "match_type": "EXACT"}]),
            lambda p: p["ad_groups"][0].update(keywords=[{"text": "example", "match_type": "BROAD"}]),
            lambda p: p["ad_groups"][0]["keywords"].append({"text": "EXAMPLE SERVICE", "match_type": "PHRASE"}),
            lambda p: p.update(negative_keywords=[{"text": "example service", "match_type": "EXACT"}]),
            lambda p: p["ad_groups"].append(copy.deepcopy(p["ad_groups"][0])),
            lambda p: p["ad_groups"][0].update(final_url="https://other.example/service"),
            lambda p: p["ad_groups"][0].update(final_url="https://example.com/service?secret=1"),
            lambda p: p["ad_groups"][0].update(final_url="http://example.com/service"),
            lambda p: p["ad_groups"][0].update(final_url="https://example.com:443/service"),
        ]
        for i, edit in enumerate(edits):
            with self.subTest(case=i):
                params = copy.deepcopy(PARAMS)
                edit(params)
                with self.assertRaises(Blocked):
                    search.build(CFG, "example", params, BASE)

    def test_receipt_binding_redaction_and_no_network(self):
        with patch.object(transport, "_http_json") as send, patch.object(transport, "get_credential") as credential:
            receipt = search.review(CFG, "example", PARAMS, BASE)
            updated = search.review(CFG, "example", dict(PARAMS, name="Different"), BASE)
            self.assertNotEqual(receipt["review_sha256"], updated["review_sha256"])
            base = copy.deepcopy(BASE)
            base["max_monthly_budget_micros"] += 1
            self.assertNotEqual(receipt["review_sha256"], search.review(CFG, "example", PARAMS, base)["review_sha256"])
            for secret in (CUSTOMER, LOGIN, BUDGET, PARAMS["name"], "example.com"):
                self.assertNotIn(secret, json.dumps(receipt))
            self.assertFalse(receipt["request_body_exported"])
            self.assertFalse(receipt["live_read_allowed"])
            self.assertFalse(receipt["live_write_allowed"])
            self.assertEqual(receipt["provider_validation"], "NOT_RUN")
            send.assert_not_called()
            credential.assert_not_called()

    def test_transport_rejects_new_candidate_even_with_fixture_flags(self):
        plan, _ = search.build(CFG, "example", PARAMS, BASE)
        # Synthetic checks only. Existing transport allowlist must not accept the
        # new operation, even if release constants are monkeypatched in a test.
        with patch.object(transport, "REAL_TRANSPORT_RELEASED", True), \
             patch.object(provider_validation, "VALIDATION_TRANSPORT_RELEASED", True), \
             patch.object(transport, "_http_json") as send:
            with self.assertRaises(Blocked):
                transport._send_validate_only(plan, "synthetic")
            with self.assertRaises(Blocked):
                transport._send_verified(plan, "googleads.googleapis.com", "synthetic")
            send.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)

    def test_cli_redacts_failures_and_only_returns_review(self):
        args = ["--config", "unused", "--client", "example", "--parameters", "p", "--baseline", "b"]
        with patch.object(search, "load_config", return_value=(None, CFG)), \
             patch.object(search.f, "load_json", side_effect=[(PARAMS, "a"), (BASE, "b")]), \
             redirect_stdout(io.StringIO()) as out:
            self.assertEqual(search.main(args), 0)
        self.assertFalse(json.loads(out.getvalue())["live_write_allowed"])
        with patch.object(search, "load_config", side_effect=Blocked("private detail")), \
             redirect_stdout(io.StringIO()) as out:
            self.assertEqual(search.main(args), 2)
        self.assertNotIn("private detail", out.getvalue())


if __name__ == "__main__":
    unittest.main()
