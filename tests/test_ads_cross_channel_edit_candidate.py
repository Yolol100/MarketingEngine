"""Synthetic cross-channel edit tests; no Google requests or authorization."""
import copy
import json
import unittest
from unittest.mock import patch

from marketing_engine import ads_cross_channel_edit_candidate as cross
from marketing_engine import ads_campaign_approval, transport, provider_validation
from marketing_engine.core import Blocked
from test_ads_search_candidate import CFG, CUSTOMER, LOGIN, BUDGET, CAMPAIGN, existing

GROUP = f"customers/{CUSTOMER}/adGroups/321"
ASSET_GROUP = f"customers/{CUSTOMER}/assetGroups/321"
AD = f"customers/{CUSTOMER}/ads/98"
ASSOCIATION = f"customers/{CUSTOMER}/adGroupAds/321~98"
IMPACT = {"dependencies_reviewed": True, "irreversible_acknowledged": True,
          "backup_manifest_sha256": "c"*64, "remaining_siblings": 1}
CREATIVE = {"headlines": ["Example service", "Request a quote", "Find out more"],
            "descriptions": ["Compare options.", "Request more information online."],
            "claims_reviewed": True, "current_creative_sha256": "d"*64,
            "no_pinned_or_dynamic_text_declared": True}


def baseline(kind):
    b = existing("PAUSED")
    b["campaign"]["channel"] = cross.life.CHANNELS[kind]
    return b


def group(kind, state="PAUSED"):
    return {"resource_name": ASSET_GROUP if kind in cross.PMAX else GROUP,
            "campaign": CAMPAIGN, "variant": kind, "status": state}


def ad(kind, state="PAUSED"):
    return {"resource_name": ASSOCIATION, "ad_resource_name": AD, "ad_group": GROUP,
            "ad_type": cross.AD_TYPES[kind], "status": state,
            "association_count": 1, "owner_use_approved": True}


def params(kind, action, **extras):
    return copy.deepcopy({"action": action, "campaign_type": kind, "observation": {
        "observed_campaign_type": kind, "experiment_type": "BASE",
        "has_active_experiment": False, "dependent_campaign_count": 0,
        "snapshot_sha256": "a"*64, "inventory_complete_declared": True}, **extras})


def budget(kind):
    return {"currency": "EUR", "new_daily_micros": 800000,
            "minimum_daily_micros": 100000, "minimum_source":
                "V26_CURRENCY_CONSTANT_DEMAND_GEN" if kind == "DEMAND_GEN_DISCOVER_IMAGE"
                else "DECLARED_PROVIDER_MINIMUM",
            "minimum_evidence_sha256": "e"*64, "spend_impact_acknowledged": True}


class CrossChannelEditTests(unittest.TestCase):
    def build(self, p, b=None):
        return cross.build(CFG, "example", p, baseline(p["campaign_type"]) if b is None else b)

    def assert_operation(self, p, operation):
        plan = self.build(p)
        self.assertEqual(plan.operation, cross.OPERATION)
        self.assertEqual(plan.login_customer_id, LOGIN)
        self.assertEqual(plan.url, f"https://googleads.googleapis.com/v26/customers/{CUSTOMER}/googleAds:mutate")
        self.assertEqual(plan.body, {"mutateOperations": [operation],
                                    "validateOnly": True, "partialFailure": False})
        return plan

    def test_group_lifecycle_for_all_seven_variants(self):
        for kind in cross.life.CHANNELS:
            resource = ASSET_GROUP if kind in cross.PMAX else GROUP
            family = "assetGroupOperation" if kind in cross.PMAX else "adGroupOperation"
            for action, current, extra, expected in [
                ("GROUP_PAUSE", "ENABLED", {}, {"update": {"resourceName": resource,
                    "status": "PAUSED"}, "updateMask": "status"}),
                ("GROUP_RESUME_REVIEW", "PAUSED", {"readiness_sha256": "b"*64},
                 {"update": {"resourceName": resource, "status": "ENABLED"}, "updateMask": "status"}),
                ("GROUP_REMOVE_REVIEW", "PAUSED", {"impact": IMPACT}, {"remove": resource}),
            ]:
                with self.subTest(kind=kind, action=action):
                    self.assert_operation(params(kind, action, group=group(kind, current), **extra),
                                          {family: expected})

    def test_individual_ad_actions_for_search_shopping_display_demand_gen(self):
        for kind in set(cross.AD_TYPES) - {"APP_INSTALL"}:
            for action, state, extra, op in [
                ("AD_PAUSE", "ENABLED", {}, {"update": {"resourceName": ASSOCIATION,
                    "status": "PAUSED"}, "updateMask": "status"}),
                ("AD_RESUME_REVIEW", "PAUSED", {"readiness_sha256": "b"*64},
                 {"update": {"resourceName": ASSOCIATION, "status": "ENABLED"}, "updateMask": "status"}),
                ("AD_REMOVE_REVIEW", "PAUSED", {"impact": IMPACT}, {"remove": ASSOCIATION}),
            ]:
                with self.subTest(kind=kind, action=action):
                    self.assert_operation(params(kind, action, group=group(kind), ad=ad(kind, state), **extra),
                                          {"adGroupAdOperation": op})

    def test_app_and_pmax_cannot_use_individual_ad_lifecycle(self):
        for action, state, extra in [
            ("AD_PAUSE", "ENABLED", {}),
            ("AD_RESUME_REVIEW", "PAUSED", {"readiness_sha256": "b"*64}),
            ("AD_REMOVE_REVIEW", "PAUSED", {"impact": IMPACT}),
        ]:
            for kind in ("APP_INSTALL", *cross.PMAX):
                row = ad("APP_INSTALL", state)
                with self.subTest(kind=kind, action=action), self.assertRaises(Blocked):
                    self.build(params(kind, action, group=group(kind), ad=row, **extra))

    def test_rsa_and_app_content_use_ad_operation_and_exact_masks(self):
        for kind, action, field, state in [
            ("SEARCH", "RSA_TEXT_REVIEW", "responsiveSearchAd", "PAUSED"),
            ("APP_INSTALL", "APP_TEXT_REVIEW", "appAd", "ENABLED"),
        ]:
            p = params(kind, action, group=group(kind), ad=ad(kind, state), creative=CREATIVE)
            self.assert_operation(p, {"adOperation": {"update": {"resourceName": AD, field: {
                "headlines": [{"text": t} for t in CREATIVE["headlines"]],
                "descriptions": [{"text": t} for t in CREATIVE["descriptions"]]}},
                "updateMask": f"{field}.headlines,{field}.descriptions"}})
            for changes in ({"association_count": 2}, {"owner_use_approved": False},
                            {"ad_resource_name": f"customers/{CUSTOMER}/ads/99"},
                            {"ad_resource_name": "customers/1111111111/ads/98"}):
                q = copy.deepcopy(p)
                q["ad"].update(changes)
                with self.assertRaises(Blocked):
                    self.build(q)
            q = copy.deepcopy(p)
            q["group"]["status"] = "ENABLED"
            with self.assertRaises(Blocked):
                self.build(q)
            for changes in ({"no_pinned_or_dynamic_text_declared": False},
                            {"claims_reviewed": False}, {"headlines": ["Only one"]}):
                q = copy.deepcopy(p)
                q["creative"].update(changes)
                with self.assertRaises(Blocked):
                    self.build(q)

    def test_budget_proposals_all_seven_variants_with_demand_gen_floor(self):
        for kind in cross.life.CHANNELS:
            p = params(kind, "DAILY_BUDGET_REVIEW", budget_change=budget(kind))
            self.assert_operation(p, {"campaignBudgetOperation": {"update": {
                "resourceName": BUDGET, "amountMicros": "800000"}, "updateMask": "amountMicros"}})
            for changes in ({"currency": "USD"}, {"new_daily_micros": True},
                            {"new_daily_micros": 1000001}, {"new_daily_micros": 1000000},
                            {"minimum_daily_micros": 900000}, {"spend_impact_acknowledged": False},
                            {"minimum_evidence_sha256": "0"*64}, {"minimum_source": "UNKNOWN"}):
                q = copy.deepcopy(p)
                q["budget_change"].update(changes)
                with self.subTest(kind=kind, changes=changes), self.assertRaises(Blocked):
                    self.build(q)
        kind = "DEMAND_GEN_DISCOVER_IMAGE"
        p = params(kind, "DAILY_BUDGET_REVIEW", budget_change=dict(budget(kind),
                   minimum_source="DECLARED_PROVIDER_MINIMUM"))
        with self.assertRaises(Blocked):
            self.build(p)

    def test_wrong_parent_resource_and_destructive_impact_block(self):
        p = params("STANDARD_PMAX", "GROUP_REMOVE_REVIEW", group=group("STANDARD_PMAX"), impact=IMPACT)
        for changes in ({"campaign": "customers/1234567890/campaigns/999"},
                        {"resource_name": GROUP}, {"resource_name": "customers/1111111111/assetGroups/321"},
                        {"status": "ENABLED"}, {"variant": "RETAIL_PMAX_FEED_ONLY"}):
            q = copy.deepcopy(p)
            q["group"].update(changes)
            with self.assertRaises(Blocked):
                self.build(q)
        for changes in ({"remaining_siblings": 0}, {"remaining_siblings": True},
                        {"irreversible_acknowledged": False}, {"dependencies_reviewed": False}):
            q = copy.deepcopy(p)
            q["impact"].update(changes)
            with self.assertRaises(Blocked):
                self.build(q)
        for change in ({"environment": "PRODUCTION"}, {"customer_id": "1111111111"}):
            with self.assertRaises(Blocked):
                self.build(p, dict(baseline("STANDARD_PMAX"), **change))
        b = baseline("STANDARD_PMAX")
        b["campaign"]["status"] = "ENABLED"
        with self.assertRaises(Blocked):
            self.build(p, b)
        b = baseline("STANDARD_PMAX")
        b["budget"]["explicitly_shared"] = True
        with self.assertRaises(Blocked):
            self.build(p, b)
        for changes in ({"inventory_complete_declared": False}, {"has_active_experiment": True},
                        {"dependent_campaign_count": 1}, {"snapshot_sha256": "0"*64}):
            q = copy.deepcopy(p)
            q["observation"].update(changes)
            with self.assertRaises(Blocked):
                self.build(q)

    def test_redacted_review_and_no_approval_or_transport(self):
        candidates = [
            params("APP_INSTALL", "GROUP_PAUSE", group=group("APP_INSTALL", "ENABLED")),
            params("SEARCH", "RSA_TEXT_REVIEW", group=group("SEARCH"), ad=ad("SEARCH"), creative=CREATIVE),
            params("STANDARD_PMAX", "DAILY_BUDGET_REVIEW", budget_change=budget("STANDARD_PMAX")),
        ]
        for p in candidates:
            b = baseline(p["campaign_type"])
            plan = self.build(p)
            r = cross.review(CFG, "example", p, b)
            q = copy.deepcopy(p)
            q["observation"]["snapshot_sha256"] = "f"*64
            r2 = cross.review(CFG, "example", q, b)
            self.assertEqual(r["validate_only_plan_sha256"], r2["validate_only_plan_sha256"])
            self.assertNotEqual(r["review_sha256"], r2["review_sha256"])
            self.assertFalse(r["live_write_allowed"])
            self.assertEqual(r["provider_validation"], "NOT_RUN")
            self.assertIsNone(r["v1_approval_action"])
            for value in (CUSTOMER, BUDGET, GROUP, AD, "Example service"):
                self.assertNotIn(value, json.dumps(r))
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
