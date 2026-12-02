"""Synthetic Search edit plans; no Google, customer data or signing."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_search_edit_candidate as edit, ads_campaign_approval
from marketing_engine import transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, CUSTOMER, LOGIN, CAMPAIGN, BUDGET, existing

GROUP = f"customers/{CUSTOMER}/adGroups/321"
KEY = f"customers/{CUSTOMER}/adGroupCriteria/321~51"
CRITERION = f"customers/{CUSTOMER}/campaignCriteria/456~52"
ASSET = f"customers/{CUSTOMER}/assets/61"
LINK = f"customers/{CUSTOMER}/campaignAssets/456~61~SITELINK"
KW = {"text": "example service", "match_type": "EXACT"}
OBS = {"snapshot_sha256": "a"*64, "experiment_type": "BASE",
       "has_active_experiment": False, "dependent_campaign_count": 0,
       "inventory_complete_declared": True}
GROUP_ROW = {"resource_name": GROUP, "campaign": CAMPAIGN, "type": "SEARCH_STANDARD",
             "status": "PAUSED", "cpc_bid_micros": 100000}
KEY_ROW = {"resource_name": KEY, "ad_group": GROUP, "negative": False,
           "status": "PAUSED", "keyword": KW}
NEG_ROW = {"resource_name": CRITERION, "campaign": CAMPAIGN, "negative": True,
           "status": "ENABLED", "keyword": KW}
LOC = {"geo_id": "2528", "negative": False, "eligible_declared": True,
       "existing_positive_count": 2}
LOC_ROW = {"resource_name": CRITERION, "campaign": CAMPAIGN, "geo_id": "2528",
           "negative": False, "status": "ENABLED"}
ASSET_ROW = {"resource_name": ASSET, "field_type": "SITELINK", "asset_type": "SITELINK",
             "owner_use_approved": True, "final_url": "https://example.com/service",
             "link_state": "ABSENT", "link_source": None}
BID = {"strategy_type": "MANUAL_CPC", "portfolio_resource": None,
       "settings_sha256": "b"*64}


def params(action, **values):
    return copy.deepcopy({"action": action, "observation": OBS, **values})


def baseline():
    return existing("PAUSED")


def cases():
    return [
        (params("KEYWORD_ADD", group=GROUP_ROW, keyword=KW, conflict_reviewed=True),
         {"adGroupCriterionOperation": {"create": {"adGroup": GROUP, "status": "PAUSED",
             "keyword": {"text": KW["text"], "matchType": "EXACT"}}}}),
        (params("KEYWORD_PAUSE", group=GROUP_ROW, criterion=dict(KEY_ROW, status="ENABLED")),
         {"adGroupCriterionOperation": {"update": {"resourceName": KEY, "status": "PAUSED"},
             "updateMask": "status"}}),
        (params("KEYWORD_RESUME_REVIEW", group=GROUP_ROW, criterion=KEY_ROW, conflict_reviewed=True),
         {"adGroupCriterionOperation": {"update": {"resourceName": KEY, "status": "ENABLED"},
             "updateMask": "status"}}),
        (params("KEYWORD_REMOVE_REVIEW", group=GROUP_ROW, criterion=KEY_ROW, impact_acknowledged=True),
         {"adGroupCriterionOperation": {"remove": KEY}}),
        (params("NEGATIVE_KEYWORD_ADD", keyword=KW, conflict_reviewed=True),
         {"campaignCriterionOperation": {"create": {"campaign": CAMPAIGN, "negative": True,
             "keyword": {"text": KW["text"], "matchType": "EXACT"}}}}),
        (params("NEGATIVE_KEYWORD_REMOVE_REVIEW", criterion=NEG_ROW, impact_acknowledged=True),
         {"campaignCriterionOperation": {"remove": CRITERION}}),
        (params("LOCATION_ADD", location=LOC, conflict_reviewed=True),
         {"campaignCriterionOperation": {"create": {"campaign": CAMPAIGN, "negative": False,
             "location": {"geoTargetConstant": "geoTargetConstants/2528"}}}}),
        (params("LOCATION_REMOVE_REVIEW", location=LOC, criterion=LOC_ROW, impact_acknowledged=True),
         {"campaignCriterionOperation": {"remove": CRITERION}}),
        (params("ASSET_LINK", asset=ASSET_ROW),
         {"campaignAssetOperation": {"create": {"campaign": CAMPAIGN, "asset": ASSET, "fieldType": "SITELINK"}}}),
        (params("ASSET_UNLINK_REVIEW", asset=dict(ASSET_ROW, link_state="ENABLED", link_source="ADVERTISER"),
                impact_acknowledged=True),
         {"campaignAssetOperation": {"remove": LINK}}),
        (params("CPC_BID_REVIEW", group=GROUP_ROW, bidding=BID, new_cpc_micros=200000),
         {"adGroupOperation": {"update": {"resourceName": GROUP, "cpcBidMicros": "200000"},
             "updateMask": "cpcBidMicros"}}),
        (params("BIDDING_STRATEGY_REVIEW", bidding=BID, target_cpa_micros=200000,
                conversion_qa_sha256="c"*64, learning_and_spend_acknowledged=True),
         {"campaignOperation": {"update": {"resourceName": CAMPAIGN,
             "maximizeConversions": {"targetCpaMicros": "200000"}},
             "updateMask": "maximizeConversions.targetCpaMicros"}}),
        (params("BUDGET_REVIEW", new_daily_micros=800000, minimum_budget_micros=100000,
                budget_impact_acknowledged=True),
         {"campaignBudgetOperation": {"update": {"resourceName": BUDGET, "amountMicros": "800000"},
             "updateMask": "amountMicros"}}),
    ]


class SearchEditTests(unittest.TestCase):
    def build(self, p, b=None):
        return edit.build(CFG, "example", p, baseline() if b is None else b)

    def test_exact_operations_for_all_thirteen_actions(self):
        self.assertEqual({p["action"] for p, _ in cases()}, set(edit.FIELDS))
        for p, op in cases():
            with self.subTest(action=p["action"]):
                plan = self.build(p)
                self.assertEqual(plan.operation, edit.OPERATION)
                self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
                self.assertEqual(plan.login_customer_id, LOGIN)
                self.assertEqual(plan.body, {"mutateOperations": [op],
                                             "validateOnly": True, "partialFailure": False})

    def test_paused_parent_and_exact_account_budget_dependency_scope(self):
        p, _ = cases()[0]
        for key, value in (("environment", "PRODUCTION"), ("customer_id", "1111111111"),
                           ("max_monthly_budget_micros", 1)):
            with self.subTest(key=key), self.assertRaises(Blocked):
                self.build(p, dict(baseline(), **{key: value}))
        for key, value in (("status", "ENABLED"), ("channel", "DISPLAY"),
                           ("resource_name", "customers/1111111111/campaigns/456")):
            b = baseline()
            b["campaign"][key] = value
            with self.assertRaises(Blocked):
                self.build(p, b)
        b = baseline()
        b["budget"]["explicitly_shared"] = True
        with self.assertRaises(Blocked):
            self.build(p, b)
        for key, value in (("inventory_complete_declared", False), ("experiment_type", "EXPERIMENT"),
                           ("dependent_campaign_count", 1), ("snapshot_sha256", "0"*64)):
            q = copy.deepcopy(p)
            q["observation"][key] = value
            with self.assertRaises(Blocked):
                self.build(q)
        with self.assertRaises(Blocked):
            self.build(dict(p, validateOnly=False))

    def test_keyword_identity_scope_state_and_conflict_review(self):
        for row in (dict(GROUP_ROW, campaign="customers/1234567890/campaigns/999"),
                    dict(GROUP_ROW, resource_name="customers/1111111111/adGroups/321"),
                    dict(GROUP_ROW, type="DISPLAY_STANDARD")):
            with self.assertRaises(Blocked):
                self.build(params("KEYWORD_ADD", group=row, keyword=KW, conflict_reviewed=True))
        for row in (dict(KEY_ROW, resource_name=f"customers/{CUSTOMER}/adGroupCriteria/999~51"),
                    dict(KEY_ROW, negative=True), dict(KEY_ROW, status="ENABLED")):
            with self.assertRaises(Blocked):
                self.build(params("KEYWORD_REMOVE_REVIEW", group=GROUP_ROW, criterion=row,
                                  impact_acknowledged=True))
        with self.assertRaises(Blocked):
            self.build(params("NEGATIVE_KEYWORD_ADD", keyword=KW, conflict_reviewed=False))
        with self.assertRaises(Blocked):
            self.build(params("NEGATIVE_KEYWORD_REMOVE_REVIEW", criterion=dict(NEG_ROW, negative=False),
                              impact_acknowledged=True))

    def test_location_does_not_remove_last_positive_or_add_language(self):
        with self.assertRaises(Blocked):
            self.build(params("LOCATION_REMOVE_REVIEW", location=dict(LOC, existing_positive_count=1),
                              criterion=LOC_ROW, impact_acknowledged=True))
        with self.assertRaises(Blocked):
            self.build(params("LOCATION_REMOVE_REVIEW", location=LOC, criterion=dict(LOC_ROW, geo_id="999"),
                              impact_acknowledged=True))
        p = params("LOCATION_ADD", location=dict(LOC, negative=True), conflict_reviewed=True)
        self.assertTrue(self.build(p).body["mutateOperations"][0]["campaignCriterionOperation"]["create"]["negative"])
        with self.assertRaises(Blocked):
            self.build(params("LANGUAGE_ADD", language_id="1010"))

    def test_asset_ownership_and_link_only(self):
        for row in (dict(ASSET_ROW, final_url="https://other.example/service"),
                    dict(ASSET_ROW, owner_use_approved=False),
                    dict(ASSET_ROW, link_state="ENABLED"),
                    dict(ASSET_ROW, resource_name="customers/1111111111/assets/61")):
            with self.assertRaises(Blocked):
                self.build(params("ASSET_LINK", asset=row))
        auto = dict(ASSET_ROW, link_state="ENABLED", link_source="AUTOMATICALLY_CREATED")
        with self.assertRaises(Blocked):
            self.build(params("ASSET_UNLINK_REVIEW", asset=auto, impact_acknowledged=True))
        callout = dict(ASSET_ROW, field_type="CALLOUT", asset_type="CALLOUT", final_url=None)
        plan = self.build(params("ASSET_LINK", asset=callout))
        self.assertEqual(plan.body["mutateOperations"][0]["campaignAssetOperation"]["create"]["fieldType"], "CALLOUT")

    def test_bid_and_budget_safeguards(self):
        for new in (True, 0, 100000, 1000001):
            with self.assertRaises(Blocked):
                self.build(params("CPC_BID_REVIEW", group=GROUP_ROW, bidding=BID, new_cpc_micros=new))
        for bid in (dict(BID, portfolio_resource="portfolio"), dict(BID, strategy_type="MAXIMIZE_CONVERSIONS")):
            with self.assertRaises(Blocked):
                self.build(params("BIDDING_STRATEGY_REVIEW", bidding=bid, target_cpa_micros=100000,
                                  conversion_qa_sha256="c"*64, learning_and_spend_acknowledged=True))
        for new in (True, 0, 99999, 1000000, 1000001):
            with self.assertRaises(Blocked):
                self.build(params("BUDGET_REVIEW", new_daily_micros=new, minimum_budget_micros=100000,
                                  budget_impact_acknowledged=True))
        with self.assertRaises(Blocked):
            self.build(params("BUDGET_REVIEW", new_daily_micros=800000, minimum_budget_micros=100000,
                              budget_impact_acknowledged=False))
        b = baseline()
        b["max_daily_budget_micros"] = 2000000
        b["max_monthly_budget_micros"] = 61000000
        plan = self.build(params("BUDGET_REVIEW", new_daily_micros=1500000, minimum_budget_micros=100000,
                                 budget_impact_acknowledged=True), b)
        self.assertEqual(plan.body["mutateOperations"][0]["campaignBudgetOperation"]["update"]["amountMicros"],
                         "1500000")

    def test_all_actions_blocked_from_approval_and_transports(self):
        for p, _ in cases():
            with self.subTest(action=p["action"]):
                plan = self.build(p)
                r = edit.review(CFG, "example", p, baseline())
                self.assertFalse(r["live_write_allowed"])
                self.assertEqual(r["signed_owner_approval"], "UNSUPPORTED_ACTION")
                self.assertIsNone(r["v1_approval_action"])
                self.assertEqual(r["provider_validation"], "NOT_RUN")
                for private in (CUSTOMER, LOGIN, CAMPAIGN, GROUP, KW["text"], ASSET):
                    self.assertNotIn(private, json.dumps(r))
                with self.assertRaises(Blocked):
                    ads_campaign_approval.payload(CFG, "example", p, baseline())
                with patch.object(transport, "REAL_TRANSPORT_RELEASED", True), \
                     patch.object(provider_validation, "VALIDATION_TRANSPORT_RELEASED", True), \
                     patch.object(transport, "_http_json") as send:
                    with self.assertRaises(Blocked):
                        transport._send_validate_only(plan, "fixture")
                    with self.assertRaises(Blocked):
                        transport._send_verified(plan, "googleads.googleapis.com", "fixture")
                    send.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)

    def test_review_digest_binds_declarations_even_without_request_change(self):
        p, _ = cases()[0]
        q = copy.deepcopy(p)
        q["observation"]["snapshot_sha256"] = "b"*64
        a = edit.review(CFG, "example", p, baseline())
        b = edit.review(CFG, "example", q, baseline())
        self.assertEqual(a["validate_only_plan_sha256"], b["validate_only_plan_sha256"])
        self.assertNotEqual(a["review_sha256"], b["review_sha256"])


if __name__ == "__main__":
    unittest.main()
