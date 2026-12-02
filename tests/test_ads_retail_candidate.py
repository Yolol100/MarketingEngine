"""Offline retail request and scope tests; no provider traffic."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_retail_candidate as retail, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG as SEARCH_CFG, BASE, CUSTOMER, LOGIN, BUDGET

CFG = copy.deepcopy(SEARCH_CFG)
CFG["clients"]["example"]["merchant_account_id"] = "987654321"
MERCHANT = {"schema_version": 1, "environment": "TEST", "ads_customer_id": CUSTOMER,
            "merchant_account_id": "987654321", "link_status": "LINKED",
            "feed_label": "NL", "product_scope": "ALL_ELIGIBLE_FEED_PRODUCTS",
            "inventory_type": "STANDARD_ONLINE_RETAIL", "website_origin": "https://example.com"}
PMAX = {"campaign_type": "RETAIL_PMAX_FEED_ONLY", "name": "Synthetic retail",
        "group_name": "Synthetic group", "nonpolitical": True, "geo_ids": ["2528"],
        "language_ids": ["1010"], "feed_label": "NL", "all_eligible_feed_products": True}
SHOPPING = dict(PMAX, campaign_type="STANDARD_SHOPPING",
                campaign_priority=0, cpc_bid_micros=100000)


class RetailCandidateTests(unittest.TestCase):
    def build(self, params, baseline=BASE, merchant=MERCHANT, cfg=CFG):
        return retail.build(cfg, "example", params, baseline, merchant)

    def test_shopping_dependency_graph(self):
        plan, counts = self.build(SHOPPING)
        self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
        self.assertEqual(plan.login_customer_id, LOGIN)
        self.assertIs(plan.body["validateOnly"], True)
        self.assertIs(plan.body["partialFailure"], False)
        ops = plan.body["mutateOperations"]
        self.assertEqual(counts["operations"], 6)
        campaign = ops[0]["campaignOperation"]["create"]
        self.assertEqual(campaign["campaignBudget"], BUDGET)
        self.assertEqual(campaign["status"], "PAUSED")
        self.assertEqual(campaign["advertisingChannelType"], "SHOPPING")
        self.assertEqual(campaign["shoppingSetting"], {
            "merchantId": MERCHANT["merchant_account_id"], "feedLabel": "NL",
            "enableLocal": False, "campaignPriority": 0})
        self.assertEqual(campaign["manualCpc"], {})
        group = ops[3]["adGroupOperation"]["create"]
        self.assertEqual(group["campaign"], campaign["resourceName"])
        self.assertEqual(group["type"], "SHOPPING_PRODUCT_ADS")
        self.assertEqual(group["status"], "PAUSED")
        ad = ops[4]["adGroupAdOperation"]["create"]
        self.assertEqual(ad["adGroup"], group["resourceName"])
        self.assertEqual(ad["status"], "PAUSED")
        self.assertEqual(ad["ad"], {"shoppingProductAd": {}})
        listing = ops[5]["adGroupCriterionOperation"]["create"]
        self.assertEqual(listing["adGroup"], group["resourceName"])
        self.assertEqual(listing["listingGroup"], {"type": "UNIT"})
        self.assertEqual(listing["cpcBidMicros"], "100000")
        self.assertFalse(any("campaignBudgetOperation" in op for op in ops))

    def test_retail_pmax_minimum_tree(self):
        plan, counts = self.build(PMAX)
        self.assertEqual(counts["operations"], 5)
        ops = plan.body["mutateOperations"]
        campaign = ops[0]["campaignOperation"]["create"]
        self.assertEqual(campaign["advertisingChannelType"], "PERFORMANCE_MAX")
        self.assertEqual(campaign["status"], "PAUSED")
        self.assertEqual(campaign["maximizeConversionValue"], {})
        self.assertTrue(campaign["brandGuidelinesEnabled"])
        self.assertNotIn("urlExpansionOptOut", campaign)
        self.assertEqual(campaign["assetAutomationSettings"], [{
            "assetAutomationType": "FINAL_URL_EXPANSION_TEXT_ASSET_AUTOMATION",
            "assetAutomationStatus": "OPTED_OUT"}])
        self.assertNotIn("campaignPriority", campaign["shoppingSetting"])
        group = ops[3]["assetGroupOperation"]["create"]
        self.assertEqual(group["status"], "PAUSED")
        self.assertEqual(group["campaign"], campaign["resourceName"])
        self.assertEqual(ops[4]["assetGroupListingGroupFilterOperation"]["create"],
                         {"assetGroup": group["resourceName"], "type": "UNIT_INCLUDED",
                          "listingSource": "SHOPPING"})
        for op in ops:
            self.assertFalse(set(op) & {"assetOperation", "assetGroupAssetOperation",
                                       "campaignAssetOperation", "campaignBudgetOperation"})

    def test_merchant_and_feed_boundaries(self):
        for key, value in [
            ("schema_version", True), ("environment", "PRODUCTION"),
            ("ads_customer_id", "1111111111"), ("merchant_account_id", "123"),
            ("link_status", "PENDING"), ("feed_label", "DE"),
            ("product_scope", "UNKNOWN"), ("inventory_type", "LOCAL_INVENTORY"),
            ("website_origin", "https://other.example"),
        ]:
            with self.subTest(key=key), self.assertRaises(Blocked):
                self.build(PMAX, merchant=dict(MERCHANT, **{key: value}))
        cfg = copy.deepcopy(CFG)
        merchant = dict(MERCHANT, merchant_account_id=str(2**63))
        cfg["clients"]["example"]["merchant_account_id"] = merchant["merchant_account_id"]
        with self.assertRaisesRegex(Blocked, "MERCHANT_ID_RANGE"):
            self.build(PMAX, merchant=merchant, cfg=cfg)
        with self.assertRaises(Blocked):
            self.build(PMAX, cfg=SEARCH_CFG)

    def test_reject_unsupported_types_and_parameters(self):
        for changes in [
            {"campaign_type": "NON_RETAIL_PMAX"}, {"feed_label": "nl"},
            {"all_eligible_feed_products": False}, {"all_eligible_feed_products": 1},
            {"nonpolitical": False}, {"geo_ids": []}, {"language_ids": ["1010", "1010"]},
            {"campaign_priority": 1}, {"cpc_bid_micros": 1}, {"validateOnly": False},
            {"brandGuidelinesEnabled": False}, {"assets": []},
        ]:
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.build(dict(PMAX, **changes))
        for changes in [{"campaign_priority": 3}, {"campaign_priority": True},
                        {"cpc_bid_micros": 0}, {"cpc_bid_micros": 1000001}]:
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.build(dict(SHOPPING, **changes))
        base = copy.deepcopy(BASE)
        base["budget"]["explicitly_shared"] = True
        with self.assertRaises(Blocked):
            self.build(PMAX, baseline=base)
        with self.assertRaises(Blocked):
            self.build(PMAX, cfg=dict(CFG, live_reads_enabled=True))

    def test_receipt_binding_and_redaction(self):
        result = retail.review(CFG, "example", PMAX, BASE, MERCHANT)
        changed = retail.review(CFG, "example", dict(PMAX, name="Changed"), BASE, MERCHANT)
        self.assertNotEqual(result["review_sha256"], changed["review_sha256"])
        self.assertEqual(result["product_scope"], "ALL_ELIGIBLE_FEED_PRODUCTS")
        self.assertFalse(result["merchant_link_and_inventory_verified"])
        self.assertFalse(result["conversion_value_measurement_verified"])
        self.assertEqual(result["provider_validation"], "NOT_RUN")
        self.assertFalse(result["live_write_allowed"])
        for raw in (CUSTOMER, LOGIN, MERCHANT["merchant_account_id"], "example.com", PMAX["name"]):
            self.assertNotIn(raw, json.dumps(result))

    def test_retail_candidates_have_no_transport(self):
        for params in (SHOPPING, PMAX):
            plan, _ = self.build(params)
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


if __name__ == "__main__":
    unittest.main()
