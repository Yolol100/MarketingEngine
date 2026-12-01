"""Synthetic-only visual campaign tests; no provider calls."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_visual_candidate as visual, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, BASE, CUSTOMER, BUDGET


def image(id, w, h):
    return {"resource_name": f"customers/{CUSTOMER}/assets/{id}",
            "width": w, "height": h, "mime_type": "image/png",
            "owner_use_approved": True}


DISPLAY = {
    "campaign_type": "STANDARD_DISPLAY", "name": "Synthetic display",
    "group_name": "Synthetic group", "nonpolitical": True,
    "geo_ids": ["2528"], "language_ids": ["1010"], "business_name": "Example",
    "headlines": ["Example service"], "descriptions": ["Request a quote."],
    "final_url": "https://example.com/service",
    "images": {"landscape": image(10, 1200, 628), "square": image(11, 600, 600),
               "logo": image(12, 128, 128)},
    "long_headline": "Find out more", "cpc_bid_micros": 100000,
    "placement_domains": ["example.org"],
}
DEMAND = {k: copy.deepcopy(v) for k, v in DISPLAY.items()
          if k not in ("long_headline", "cpc_bid_micros", "placement_domains")}
DEMAND.update(campaign_type="DEMAND_GEN_DISCOVER_IMAGE",
              minimum_budget={"currency": "EUR", "daily_micros": 1000000,
                              "source": "DECLARED_V26_CURRENCY_CONSTANT"},
              audience={"resource_name": f"customers/{CUSTOMER}/audiences/321",
                        "owner_use_approved": True,
                        "eligible_non_sensitive_no_customer_match": True},
              discover_only=True)


class VisualCandidateTests(unittest.TestCase):
    def build(self, params, baseline=BASE):
        return visual.build(CFG, "example", params, baseline)

    def test_display_graph(self):
        p, counts = self.build(DISPLAY)
        self.assertTrue(p.body["validateOnly"])
        self.assertFalse(p.body["partialFailure"])
        self.assertEqual(counts["operations"], 6)
        ops = p.body["mutateOperations"]
        campaign = ops[0]["campaignOperation"]["create"]
        group = ops[1]["adGroupOperation"]["create"]
        self.assertEqual(campaign["advertisingChannelType"], "DISPLAY")
        self.assertEqual(campaign["campaignBudget"], BUDGET)
        self.assertEqual(group["type"], "DISPLAY_STANDARD")
        self.assertFalse(group["optimizedTargetingEnabled"])
        self.assertEqual(group["targetingSetting"]["targetRestrictions"],
                         [{"targetingDimension": "PLACEMENT", "bidOnly": False}])
        self.assertEqual(ops[2]["adGroupCriterionOperation"]["create"]["placement"],
                         {"url": "example.org"})
        ad = ops[-1]["adGroupAdOperation"]["create"]
        self.assertEqual(ad["adGroup"], group["resourceName"])
        self.assertEqual(ad["ad"]["responsiveDisplayAd"]["squareLogoImages"],
                         [{"asset": DISPLAY["images"]["logo"]["resource_name"]}])
        for row in (campaign, group, ad):
            self.assertEqual(row["status"], "PAUSED")
        self.assertFalse(any("assetOperation" in op or "campaignBudgetOperation" in op for op in ops))

    def test_demand_gen_graph(self):
        p, counts = self.build(DEMAND)
        ops = p.body["mutateOperations"]
        campaign = ops[0]["campaignOperation"]["create"]
        group = ops[1]["adGroupOperation"]["create"]
        self.assertEqual(campaign["advertisingChannelType"], "DEMAND_GEN")
        self.assertEqual(campaign["maximizeConversions"], {})
        self.assertTrue(campaign["demandGenCampaignSettings"]["upgradedTargeting"])
        self.assertEqual(group["audienceSetting"], {"useAudienceGrouped": True})
        selected = group["demandGenAdGroupSettings"]["channelControls"]["selectedChannels"]
        self.assertEqual({k for k, v in selected.items() if v}, {"discover"})
        self.assertEqual(ops[2]["adGroupCriterionOperation"]["create"]["audience"]["audience"],
                         DEMAND["audience"]["resource_name"])
        self.assertIn("location", ops[3]["adGroupCriterionOperation"]["create"])
        self.assertIn("language", ops[4]["adGroupCriterionOperation"]["create"])
        ad = ops[-1]["adGroupAdOperation"]["create"]
        self.assertIn("demandGenMultiAssetAd", ad["ad"])
        for row in (campaign, group, ad):
            self.assertEqual(row["status"], "PAUSED")
        self.assertTrue(p.body["validateOnly"])
        self.assertFalse(p.body["partialFailure"])
        self.assertEqual(counts["operations"], 6)

    def test_scope_and_image_bounds(self):
        edits = [
            lambda p: p.update(nonpolitical=False),
            lambda p: p.update(final_url="https://other.example/page"),
            lambda p: p.update(placement_domains=["example.org", "example.org"]),
            lambda p: p.update(placement_domains=["https://example.org"]),
            lambda p: p.update(placement_domains=["adsenseformobileapps.com"]),
            lambda p: p.update(cpc_bid_micros=True),
            lambda p: p.update(cpc_bid_micros=1000001),
            lambda p: p.update(headlines=["x" * 31]),
            lambda p: p["images"]["square"].update(width=299),
            lambda p: p["images"]["landscape"].update(height=1200),
            lambda p: p["images"]["logo"].update(owner_use_approved=False),
            lambda p: p["images"]["logo"].update(mime_type="image/gif"),
            lambda p: p["images"]["square"].update(resource_name="customers/1111111111/assets/11"),
            lambda p: p["images"]["logo"].update(resource_name=DISPLAY["images"]["square"]["resource_name"]),
            lambda p: p.update(validateOnly=False),
        ]
        for index, edit in enumerate(edits):
            with self.subTest(case=index):
                params = copy.deepcopy(DISPLAY)
                edit(params)
                with self.assertRaises(Blocked):
                    self.build(params)

    def test_demand_gen_floor_and_audience_guards(self):
        edits = [
            lambda p: p.update(discover_only=False),
            lambda p: p["minimum_budget"].update(currency="USD"),
            lambda p: p["minimum_budget"].update(daily_micros=1000001),
            lambda p: p["minimum_budget"].update(daily_micros=True),
            lambda p: p["minimum_budget"].update(source="ASSUME"),
            lambda p: p["audience"].update(owner_use_approved=False),
            lambda p: p["audience"].update(eligible_non_sensitive_no_customer_match=False),
            lambda p: p["audience"].update(resource_name="customers/1111111111/audiences/321"),
            lambda p: p.update(cpc_bid_micros=1),
        ]
        for index, edit in enumerate(edits):
            with self.subTest(case=index):
                params = copy.deepcopy(DEMAND)
                edit(params)
                with self.assertRaises(Blocked):
                    self.build(params)

    def test_review_and_transport_boundary(self):
        for params in (DISPLAY, DEMAND):
            p, _ = self.build(params)
            receipt = visual.review(CFG, "example", params, BASE)
            changed = visual.review(CFG, "example", dict(params, name="Changed"), BASE)
            self.assertNotEqual(receipt["review_sha256"], changed["review_sha256"])
            self.assertFalse(receipt["live_write_allowed"])
            self.assertFalse(receipt["asset_metadata_and_rights_verified"])
            self.assertEqual(receipt["provider_validation"], "NOT_RUN")
            self.assertNotIn(CUSTOMER, json.dumps(receipt))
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
