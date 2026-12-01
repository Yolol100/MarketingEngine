"""Offline v26 targeting, optional assets and campaign-goal review candidates.

Fixed TEST-only declared inputs, one paused campaign, no account-wide changes,
no provider calls, signatures or transport registration. Goal and creative
eligibility, completeness and provenance must be verified independently.
"""
import argparse
import json

from . import ads_campaign_lifecycle as life, ads_cross_channel_edit_candidate as cross
from . import ads_search_candidate as search, ads_search_edit_candidate as edit
from . import final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

OPERATION = "ads.target_asset_goal_candidate"
ACTIONS = {
    "DEMAND_GEN_LOCATION_ADD": ("group", "targeting", "criterion"),
    "DEMAND_GEN_LOCATION_REMOVE": ("group", "targeting", "criterion", "impact_acknowledged"),
    "DEMAND_GEN_LANGUAGE_ADD": ("group", "targeting", "criterion"),
    "DEMAND_GEN_LANGUAGE_REMOVE": ("group", "targeting", "criterion", "impact_acknowledged"),
    "PMAX_THEME_ADD": ("group", "theme", "theme_inventory"),
    "PMAX_THEME_REMOVE": ("group", "theme", "theme_inventory", "impact_acknowledged"),
    "PMAX_PORTRAIT_LINK": ("group", "asset", "asset_inventory"),
    "PMAX_PORTRAIT_UNLINK": ("group", "asset", "asset_inventory", "impact_acknowledged"),
    "SEARCH_GROUP_ASSET_LINK": ("group", "asset"),
    "SEARCH_GROUP_ASSET_UNLINK": ("group", "asset", "impact_acknowledged"),
    "CAMPAIGN_GOALS_REVIEW": ("goals",),
}
GOAL_VARIANTS = {"SEARCH", "STANDARD_SHOPPING", *cross.PMAX}
CATEGORIES = frozenset("""
ADD_TO_CART BEGIN_CHECKOUT BOOK_APPOINTMENT CONTACT CONVERTED_LEAD DEFAULT DOWNLOAD
ENGAGEMENT GET_DIRECTIONS IMPORTED_LEAD IN_APP_AD_REVENUE MESSAGE_LEAD OUTBOUND_CLICK
PAGE_VIEW PHONE_CALL_LEAD PURCHASE QUALIFIED_LEAD REQUEST_QUOTE SIGNUP STORE_SALE
STORE_VISIT SUBMIT_LEAD_FORM SUBSCRIBE_PAID YOUTUBE_FOLLOW_ON_VIEWS
""".split())
ORIGINS = frozenset("APP CALL_FROM_ADS GOOGLE_HOSTED LOCAL_SERVICES_ADS STORE WEBSITE YOUTUBE_HOSTED".split())
# Deliberately narrower than Google's full supported goal matrix.
SELECTABLE_GOALS = {
    ("SUBMIT_LEAD_FORM", "WEBSITE"), ("REQUEST_QUOTE", "WEBSITE"),
    ("BOOK_APPOINTMENT", "WEBSITE"), ("CONTACT", "WEBSITE"),
    ("PURCHASE", "WEBSITE"), ("PHONE_CALL_LEAD", "CALL_FROM_ADS"),
}


def demand_gen(action, group, params, customer, kind):
    search.need(kind == "DEMAND_GEN_DISCOVER_IMAGE", "TAG_DEMAND_GEN_VARIANT")
    targeting = f.exact(params["targeting"], ("upgraded_targeting", "conflict_reviewed",
                                             "existing_positive_count"))
    search.need(targeting["upgraded_targeting"] is True
                and targeting["conflict_reviewed"] is True,
                "TAG_DEMAND_GEN_TARGETING_LEVEL")
    count = f.integer(targeting["existing_positive_count"], 100000)
    # Keep a conservative existing positive criterion set; first/last target
    # changes have wider reach implications and are not covered here.
    search.need(count > 0, "TAG_EXISTING_POSITIVE_TARGET_REQUIRED")
    is_geo = "_LOCATION_" in action
    adding = action.endswith("_ADD")
    row = params["criterion"]
    fields = ("constant_id", "eligible_declared", "negative")
    f.exact(row, fields if adding else fields + ("resource_name", "ad_group", "status"))
    constant = search.constants([row["constant_id"]], 1)[0]
    search.need(row["eligible_declared"] is True and type(row["negative"]) is bool
                and (is_geo or row["negative"] is False), "TAG_CRITERION_ELIGIBILITY")
    if adding:
        field, ref = ("location", "geoTargetConstant") if is_geo else ("language", "languageConstant")
        prefix = "geoTargetConstants/" if is_geo else "languageConstants/"
        return search.create_operation("adGroupCriterion", {
            "adGroup": group, "status": "ENABLED", "negative": row["negative"],
            field: {ref: prefix + constant},
        })
    resource = edit.composite(row["resource_name"], customer, "adGroupCriteria",
                              group.rsplit("/", 1)[1])
    search.need(row["ad_group"] == group and row["status"] == "ENABLED",
                "TAG_CRITERION_PARENT")
    edit.required(params["impact_acknowledged"])
    search.need(row["negative"] or count > 1, "TAG_LAST_POSITIVE_TARGET")
    return edit.remove("adGroupCriterion", resource)


def pmax_theme(action, group, params, customer, kind):
    search.need(kind in cross.PMAX, "TAG_PMAX_VARIANT")
    inv = f.exact(params["theme_inventory"], ("count", "duplicate_reviewed",
                                             "inventory_sha256"))
    life.evidence(inv["inventory_sha256"])
    count = f.integer(inv["count"], 100)
    search.need(inv["duplicate_reviewed"] is True, "TAG_THEME_DUPLICATES")
    adding = action.endswith("_ADD")
    theme = f.exact(params["theme"], ("text",) if adding else
                    ("text", "resource_name", "asset_group", "signal_type"))
    text = search.local_text(theme["text"], 40)
    # Conservative local subset, not a claim about Google's full limits.
    search.need(1 <= len(text.split()) <= 6 and any(c.isalnum() for c in text)
                and all(c.isalnum() or c in " -'" for c in text), "TAG_THEME_TEXT")
    if adding:
        search.need(count < 25, "TAG_LOCAL_THEME_LIMIT")
        return search.create_operation("assetGroupSignal", {
            "assetGroup": group, "searchTheme": {"text": text},
        })
    search.need(count > 0 and theme["asset_group"] == group
                and theme["signal_type"] == "SEARCH_THEME", "TAG_THEME_SCOPE")
    edit.required(params["impact_acknowledged"])
    return edit.remove("assetGroupSignal", edit.composite(
        theme["resource_name"], customer, "assetGroupSignals", group.rsplit("/", 1)[1]))


def pmax_portrait(action, group, params, customer, kind):
    # Do not add a lone optional custom asset to a feed-only retail group:
    # it may require the full custom-creative set in one atomic request.
    search.need(kind == "STANDARD_PMAX", "TAG_NONRETAIL_PMAX_ONLY")
    inv = f.exact(params["asset_inventory"], ("portrait_count", "required_assets_complete",
                  "inventory_sha256"))
    life.evidence(inv["inventory_sha256"])
    count = f.integer(inv["portrait_count"], 20)
    search.need(inv["required_assets_complete"] is True, "TAG_REQUIRED_ASSET_INVENTORY")
    asset = f.exact(params["asset"], ("resource_name", "asset_type", "width", "height",
                    "file_size_bytes", "owner_use_approved", "link_state", "link_source"))
    resource = edit.identifier(asset["resource_name"], customer, "assets")
    w, h = f.integer(asset["width"], 20000), f.integer(asset["height"], 20000)
    size = f.integer(asset["file_size_bytes"], 5120000)
    search.need(asset["asset_type"] == "IMAGE" and asset["owner_use_approved"] is True
                and w >= 480 and h >= 600 and 5 * w == 4 * h and size > 0,
                "TAG_PORTRAIT_DECLARATION")
    role = "PORTRAIT_MARKETING_IMAGE"
    if action.endswith("_LINK"):
        search.need(count < 20 and asset["link_state"] == "ABSENT"
                    and asset["link_source"] is None, "TAG_PORTRAIT_LINK_STATE")
        return search.create_operation("assetGroupAsset", {
            "assetGroup": group, "asset": resource, "fieldType": role,
        })
    edit.required(params["impact_acknowledged"])
    search.need(count > 0 and asset["link_state"] == "ENABLED"
                and asset["link_source"] == "ADVERTISER", "TAG_PORTRAIT_UNLINK_STATE")
    return edit.remove("assetGroupAsset",
        f"customers/{customer}/assetGroupAssets/{group.rsplit('/', 1)[1]}~{resource.rsplit('/', 1)[1]}~{role}")


def search_group_asset(action, group, params, mapping, customer, campaign, kind):
    search.need(kind == "SEARCH", "TAG_SEARCH_ASSET_VARIANT")
    # Reuse the existing type, rights, URL and link-state rules. Construct
    # only the exact AdGroupAsset association, never mutate the shared asset.
    linking = action.endswith("_LINK")
    original = edit.asset_operation("ASSET_LINK" if linking else "ASSET_UNLINK_REVIEW",
                                    params, mapping, customer, campaign)
    if linking:
        item = original["campaignAssetOperation"]["create"]
        return search.create_operation("adGroupAsset", {
            "adGroup": group, "asset": item["asset"], "fieldType": item["fieldType"],
        })
    asset = params["asset"]
    ident = edit.identifier(asset["resource_name"], customer, "assets").rsplit("/", 1)[1]
    return edit.remove("adGroupAsset",
        f"customers/{customer}/adGroupAssets/{group.rsplit('/', 1)[1]}~{ident}~{asset['field_type']}")


def campaign_goals(params, customer, campaign, kind):
    search.need(kind in GOAL_VARIANTS, "TAG_GOAL_VARIANT_UNSUPPORTED")
    goals = f.exact(params["goals"], ("conversion_customer_id", "goal_config_level",
        "custom_conversion_goal", "complete_inventory_declared", "measurement_qa_sha256",
        "override_account_defaults_acknowledged", "bidding_impact_acknowledged", "rows"))
    life.evidence(goals["measurement_qa_sha256"])
    search.need(goals["conversion_customer_id"] == customer
                and goals["goal_config_level"] in ("CUSTOMER", "CAMPAIGN")
                and goals["custom_conversion_goal"] is None
                and goals["complete_inventory_declared"] is True
                and goals["override_account_defaults_acknowledged"] is True
                and goals["bidding_impact_acknowledged"] is True, "TAG_GOAL_SCOPE")
    operations, seen = [], set()
    selected = 0
    campaign_id = campaign.rsplit("/", 1)[1]
    rows = f.arr(goals["rows"], 100)
    search.need(bool(rows), "TAG_GOALS_EMPTY")
    for row in rows:
        f.exact(row, ("resource_name", "campaign", "category", "origin",
                      "current_biddable", "desired_biddable", "enabled_primary_actions"))
        cat, origin = row["category"], row["origin"]
        search.need(type(cat) is str and cat in CATEGORIES and type(origin) is str
                    and origin in ORIGINS, "TAG_UNKNOWN_GOAL_CATEGORY")
        pair = (cat, origin)
        expected = f"customers/{customer}/campaignConversionGoals/{campaign_id}~{cat}~{origin}"
        search.need(pair not in seen and row["resource_name"] == expected
                    and row["campaign"] == campaign
                    and type(row["current_biddable"]) is bool
                    and type(row["desired_biddable"]) is bool, "TAG_GOAL_IDENTITY")
        seen.add(pair)
        active = f.integer(row["enabled_primary_actions"], 100000)
        if row["desired_biddable"]:
            search.need(pair in SELECTABLE_GOALS and active > 0, "TAG_GOAL_PRIMARY_OR_TYPE")
            selected += 1
        if row["desired_biddable"] != row["current_biddable"]:
            operations.append(edit.update("campaignConversionGoal", expected, "biddable",
                                          row["desired_biddable"]))
    search.need(selected > 0 and bool(operations), "TAG_GOAL_ALL_DISABLED_OR_NOOP")
    return operations


def build(cfg, client, params, baseline):
    action, kind, mapping, customer, login, campaign = cross.check_scope(
        cfg, client, params, baseline, action_fields=ACTIONS)
    if action == "CAMPAIGN_GOALS_REVIEW":
        operations = campaign_goals(params, customer, campaign, kind)
    else:
        group, _ = cross.group_scope(params["group"], customer, campaign, kind)
        search.need(params["group"]["status"] == "PAUSED", "TAG_CHILD_GROUP_PAUSED")
        if action.startswith("DEMAND_GEN_"):
            op = demand_gen(action, group, params, customer, kind)
        elif action.startswith("PMAX_THEME_"):
            op = pmax_theme(action, group, params, customer, kind)
        elif action.startswith("PMAX_PORTRAIT_"):
            op = pmax_portrait(action, group, params, customer, kind)
        else:
            op = search_group_asset(action, group, params, mapping, customer, campaign, kind)
        operations = [op]
    return RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": operations, "partialFailure": False, "validateOnly": True},
                       login_customer_id=login)


def review(cfg, client, params, baseline):
    plan = build(cfg, client, params, baseline)
    receipt = {"schema_version": 1, "action": params["action"],
               "campaign_type": params["campaign_type"], "config_sha256": sha(cfg),
               "baseline_sha256": sha(baseline), "parameters_sha256": sha(params),
               "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt),
            "status": "OFFLINE_TARGET_ASSET_GOAL_REVIEW",
            "operations": len(plan.body["mutateOperations"]),
            "snapshot_authenticity": "UNVERIFIED", "provider_validation": "NOT_RUN",
            "provider_readback": "NOT_RUN", "actual_eligibility_verified": False,
            "request_body_exported": False, "mutation_execution": "NOT_RUN",
            "signed_owner_approval": "UNSUPPORTED_ACTION", "v1_approval_action": None,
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
        print(json.dumps({"status": "BLOCKED_INVALID_TARGET_ASSET_GOAL_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
