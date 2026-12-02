"""Bounded Search campaign edit proposals; offline TEST only.

No authorization, signing, provider validation, credential access, network,
budget execution or transport registration. Every observation is a declaration.
The v1.0 approval contract has no actions for these edits; all remain review-only.
"""
import argparse
import json
import re

from . import ads_search_candidate as search, ads_campaign_lifecycle as life
from . import final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

OPERATION = "ads.search_edit_candidate"
FIELDS = {
    "KEYWORD_ADD": ("group", "keyword", "conflict_reviewed"),
    "KEYWORD_PAUSE": ("group", "criterion"),
    "KEYWORD_RESUME_REVIEW": ("group", "criterion", "conflict_reviewed"),
    "KEYWORD_REMOVE_REVIEW": ("group", "criterion", "impact_acknowledged"),
    "NEGATIVE_KEYWORD_ADD": ("keyword", "conflict_reviewed"),
    "NEGATIVE_KEYWORD_REMOVE_REVIEW": ("criterion", "impact_acknowledged"),
    "LOCATION_ADD": ("location", "conflict_reviewed"),
    "LOCATION_REMOVE_REVIEW": ("location", "criterion", "impact_acknowledged"),
    "ASSET_LINK": ("asset",),
    "ASSET_UNLINK_REVIEW": ("asset", "impact_acknowledged"),
    "CPC_BID_REVIEW": ("group", "bidding", "new_cpc_micros"),
    "BIDDING_STRATEGY_REVIEW": ("bidding", "target_cpa_micros", "conversion_qa_sha256",
                                "learning_and_spend_acknowledged"),
    "BUDGET_REVIEW": ("new_daily_micros", "budget_impact_acknowledged",
                      "minimum_budget_micros"),
}


def identifier(resource, customer, collection):
    value = search.resource_id(resource, customer, collection)
    search.need(int(value.rsplit("/", 1)[1]) <= 2**63 - 1, "EDIT_ID_RANGE")
    return value


def composite(resource, customer, collection, parent_id):
    value = f.token(resource, rf"customers/{customer}/{collection}/{parent_id}~[1-9][0-9]{{0,18}}")
    search.need(int(value.rsplit("~", 1)[1]) <= 2**63 - 1, "EDIT_ID_RANGE")
    return value


def update(kind, resource, field, value, *, mask=None):
    return {kind + "Operation": {"update": {"resourceName": resource, field: value},
                                 "updateMask": mask or field}}


def remove(kind, resource):
    return {kind + "Operation": {"remove": resource}}


def required(value, reason="EDIT_EXPLICIT_REVIEW_REQUIRED"):
    search.need(value is True, reason)


def scope(cfg, client, params, baseline):
    f.obj(params)
    action = params.get("action")
    search.need(type(action) is str and action in FIELDS, "EDIT_UNSUPPORTED_ACTION")
    f.exact(params, ("action", "observation") + FIELDS[action])
    o = f.exact(params["observation"], (
        "snapshot_sha256", "experiment_type", "has_active_experiment",
        "dependent_campaign_count", "inventory_complete_declared"))
    life.evidence(o["snapshot_sha256"])
    search.need(o["experiment_type"] == "BASE" and o["has_active_experiment"] is False
                and f.integer(o["dependent_campaign_count"]) == 0
                and o["inventory_complete_declared"] is True, "EDIT_DEPENDENCY_SCOPE")
    mapping, customer, login, amount = search.baseline_check(
        cfg, client, baseline, "PAUSE", allowed_channels=("SEARCH",))
    campaign = baseline["campaign"]
    search.need(campaign["status"] == "PAUSED", "EDIT_PARENT_MUST_BE_PAUSED")
    identifier(campaign["resource_name"], customer, "campaigns")
    identifier(baseline["budget"]["resource_name"], customer, "campaignBudgets")
    return action, mapping, customer, login, amount, campaign["resource_name"]


def group_scope(row, customer, campaign):
    f.exact(row, ("resource_name", "campaign", "type", "status", "cpc_bid_micros"))
    resource = identifier(row["resource_name"], customer, "adGroups")
    search.need(row["campaign"] == campaign and row["type"] == "SEARCH_STANDARD"
                and row["status"] in ("PAUSED", "ENABLED"), "EDIT_GROUP_SCOPE")
    f.integer(row["cpc_bid_micros"], search.MAX_MICROS)
    return resource


def keyword_operation(action, p, customer, campaign):
    group = group_scope(p["group"], customer, campaign)
    if action == "KEYWORD_ADD":
        required(p["conflict_reviewed"])
        return search.create_operation("adGroupCriterion", {
            "adGroup": group, "status": "PAUSED", "keyword": search.keyword(p["keyword"]),
        })
    row = f.exact(p["criterion"], ("resource_name", "ad_group", "negative", "status", "keyword"))
    resource = composite(row["resource_name"], customer, "adGroupCriteria", group.rsplit("/", 1)[1])
    search.need(row["ad_group"] == group and row["negative"] is False, "EDIT_KEYWORD_SCOPE")
    search.keyword(row["keyword"])
    if action == "KEYWORD_REMOVE_REVIEW":
        required(p["impact_acknowledged"])
        search.need(row["status"] == "PAUSED", "EDIT_PAUSE_KEYWORD_BEFORE_REMOVE")
        return remove("adGroupCriterion", resource)
    old, new = ("ENABLED", "PAUSED") if action == "KEYWORD_PAUSE" else ("PAUSED", "ENABLED")
    if action == "KEYWORD_RESUME_REVIEW":
        required(p["conflict_reviewed"])
    search.need(row["status"] == old, "EDIT_KEYWORD_STATE")
    return update("adGroupCriterion", resource, "status", new)


def negative_operation(action, p, customer, campaign):
    if action == "NEGATIVE_KEYWORD_ADD":
        required(p["conflict_reviewed"])
        return search.create_operation("campaignCriterion", {
            "campaign": campaign, "negative": True, "keyword": search.keyword(p["keyword"]),
        })
    row = f.exact(p["criterion"], ("resource_name", "campaign", "negative", "status", "keyword"))
    resource = composite(row["resource_name"], customer, "campaignCriteria",
                         campaign.rsplit("/", 1)[1])
    search.need(row["campaign"] == campaign and row["negative"] is True
                and row["status"] == "ENABLED", "EDIT_NEGATIVE_SCOPE")
    search.keyword(row["keyword"])
    required(p["impact_acknowledged"])
    return remove("campaignCriterion", resource)


def location_operation(action, p, customer, campaign):
    loc = f.exact(p["location"], ("geo_id", "negative", "eligible_declared",
                                  "existing_positive_count"))
    geo = search.constants([loc["geo_id"]], 1)[0]
    positive_count = f.integer(loc["existing_positive_count"], 100000)
    search.need(type(loc["negative"]) is bool and loc["eligible_declared"] is True,
                "EDIT_LOCATION_SCOPE")
    if action == "LOCATION_ADD":
        required(p["conflict_reviewed"])
        # Require an existing positive location; avoid broadening an
        # all-locations campaign via assumptions about targeting defaults.
        search.need(positive_count > 0, "EDIT_POSITIVE_LOCATIONS_REQUIRED")
        return search.create_operation("campaignCriterion", {
            "campaign": campaign, "negative": loc["negative"],
            "location": {"geoTargetConstant": "geoTargetConstants/" + geo},
        })
    row = f.exact(p["criterion"], ("resource_name", "campaign", "geo_id", "negative", "status"))
    resource = composite(row["resource_name"], customer, "campaignCriteria",
                         campaign.rsplit("/", 1)[1])
    search.need(row["campaign"] == campaign and row["geo_id"] == geo
                and row["negative"] is loc["negative"] and row["status"] == "ENABLED",
                "EDIT_LOCATION_CRITERION_SCOPE")
    required(p["impact_acknowledged"])
    search.need(positive_count > (0 if loc["negative"] else 1),
                "EDIT_CANNOT_REMOVE_LAST_POSITIVE_LOCATION")
    return remove("campaignCriterion", resource)


def asset_operation(action, p, mapping, customer, campaign):
    row = f.exact(p["asset"], ("resource_name", "field_type", "asset_type",
                               "owner_use_approved", "final_url",
                               "link_state", "link_source"))
    resource = identifier(row["resource_name"], customer, "assets")
    role = row["field_type"]
    search.need(role in ("SITELINK", "CALLOUT") and row["asset_type"] == role
                and row["owner_use_approved"] is True, "EDIT_ASSET_TYPE_OR_RIGHTS")
    if role == "SITELINK":
        search.same_origin_url(row["final_url"], mapping)
    else:
        search.need(row["final_url"] is None, "EDIT_CALLOUT_URL")
    if action == "ASSET_LINK":
        search.need(row["link_state"] == "ABSENT" and row["link_source"] is None,
                    "EDIT_ASSET_ALREADY_LINKED_OR_UNKNOWN")
        return search.create_operation("campaignAsset", {
            "campaign": campaign, "asset": resource, "fieldType": role,
        })
    required(p["impact_acknowledged"])
    search.need(row["link_state"] == "ENABLED" and row["link_source"] == "ADVERTISER",
                "EDIT_ASSET_LINK_SCOPE")
    link = f"customers/{customer}/campaignAssets/{campaign.rsplit('/',1)[1]}~{resource.rsplit('/',1)[1]}~{role}"
    return remove("campaignAsset", link)


def bidding_operation(action, p, customer, campaign, amount):
    b = f.exact(p["bidding"], ("strategy_type", "portfolio_resource", "settings_sha256"))
    life.evidence(b["settings_sha256"])
    search.need(b["strategy_type"] == "MANUAL_CPC" and b["portfolio_resource"] is None,
                "EDIT_MANUAL_STANDARD_BIDDING_REQUIRED")
    if action == "CPC_BID_REVIEW":
        group = group_scope(p["group"], customer, campaign)
        new = f.integer(p["new_cpc_micros"], search.MAX_MICROS)
        search.need(0 < new <= amount and new != p["group"]["cpc_bid_micros"],
                    "EDIT_CPC_LIMIT_OR_NOOP")
        return update("adGroup", group, "cpcBidMicros", str(new))
    cpa = f.integer(p["target_cpa_micros"], search.MAX_MICROS)
    search.need(0 < cpa <= amount, "EDIT_TARGET_CPA_LIMIT")
    life.evidence(p["conversion_qa_sha256"])
    required(p["learning_and_spend_acknowledged"])
    # Standard Search strategy: use the nested target CPA, not the
    # standalone TargetCpa scheme or read-only biddingStrategyType.
    return update("campaign", campaign, "maximizeConversions",
                  {"targetCpaMicros": str(cpa)}, mask="maximizeConversions.targetCpaMicros")


def budget_operation(p, baseline):
    required(p["budget_impact_acknowledged"])
    new = f.integer(p["new_daily_micros"], search.MAX_MICROS)
    minimum = f.integer(p["minimum_budget_micros"], search.MAX_MICROS)
    old = baseline["budget"]["amount_micros"]
    search.need(0 < minimum <= new <= baseline["max_daily_budget_micros"]
                and new != old and 304 * new <= 10 * baseline["max_monthly_budget_micros"],
                "EDIT_BUDGET_LIMIT_OR_NOOP")
    # Local planning bounds, never a hard spend cap. Actual minimum,
    # historical spend and remaining monthly exposure are unverified.
    return update("campaignBudget", baseline["budget"]["resource_name"],
                  "amountMicros", str(new))


def build(cfg, client, params, baseline):
    action, mapping, customer, login, amount, campaign = scope(cfg, client, params, baseline)
    if action.startswith("KEYWORD_"):
        op = keyword_operation(action, params, customer, campaign)
    elif action.startswith("NEGATIVE_KEYWORD_"):
        op = negative_operation(action, params, customer, campaign)
    elif action.startswith("LOCATION_"):
        op = location_operation(action, params, customer, campaign)
    elif action.startswith("ASSET_"):
        op = asset_operation(action, params, mapping, customer, campaign)
    elif action in ("CPC_BID_REVIEW", "BIDDING_STRATEGY_REVIEW"):
        op = bidding_operation(action, params, customer, campaign, amount)
    else:
        op = budget_operation(params, baseline)
    return RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": [op], "partialFailure": False, "validateOnly": True},
                       login_customer_id=login)


def review(cfg, client, params, baseline):
    plan = build(cfg, client, params, baseline)
    receipt = {"schema_version": 1, "action": params["action"], "config_sha256": sha(cfg),
               "baseline_sha256": sha(baseline), "parameters_sha256": sha(params),
               "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "status": "OFFLINE_SEARCH_EDIT_REVIEW",
            "operations": 1, "snapshot_authenticity": "UNVERIFIED",
            "provider_validation": "NOT_RUN", "provider_readback": "NOT_RUN",
            "v1_approval_action": None, "signed_owner_approval": "UNSUPPORTED_ACTION",
            "actual_budget_and_eligibility_verified": False,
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
        print(json.dumps({"status": "BLOCKED_INVALID_SEARCH_EDIT",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
