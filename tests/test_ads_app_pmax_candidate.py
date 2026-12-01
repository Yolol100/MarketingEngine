"""Synthetic App install/non-retail PMax requests; no provider traffic."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_app_pmax_candidate as candidate, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, BASE, CUSTOMER, LOGIN, BUDGET
from test_ads_visual_candidate import image


COMMON = {"name": "Synthetic campaign", "group_name": "Synthetic group",
          "nonpolitical": True, "geo_ids": ["2528"], "language_ids": ["1010"]}
APP = dict(COMMON, campaign_type="APP_INSTALL", app={
    "customer_id": CUSTOMER, "store": "GOOGLE_APP_STORE",
    "app_id": "com.example.synthetic", "published": True, "owner_use_approved": True},
    target_cpi_micros=100000, download_conversion={
        "resource_name": f"customers/{CUSTOMER}/conversionActions/99",
        "app_id": "com.example.synthetic", "store": "GOOGLE_APP_STORE",
        "category": "DOWNLOAD", "status": "ENABLED", "owner_use_approved": True},
    headlines=["Example app", "Explore features"],
    descriptions=["Download the example app."], store_generated_assets_acknowledged=True)
PMAX = dict(COMMON, campaign_type="STANDARD_PMAX", final_url="https://example.com/service",
            business_name="Example", headlines=["Example service", "Request a quote", "Explore options"],
            long_headlines=["Explore the example service and request a quote"],
            descriptions=["See available options.", "Request more information online."],
            images={"landscape": image(10, 1200, 628), "square": image(11, 600, 600),
                    "logo": image(12, 128, 128)},
            conversion_goal={"customer_id": CUSTOMER, "category": "LEAD",
                             "account_default_only": True,
                             "primary_action_ids": [f"customers/{CUSTOMER}/conversionActions/42"],
                             "owner_use_approved": True},
            remaining_automation_acknowledged=True)


class AppPmaxCandidateTests(unittest.TestCase):
    def build(self, params, baseline=BASE, cfg=CFG):
        return candidate.build(cfg, "example", params, baseline)

    def test_android_install_campaign(self):
        p, counts = self.build(APP)
        self.assertEqual(p.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
        self.assertEqual(p.login_customer_id, LOGIN)
        self.assertTrue(p.body["validateOnly"])
        self.assertFalse(p.body["partialFailure"])
        ops = p.body["mutateOperations"]
        self.assertEqual(counts["operations"], 5)
        campaign = ops[0]["campaignOperation"]["create"]
        self.assertEqual(campaign["status"], "PAUSED")
        self.assertEqual(campaign["campaignBudget"], BUDGET)
        self.assertEqual(campaign["advertisingChannelType"], "MULTI_CHANNEL")
        self.assertEqual(campaign["advertisingChannelSubType"], "APP_CAMPAIGN")
        self.assertEqual(campaign["appCampaignSetting"], {
            "appStore": "GOOGLE_APP_STORE", "appId": "com.example.synthetic",
            "biddingStrategyGoalType": "OPTIMIZE_INSTALLS_TARGET_INSTALL_COST"})
        self.assertEqual(campaign["targetCpa"], {"targetCpaMicros": "100000"})
        self.assertEqual(campaign["selectiveOptimization"]["conversionActions"],
                         [APP["download_conversion"]["resource_name"]])
        self.assertIn("location", ops[1]["campaignCriterionOperation"]["create"])
        self.assertIn("language", ops[2]["campaignCriterionOperation"]["create"])
        group = ops[3]["adGroupOperation"]["create"]
        self.assertEqual(group["status"], "PAUSED")
        self.assertEqual(group["campaign"], campaign["resourceName"])
        self.assertNotIn("type", group)
        self.assertNotIn("targetCpaMicros", group)
        ad = ops[4]["adGroupAdOperation"]["create"]
        self.assertEqual(ad["status"], "ENABLED")
        self.assertEqual(ad["adGroup"], group["resourceName"])
        self.assertEqual(ad["ad"]["appAd"]["headlines"], [{"text": t} for t in APP["headlines"]])
        self.assertNotIn("finalUrls", ad["ad"])
        self.assertFalse(any("adGroupCriterionOperation" in op for op in ops))
        self.assertFalse(any("campaignBudgetOperation" in op for op in ops))

    def test_ios_install_campaign(self):
        params = copy.deepcopy(APP)
        params["app"].update(store="APPLE_APP_STORE", app_id="123456789")
        params["download_conversion"].update(store="APPLE_APP_STORE", app_id="123456789")
        plan, _ = self.build(params)
        self.assertEqual(plan.body["mutateOperations"][0]["campaignOperation"]["create"]["appCampaignSetting"],
                         {"appStore": "APPLE_APP_STORE", "appId": "123456789",
                          "biddingStrategyGoalType": "OPTIMIZE_INSTALLS_TARGET_INSTALL_COST"})

    def test_app_scope_bid_and_conversion_guards(self):
        edits = [
            lambda p: p["app"].update(customer_id="1111111111"),
            lambda p: p["app"].update(published=False),
            lambda p: p["app"].update(owner_use_approved=False),
            lambda p: p["app"].update(app_id="https://example.com"),
            lambda p: p["app"].update(store="UNKNOWN"),
            lambda p: p["app"].update(app_id="com." + "a" * 255),
            lambda p: p["app"].update(store="APPLE_APP_STORE", app_id="com.example.synthetic"),
            lambda p: p["download_conversion"].update(app_id="com.other.app"),
            lambda p: p["download_conversion"].update(store="APPLE_APP_STORE"),
            lambda p: p["download_conversion"].update(category="PURCHASE"),
            lambda p: p["download_conversion"].update(status="REMOVED"),
            lambda p: p["download_conversion"].update(resource_name="customers/1111111111/conversionActions/99"),
            lambda p: p["download_conversion"].update(resource_name=f"customers/{CUSTOMER}/conversionActions/{2**63}"),
            lambda p: p.update(target_cpi_micros=True),
            lambda p: p.update(target_cpi_micros=0),
            lambda p: p.update(target_cpi_micros=1000001),
            lambda p: p.update(headlines=["One"]),
            lambda p: p.update(store_generated_assets_acknowledged=False),
            lambda p: p.update(ad_group_bid_micros=1),
            lambda p: p.update(campaign_type="APP_ENGAGEMENT"),
        ]
        for i, edit in enumerate(edits):
            with self.subTest(case=i):
                params = copy.deepcopy(APP)
                edit(params)
                with self.assertRaises(Blocked):
                    self.build(params)

    def test_standard_pmax_atomic_brand_and_asset_group(self):
        p, counts = self.build(PMAX)
        self.assertTrue(p.body["validateOnly"])
        self.assertFalse(p.body["partialFailure"])
        ops = p.body["mutateOperations"]
        self.assertEqual(counts["text_asset_creates"], 7)
        self.assertEqual(counts["campaign_asset_links"], 2)
        self.assertEqual(counts["asset_group_links"], 8)
        self.assertEqual(counts["operations"], 21)
        rows = [(next(iter(op)), next(iter(op.values()))["create"]) for op in ops]
        campaign_index = next(i for i, (kind, _) in enumerate(rows) if kind == "campaignOperation")
        campaign = rows[campaign_index][1]
        self.assertEqual(campaign["advertisingChannelType"], "PERFORMANCE_MAX")
        self.assertTrue(campaign["brandGuidelinesEnabled"])
        self.assertEqual(campaign["maximizeConversions"], {})
        self.assertEqual(campaign["status"], "PAUSED")
        self.assertNotIn("shoppingSetting", campaign)
        self.assertNotIn("advertisingChannelSubType", campaign)
        self.assertNotIn("urlExpansionOptOut", campaign)
        self.assertEqual({r["assetAutomationType"] for r in campaign["assetAutomationSettings"]},
                         set(candidate.PMAX_AUTOMATIONS))
        self.assertTrue(all(r["assetAutomationStatus"] == "OPTED_OUT"
                            for r in campaign["assetAutomationSettings"]))
        brand = [row for kind, row in rows if kind == "campaignAssetOperation"]
        self.assertEqual({row["fieldType"] for row in brand}, {"BUSINESS_NAME", "LOGO"})
        self.assertTrue(all(row["campaign"] == campaign["resourceName"] for row in brand))
        group_index = next(i for i, (kind, _) in enumerate(rows) if kind == "assetGroupOperation")
        group = rows[group_index][1]
        self.assertEqual(group["status"], "PAUSED")
        self.assertEqual(group["finalUrls"], [PMAX["final_url"]])
        self.assertEqual(group["campaign"], campaign["resourceName"])
        linked = [row for kind, row in rows if kind == "assetGroupAssetOperation"]
        counts_by_type = {typ: sum(row["fieldType"] == typ for row in linked)
                          for typ in {"HEADLINE", "LONG_HEADLINE", "DESCRIPTION",
                                      "MARKETING_IMAGE", "SQUARE_MARKETING_IMAGE"}}
        self.assertEqual(counts_by_type, {"HEADLINE": 3, "LONG_HEADLINE": 1, "DESCRIPTION": 2,
                                          "MARKETING_IMAGE": 1, "SQUARE_MARKETING_IMAGE": 1})
        self.assertTrue(all(row["assetGroup"] == group["resourceName"] for row in linked))
        self.assertFalse(any(row["fieldType"] in {"BUSINESS_NAME", "LOGO"} for row in linked))
        # Every temporary reference points to an earlier unique creation.
        created = {}
        for i, (kind, row) in enumerate(rows):
            resource = row.get("resourceName")
            if resource:
                ident = resource.rsplit("/", 1)[1]
                self.assertNotIn(ident, created)
                created[ident] = i
            for field in ("campaign", "assetGroup", "asset"):
                ref = row.get(field, "")
                ident = ref.rsplit("/", 1)[-1]
                if ident.startswith("-"):
                    self.assertIn(ident, created)
                    self.assertLess(created[ident], i)
        self.assertFalse(any(kind in {"assetGroupListingGroupFilterOperation", "campaignBudgetOperation"}
                             for kind, _ in rows))

    def test_nonretail_assets_goals_and_automation_guards(self):
        edits = [
            lambda p: p.update(final_url="https://other.example/service"),
            lambda p: p.update(final_url="https://example.com/service?private=1"),
            lambda p: p.update(business_name="x" * 26),
            lambda p: p.update(headlines=["One", "Two"]),
            lambda p: p.update(headlines=["One", "ONE", "Three"]),
            lambda p: p.update(long_headlines=[]),
            lambda p: p.update(descriptions=["x" * 61, "y" * 62]),
            lambda p: p["images"]["square"].update(width=299),
            lambda p: p["images"]["logo"].update(resource_name=PMAX["images"]["square"]["resource_name"]),
            lambda p: p["images"]["logo"].update(owner_use_approved=False),
            lambda p: p["conversion_goal"].update(category="DOWNLOAD"),
            lambda p: p["conversion_goal"].update(account_default_only=False),
            lambda p: p["conversion_goal"].update(primary_action_ids=[]),
            lambda p: p["conversion_goal"].update(primary_action_ids=["customers/1111111111/conversionActions/42"]),
            lambda p: p.update(remaining_automation_acknowledged=False),
            lambda p: p.update(shoppingSetting={}),
            lambda p: p.update(validateOnly=False),
        ]
        for i, edit in enumerate(edits):
            with self.subTest(case=i):
                params = copy.deepcopy(PMAX)
                edit(params)
                with self.assertRaises(Blocked):
                    self.build(params)

    def test_shared_account_budget_and_environment_rejected(self):
        for params in (APP, PMAX):
            for changes in ({"environment": "PRODUCTION"}, {"customer_id": "1111111111"},
                            {"max_monthly_budget_micros": 1}):
                with self.subTest(kind=params["campaign_type"], changes=changes), self.assertRaises(Blocked):
                    self.build(params, dict(BASE, **changes))
            shared = copy.deepcopy(BASE)
            shared["budget"]["explicitly_shared"] = True
            with self.assertRaises(Blocked):
                self.build(params, shared)
            with self.assertRaises(Blocked):
                self.build(params, cfg=dict(CFG, live_reads_enabled=True))

    def test_redacted_receipt_binds_declarations_and_blocks_transport(self):
        for params in (APP, PMAX):
            p, _ = self.build(params)
            result = candidate.review(CFG, "example", params, BASE)
            updated = candidate.review(CFG, "example", dict(params, name="Changed"), BASE)
            self.assertNotEqual(result["review_sha256"], updated["review_sha256"])
            self.assertFalse(result["live_read_allowed"])
            self.assertFalse(result["live_write_allowed"])
            self.assertFalse(result["automated_asset_behavior_verified"])
            self.assertEqual(result["provider_validation"], "NOT_RUN")
            for private in (CUSTOMER, LOGIN, BUDGET, "example.com", "com.example.synthetic"):
                self.assertNotIn(private, json.dumps(result))
            with patch.object(transport, "REAL_TRANSPORT_RELEASED", True), \
                 patch.object(provider_validation, "VALIDATION_TRANSPORT_RELEASED", True), \
                 patch.object(transport, "_http_json") as send:
                with self.assertRaises(Blocked):
                    transport._send_validate_only(p, "fixture")
                with self.assertRaises(Blocked):
                    transport._send_verified(p, "googleads.googleapis.com", "fixture")
                send.assert_not_called()
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)


if __name__ == "__main__":
    unittest.main()
