"""Offline targeting, asset and goal diff candidates; no provider requests."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_target_asset_goal_candidate as tag
from marketing_engine import ads_campaign_approval, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, CUSTOMER, LOGIN, CAMPAIGN
from test_ads_cross_channel_edit_candidate import baseline, params, group, GROUP, ASSET_GROUP
from test_ads_search_edit_candidate import ASSET_ROW, ASSET

TARGETING = {"upgraded_targeting": True, "conflict_reviewed": True, "existing_positive_count": 2}
LOC = {"constant_id": "2528", "eligible_declared": True, "negative": False}
LANG = dict(LOC, constant_id="1010")
CRITERION = f"customers/{CUSTOMER}/adGroupCriteria/321~55"
THEME = {"text": "example services"}
SIGNAL = f"customers/{CUSTOMER}/assetGroupSignals/321~77"
THEME_INVENTORY = {"count": 2, "duplicate_reviewed": True, "inventory_sha256": "b"*64}
PORTRAIT = {"resource_name": ASSET, "asset_type": "IMAGE", "width": 480,
            "height": 600, "file_size_bytes": 100000, "owner_use_approved": True,
            "link_state": "ABSENT", "link_source": None}
ASSETS = {"portrait_count": 1, "required_assets_complete": True, "inventory_sha256": "c"*64}


def goal_row(category, current, desired, count=1, origin="WEBSITE"):
    return {"resource_name": f"customers/{CUSTOMER}/campaignConversionGoals/456~{category}~{origin}",
            "campaign": CAMPAIGN, "category": category, "origin": origin,
            "current_biddable": current, "desired_biddable": desired,
            "enabled_primary_actions": count}


GOALS = {"conversion_customer_id": CUSTOMER, "goal_config_level": "CUSTOMER",
         "custom_conversion_goal": None, "complete_inventory_declared": True,
         "measurement_qa_sha256": "d"*64, "override_account_defaults_acknowledged": True,
         "bidding_impact_acknowledged": True,
         "rows": [goal_row("PAGE_VIEW", True, False), goal_row("SUBMIT_LEAD_FORM", False, True)]}


def demand(action, row=LOC, **extra):
    if action.endswith("_REMOVE"):
        row = dict(row, resource_name=CRITERION, ad_group=GROUP, status="ENABLED")
        extra.setdefault("impact_acknowledged", True)
    return params("DEMAND_GEN_DISCOVER_IMAGE", action,
                  group=group("DEMAND_GEN_DISCOVER_IMAGE"), targeting=TARGETING,
                  criterion=row, **extra)


def theme(action, kind="STANDARD_PMAX"):
    row, extra = THEME, {}
    if action.endswith("_REMOVE"):
        row = dict(THEME, resource_name=SIGNAL, asset_group=ASSET_GROUP, signal_type="SEARCH_THEME")
        extra["impact_acknowledged"] = True
    return params(kind, action, group=group(kind), theme=row, theme_inventory=THEME_INVENTORY, **extra)


def portrait(action, kind="STANDARD_PMAX"):
    row, extra = PORTRAIT, {}
    if action.endswith("_UNLINK"):
        row = dict(PORTRAIT, link_state="ENABLED", link_source="ADVERTISER")
        extra["impact_acknowledged"] = True
    return params(kind, action, group=group(kind), asset=row, asset_inventory=ASSETS, **extra)


def asset(action):
    row, extra = ASSET_ROW, {}
    if action.endswith("_UNLINK"):
        row = dict(ASSET_ROW, link_state="ENABLED", link_source="ADVERTISER")
        extra["impact_acknowledged"] = True
    return params("SEARCH", action, group=group("SEARCH"), asset=row, **extra)


def goals(kind="SEARCH"):
    return params(kind, "CAMPAIGN_GOALS_REVIEW", goals=GOALS)


class TargetAssetGoalTests(unittest.TestCase):
    def build(self, p, b=None):
        return tag.build(CFG, "example", p, baseline(p["campaign_type"]) if b is None else b)

    def assert_ops(self, p, ops):
        plan = self.build(p)
        self.assertEqual(plan.operation, tag.OPERATION)
        self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
        self.assertEqual(plan.login_customer_id, LOGIN)
        self.assertEqual(plan.body, {"mutateOperations": ops, "validateOnly": True,
                                    "partialFailure": False})

    def test_demand_gen_geo_and_language_group_operations(self):
        for name, row, field, ref, prefix in [
            ("LOCATION", LOC, "location", "geoTargetConstant", "geoTargetConstants/"),
            ("LANGUAGE", LANG, "language", "languageConstant", "languageConstants/"),
        ]:
            self.assert_ops(demand(f"DEMAND_GEN_{name}_ADD", row), [
                {"adGroupCriterionOperation": {"create": {"adGroup": GROUP, "status": "ENABLED",
                    "negative": False, field: {ref: prefix + row["constant_id"]}}}}])
            self.assert_ops(demand(f"DEMAND_GEN_{name}_REMOVE", row),
                            [{"adGroupCriterionOperation": {"remove": CRITERION}}])

    def test_demand_gen_level_and_last_target_guards(self):
        for action, row in [("DEMAND_GEN_LOCATION_ADD", LOC), ("DEMAND_GEN_LANGUAGE_ADD", LANG),
                            ("DEMAND_GEN_LOCATION_REMOVE", LOC)]:
            p = demand(action, row)
            for changes in ({"upgraded_targeting": False}, {"existing_positive_count": 0},
                            {"conflict_reviewed": False}):
                q = copy.deepcopy(p)
                q["targeting"].update(changes)
                with self.assertRaises(Blocked):
                    self.build(q)
            q = copy.deepcopy(p)
            q["criterion"]["eligible_declared"] = False
            with self.assertRaises(Blocked):
                self.build(q)
        q = demand("DEMAND_GEN_LOCATION_REMOVE")
        q["targeting"]["existing_positive_count"] = 1
        with self.assertRaises(Blocked):
            self.build(q)
        q = demand("DEMAND_GEN_LANGUAGE_ADD", dict(LANG, negative=True))
        with self.assertRaises(Blocked):
            self.build(q)
        q = demand("DEMAND_GEN_LOCATION_REMOVE")
        q["criterion"]["resource_name"] = f"customers/{CUSTOMER}/adGroupCriteria/999~55"
        with self.assertRaises(Blocked):
            self.build(q)

    def test_pmax_search_themes_both_variants(self):
        for kind in tag.cross.PMAX:
            self.assert_ops(theme("PMAX_THEME_ADD", kind), [{"assetGroupSignalOperation": {
                "create": {"assetGroup": ASSET_GROUP, "searchTheme": {"text": THEME["text"]}}}}])
            self.assert_ops(theme("PMAX_THEME_REMOVE", kind),
                            [{"assetGroupSignalOperation": {"remove": SIGNAL}}])
        for changes in ({"count": 25}, {"duplicate_reviewed": False}, {"inventory_sha256": "0"*64}):
            p = theme("PMAX_THEME_ADD")
            p["theme_inventory"].update(changes)
            with self.assertRaises(Blocked):
                self.build(p)
        p = theme("PMAX_THEME_REMOVE")
        p["theme"]["signal_type"] = "AUDIENCE"
        with self.assertRaises(Blocked):
            self.build(p)

    def test_optional_pmax_portrait_link_only(self):
        self.assert_ops(portrait("PMAX_PORTRAIT_LINK"), [{"assetGroupAssetOperation": {
            "create": {"assetGroup": ASSET_GROUP, "asset": ASSET, "fieldType": "PORTRAIT_MARKETING_IMAGE"}}}])
        self.assert_ops(portrait("PMAX_PORTRAIT_UNLINK"), [{"assetGroupAssetOperation": {
            "remove": f"customers/{CUSTOMER}/assetGroupAssets/321~61~PORTRAIT_MARKETING_IMAGE"}}])
        with self.assertRaises(Blocked):
            self.build(portrait("PMAX_PORTRAIT_LINK", "RETAIL_PMAX_FEED_ONLY"))
        for changes in ({"width": 479}, {"height": 601}, {"file_size_bytes": 5120001},
                        {"owner_use_approved": False}, {"link_state": "ENABLED"},
                        {"resource_name": "customers/1111111111/assets/61"}):
            p = portrait("PMAX_PORTRAIT_LINK")
            p["asset"].update(changes)
            with self.assertRaises(Blocked):
                self.build(p)
        p = portrait("PMAX_PORTRAIT_LINK")
        p["asset_inventory"]["required_assets_complete"] = False
        with self.assertRaises(Blocked):
            self.build(p)
        p = portrait("PMAX_PORTRAIT_UNLINK")
        p["asset"]["link_source"] = "AUTOMATICALLY_CREATED"
        with self.assertRaises(Blocked):
            self.build(p)

    def test_search_group_asset_scope_and_existing_validation(self):
        self.assert_ops(asset("SEARCH_GROUP_ASSET_LINK"), [{"adGroupAssetOperation": {
            "create": {"adGroup": GROUP, "asset": ASSET, "fieldType": "SITELINK"}}}])
        self.assert_ops(asset("SEARCH_GROUP_ASSET_UNLINK"), [{"adGroupAssetOperation": {
            "remove": f"customers/{CUSTOMER}/adGroupAssets/321~61~SITELINK"}}])
        p = asset("SEARCH_GROUP_ASSET_LINK")
        p["asset"]["final_url"] = "https://other.example/service"
        with self.assertRaises(Blocked):
            self.build(p)
        p = asset("SEARCH_GROUP_ASSET_LINK")
        p["group"]["status"] = "ENABLED"
        with self.assertRaises(Blocked):
            self.build(p)

    def test_campaign_goal_atomic_diff_only_for_allowed_variants(self):
        expected = [{"campaignConversionGoalOperation": {"update": {
            "resourceName": row["resource_name"], "biddable": row["desired_biddable"]},
            "updateMask": "biddable"}} for row in GOALS["rows"]]
        for kind in tag.GOAL_VARIANTS:
            self.assert_ops(goals(kind), expected)
        for kind in ("APP_INSTALL", "STANDARD_DISPLAY", "DEMAND_GEN_DISCOVER_IMAGE"):
            with self.assertRaises(Blocked):
                self.build(goals(kind))

    def test_conversion_ownership_primary_and_complete_inventory_guards(self):
        for changes in ({"conversion_customer_id": "1111111111"},
                        {"custom_conversion_goal": "custom"}, {"complete_inventory_declared": False},
                        {"override_account_defaults_acknowledged": False},
                        {"bidding_impact_acknowledged": False}):
            p = goals()
            p["goals"].update(changes)
            with self.assertRaises(Blocked):
                self.build(p)
        for changes in ({"enabled_primary_actions": 0}, {"desired_biddable": False},
                        {"resource_name": "customers/1111111111/campaignConversionGoals/456~SUBMIT_LEAD_FORM~WEBSITE"},
                        {"category": "UNKNOWN"}):
            p = goals()
            p["goals"]["rows"][1].update(changes)
            with self.assertRaises(Blocked):
                self.build(p)
        for rows in ([goal_row("PAGE_VIEW", False, True)], [goal_row("PURCHASE", True, True)],
                     [GOALS["rows"][1], GOALS["rows"][1]], []):
            p = goals()
            p["goals"]["rows"] = rows
            with self.assertRaises(Blocked):
                self.build(p)

    def test_all_eleven_actions_are_review_only_and_transport_blocked(self):
        candidates = [demand("DEMAND_GEN_LOCATION_ADD"), demand("DEMAND_GEN_LOCATION_REMOVE"),
                      demand("DEMAND_GEN_LANGUAGE_ADD", LANG), demand("DEMAND_GEN_LANGUAGE_REMOVE", LANG),
                      theme("PMAX_THEME_ADD"), theme("PMAX_THEME_REMOVE"),
                      portrait("PMAX_PORTRAIT_LINK"), portrait("PMAX_PORTRAIT_UNLINK"),
                      asset("SEARCH_GROUP_ASSET_LINK"), asset("SEARCH_GROUP_ASSET_UNLINK"), goals()]
        self.assertEqual({p["action"] for p in candidates}, set(tag.ACTIONS))
        for p in candidates:
            b = baseline(p["campaign_type"])
            plan = self.build(p)
            r = tag.review(CFG, "example", p, b)
            self.assertEqual(r["provider_validation"], "NOT_RUN")
            self.assertFalse(r["live_write_allowed"])
            self.assertIsNone(r["v1_approval_action"])
            self.assertNotIn(CUSTOMER, json.dumps(r))
            with self.assertRaises(Blocked):
                ads_campaign_approval.payload(CFG, "example", p, b)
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
