"""Offline child-resource and cross-channel daily-budget edit candidates.

Only owner-declared TEST snapshots, one paused parent and a dedicated budget.
No Google calls, approval issuance, mutation execution or transport registration.
No arbitrary fields, resource types or API methods supplied by the caller.
"""
import argparse
import json

from . import ads_campaign_lifecycle as life, ads_search_candidate as search
from . import ads_search_edit_candidate as edit, final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

OPERATION = "ads.cross_channel_edit_candidate"
PMAX = ("RETAIL_PMAX_FEED_ONLY", "STANDARD_PMAX")
AD_TYPES = {
    "SEARCH": "RESPONSIVE_SEARCH_AD",
    "STANDARD_SHOPPING": "SHOPPING_PRODUCT_AD",
    "STANDARD_DISPLAY": "RESPONSIVE_DISPLAY_AD",
    "DEMAND_GEN_DISCOVER_IMAGE": "DEMAND_GEN_MULTI_ASSET_AD",
    "APP_INSTALL": "APP_AD",
}
ACTIONS = {
    "GROUP_PAUSE": ("group",),
    "GROUP_RESUME_REVIEW": ("group", "readiness_sha256"),
    "GROUP_REMOVE_REVIEW": ("group", "impact"),
    "AD_PAUSE": ("group", "ad"),
    "AD_RESUME_REVIEW": ("group", "ad", "readiness_sha256"),
    "AD_REMOVE_REVIEW": ("group", "ad", "impact"),
    "RSA_TEXT_REVIEW": ("group", "ad", "creative"),
    "APP_TEXT_REVIEW": ("group", "ad", "creative"),
    "DAILY_BUDGET_REVIEW": ("budget_change",),
}
COMMON = ("action", "campaign_type", "observation")
OBSERVATION = life.OBSERVATION_FIELDS + ("inventory_complete_declared",)


def check_scope(cfg, client, params, baseline, *, action_fields=ACTIONS):
    f.obj(params)
    action, kind = params.get("action"), params.get("campaign_type")
    search.need(type(action) is str and action in action_fields
                and type(kind) is str and kind in life.CHANNELS,
                "CROSS_EDIT_UNSUPPORTED_ACTION_OR_VARIANT")
    f.exact(params, COMMON + action_fields[action])
    o = f.exact(params["observation"], OBSERVATION)
    life.evidence(o["snapshot_sha256"])
    search.need(o["observed_campaign_type"] == kind and o["experiment_type"] == "BASE"
                and o["has_active_experiment"] is False
                and f.integer(o["dependent_campaign_count"]) == 0
                and o["inventory_complete_declared"] is True, "CROSS_EDIT_DEPENDENCIES")
    mapping, customer, login, amount = search.baseline_check(
        cfg, client, baseline, "PAUSE", allowed_channels=(life.CHANNELS[kind],))
    campaign = baseline["campaign"]
    search.need(campaign["status"] == "PAUSED", "CROSS_EDIT_PARENT_PAUSED")
    edit.identifier(campaign["resource_name"], customer, "campaigns")
    edit.identifier(baseline["budget"]["resource_name"], customer, "campaignBudgets")
    return action, kind, mapping, customer, login, campaign["resource_name"]


def group_scope(row, customer, campaign, kind):
    f.exact(row, ("resource_name", "campaign", "variant", "status"))
    collection, operation = ("assetGroups", "assetGroup") if kind in PMAX else ("adGroups", "adGroup")
    resource = edit.identifier(row["resource_name"], customer, collection)
    search.need(row["campaign"] == campaign and row["variant"] == kind
                and row["status"] in ("PAUSED", "ENABLED"), "CROSS_EDIT_GROUP_SCOPE")
    return resource, operation


def ad_scope(row, customer, group, kind):
    f.exact(row, ("resource_name", "ad_resource_name", "ad_group", "ad_type",
                  "status", "association_count", "owner_use_approved"))
    search.need(kind in AD_TYPES and row["ad_type"] == AD_TYPES[kind]
                and row["ad_group"] == group and row["status"] in ("PAUSED", "ENABLED")
                and row["owner_use_approved"] is True,
                "CROSS_EDIT_AD_SCOPE")
    association = edit.composite(row["resource_name"], customer, "adGroupAds",
                                 group.rsplit("/", 1)[1])
    ad = edit.identifier(row["ad_resource_name"], customer, "ads")
    search.need(association.rsplit("~", 1)[1] == ad.rsplit("/", 1)[1]
                and f.integer(row["association_count"], 100000) > 0,
                "CROSS_EDIT_AD_IDENTITY")
    return association, ad


def impact_check(impact, *, group_removal=False):
    f.exact(impact, ("dependencies_reviewed", "irreversible_acknowledged",
                     "backup_manifest_sha256", "remaining_siblings"))
    life.evidence(impact["backup_manifest_sha256"])
    search.need(impact["dependencies_reviewed"] is True
                and impact["irreversible_acknowledged"] is True
                and f.integer(impact["remaining_siblings"], 100000) > 0,
                "CROSS_EDIT_REMOVAL_IMPACT")


def status_operation(action, resource, resource_type, current, params):
    if action.endswith("REMOVE_REVIEW"):
        impact_check(params["impact"], group_removal=resource_type != "adGroupAd")
        search.need(current == "PAUSED", "CROSS_EDIT_PAUSE_BEFORE_REMOVE")
        return edit.remove(resource_type, resource)
    if action.endswith("PAUSE"):
        before, after = "ENABLED", "PAUSED"
    else:
        before, after = "PAUSED", "ENABLED"
        life.evidence(params["readiness_sha256"])
    search.need(current == before, "CROSS_EDIT_STATUS_OR_NOOP")
    return edit.update(resource_type, resource, "status", after)


def creative_operation(action, kind, group, ad, ad_resource, creative):
    # AdService updates Ad, not the AdGroupAd association. To avoid an
    # unreviewed change to another group, require a declared single reference.
    search.need(group["status"] == "PAUSED" and ad["association_count"] == 1,
                "CROSS_EDIT_SHARED_OR_ACTIVE_CREATIVE")
    f.exact(creative, ("headlines", "descriptions", "claims_reviewed",
                       "current_creative_sha256", "no_pinned_or_dynamic_text_declared"))
    life.evidence(creative["current_creative_sha256"])
    search.need(creative["claims_reviewed"] is True
                and creative["no_pinned_or_dynamic_text_declared"] is True,
                "CROSS_EDIT_CREATIVE_REVIEW")
    if action == "RSA_TEXT_REVIEW":
        search.need(kind == "SEARCH" and ad["status"] == "PAUSED",
                    "CROSS_EDIT_RSA_SCOPE")
        field, min_h, max_h, min_d, max_d = "responsiveSearchAd", 3, 15, 2, 4
    else:
        search.need(kind == "APP_INSTALL", "CROSS_EDIT_APP_SCOPE")
        field, min_h, max_h, min_d, max_d = "appAd", 2, 5, 1, 5
    headlines = search.unique_texts(creative["headlines"], min_h, max_h, 30)
    descriptions = search.unique_texts(creative["descriptions"], min_d, max_d, 90)
    # Replace only these repeated text fields. The URL, paths and other
    # creative assets are not in the field mask. Actual provider semantics
    # and existing text customizers/pins must be independently checked.
    return edit.update("ad", ad_resource, field, {
        "headlines": [{"text": t} for t in headlines],
        "descriptions": [{"text": t} for t in descriptions]},
        mask=field + ".headlines," + field + ".descriptions")


def budget_operation(kind, change, baseline):
    f.exact(change, ("currency", "new_daily_micros", "minimum_daily_micros",
                     "minimum_source", "minimum_evidence_sha256",
                     "spend_impact_acknowledged"))
    life.evidence(change["minimum_evidence_sha256"])
    source = ("V26_CURRENCY_CONSTANT_DEMAND_GEN" if kind == "DEMAND_GEN_DISCOVER_IMAGE"
              else "DECLARED_PROVIDER_MINIMUM")
    search.need(change["currency"] == baseline["currency"]
                and change["minimum_source"] == source
                and change["spend_impact_acknowledged"] is True,
                "CROSS_EDIT_BUDGET_CURRENCY_OR_SOURCE")
    return edit.budget_operation({
        "budget_impact_acknowledged": True,
        "new_daily_micros": change["new_daily_micros"],
        "minimum_budget_micros": change["minimum_daily_micros"],
    }, baseline)


def build(cfg, client, params, baseline):
    action, kind, _, customer, login, campaign = check_scope(cfg, client, params, baseline)
    if action == "DAILY_BUDGET_REVIEW":
        op = budget_operation(kind, params["budget_change"], baseline)
    else:
        group, group_type = group_scope(params["group"], customer, campaign, kind)
        if action.startswith("GROUP_"):
            op = status_operation(action, group, group_type, params["group"]["status"], params)
        else:
            search.need(kind not in PMAX, "CROSS_EDIT_PMAX_USE_ASSET_GROUP")
            association, ad = ad_scope(params["ad"], customer, group, kind)
            if action.startswith("AD_"):
                search.need(kind != "APP_INSTALL", "CROSS_EDIT_APP_USE_PARENT_GROUP")
                op = status_operation(action, association, "adGroupAd",
                                      params["ad"]["status"], params)
            else:
                op = creative_operation(action, kind, params["group"], params["ad"], ad,
                                        params["creative"])
    return RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": [op], "partialFailure": False, "validateOnly": True},
                       login_customer_id=login)


def review(cfg, client, params, baseline):
    plan = build(cfg, client, params, baseline)
    receipt = {"schema_version": 1, "action": params["action"],
               "campaign_type": params["campaign_type"],
               "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
               "parameters_sha256": sha(params), "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "status": "OFFLINE_CROSS_CHANNEL_EDIT_REVIEW",
            "operations": 1, "snapshot_authenticity": "UNVERIFIED",
            "actual_resource_eligibility_verified": False, "actual_cost_verified": False,
            "provider_validation": "NOT_RUN", "provider_readback": "NOT_RUN",
            "signed_owner_approval": "UNSUPPORTED_ACTION", "v1_approval_action": None,
            "request_body_exported": False, "mutation_execution": "NOT_RUN",
            "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("config", "client", "parameters", "baseline"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args(argv)
    try:
        _, cfg = load_config(args.config)
        params, _ = f.load_json(args.parameters)
        baseline, _ = f.load_json(args.baseline)
        result = review(cfg, args.client, params, baseline)
    except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError):
        print(json.dumps({"status": "BLOCKED_INVALID_CROSS_CHANNEL_EDIT",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
