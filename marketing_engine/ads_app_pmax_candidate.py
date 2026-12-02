"""Offline v26 App-install and standard (non-retail) PMax candidates.

Only bounded, declared TEST inputs. No credentials, network, live validation,
approval, serving, asset uploads or budget creation. The output is a private
request candidate or a redacted review receipt, not a provider capability.
"""
import argparse
import json

from . import ads_search_candidate as search, ads_visual_candidate as visual
from . import final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

OPERATION = "ads.app_standard_pmax_candidate"
TYPES = ("APP_INSTALL", "STANDARD_PMAX")
PMAX_AUTOMATIONS = ("FINAL_URL_EXPANSION_TEXT_ASSET_AUTOMATION",
                    "TEXT_ASSET_AUTOMATION", "GENERATE_IMAGE_ENHANCEMENT",
                    "GENERATE_IMAGE_EXTRACTION", "GENERATE_ENHANCED_YOUTUBE_VIDEOS",
                    "AUTOMATED_VIDEO_CRAWL")


def own_resource(value, customer, collection):
    resource = search.resource_id(value, customer, collection)
    search.need(int(resource.rsplit("/", 1)[1]) <= 2**63 - 1, "APP_PMAX_RESOURCE_RANGE")
    return resource


def common(cfg, client, params, baseline):
    mapping, customer, login, amount = search.baseline_check(
        cfg, client, baseline, "CREATE_PAUSED_SEARCH")
    search.need(params["nonpolitical"] is True, "APP_PMAX_NONPOLITICAL")
    own_resource(baseline["budget"]["resource_name"], customer, "campaignBudgets")
    name = search.local_text(params["name"], 128)
    group_name = search.local_text(params["group_name"], 128)
    parent = f"customers/{customer}/campaigns/-1"
    campaign = {"resourceName": parent, "name": name, "status": "PAUSED",
                "campaignBudget": baseline["budget"]["resource_name"],
                "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}
    criteria = []
    geos = search.constants(params["geo_ids"], 20)
    languages = search.constants(params["language_ids"], 10)
    for geo in geos:
        criteria.append(search.create_operation("campaignCriterion", {
            "campaign": parent, "location": {"geoTargetConstant": "geoTargetConstants/" + geo},
        }))
    for language in languages:
        criteria.append(search.create_operation("campaignCriterion", {
            "campaign": parent, "language": {"languageConstant": "languageConstants/" + language},
        }))
    return mapping, customer, login, amount, campaign, group_name, criteria


def app_install(cfg, client, params, baseline):
    f.exact(params, ("campaign_type", "name", "group_name", "nonpolitical",
                     "geo_ids", "language_ids", "app", "target_cpi_micros",
                     "download_conversion", "headlines", "descriptions",
                     "store_generated_assets_acknowledged"))
    _, customer, login, amount, campaign, group_name, criteria = common(
        cfg, client, params, baseline)
    app = f.exact(params["app"], ("customer_id", "store", "app_id",
                                 "published", "owner_use_approved"))
    search.need(app["customer_id"] == customer and app["published"] is True
                and app["owner_use_approved"] is True
                and params["store_generated_assets_acknowledged"] is True,
                "APP_PMAX_APP_SCOPE")
    if app["store"] == "GOOGLE_APP_STORE":
        app_id = f.token(app["app_id"], r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
        search.need(len(app_id) <= 255, "APP_PMAX_APP_ID_LENGTH")
    elif app["store"] == "APPLE_APP_STORE":
        app_id = f.token(app["app_id"], r"[1-9][0-9]{0,19}")
    else:
        raise Blocked("APP_PMAX_APP_STORE")
    cpi = f.integer(params["target_cpi_micros"], search.MAX_MICROS)
    search.need(0 < cpi <= amount, "APP_PMAX_CPI_LIMIT")
    goal = f.exact(params["download_conversion"], ("resource_name", "app_id",
                  "store", "category", "status", "owner_use_approved"))
    conversion = own_resource(goal["resource_name"], customer, "conversionActions")
    search.need(goal["app_id"] == app_id and goal["store"] == app["store"]
                and goal["category"] == "DOWNLOAD" and goal["status"] == "ENABLED"
                and goal["owner_use_approved"] is True, "APP_PMAX_DOWNLOAD_GOAL")
    headlines = search.unique_texts(params["headlines"], 2, 5, 30)
    descriptions = search.unique_texts(params["descriptions"], 1, 5, 90)
    campaign.update(advertisingChannelType="MULTI_CHANNEL",
                    advertisingChannelSubType="APP_CAMPAIGN",
                    appCampaignSetting={"appStore": app["store"], "appId": app_id,
                                        "biddingStrategyGoalType": "OPTIMIZE_INSTALLS_TARGET_INSTALL_COST"},
                    targetCpa={"targetCpaMicros": str(cpi)},
                    selectiveOptimization={"conversionActions": [conversion]})
    group = f"customers/{customer}/adGroups/-2"
    operations = [search.create_operation("campaign", campaign)] + criteria + [
        search.create_operation("adGroup", {"resourceName": group, "campaign": campaign["resourceName"],
                                            "name": group_name, "status": "PAUSED"}),
        # App ads cannot subsequently be paused/removed individually. The
        # campaign and ad group are deliberately paused; the child ad is enabled.
        search.create_operation("adGroupAd", {"adGroup": group, "status": "ENABLED",
            "ad": {"appAd": {"headlines": [{"text": t} for t in headlines],
                             "descriptions": [{"text": t} for t in descriptions]}}}),
    ]
    return customer, login, operations, {"ad_groups": 1, "ads": 1,
                                        "inline_texts": len(headlines) + len(descriptions),
                                        "campaign_criteria": len(criteria)}


def standard_pmax(cfg, client, params, baseline):
    f.exact(params, ("campaign_type", "name", "group_name", "nonpolitical",
                     "geo_ids", "language_ids", "final_url", "business_name",
                     "headlines", "long_headlines", "descriptions", "images",
                     "conversion_goal", "remaining_automation_acknowledged"))
    mapping, customer, login, _, campaign, group_name, criteria = common(
        cfg, client, params, baseline)
    url = search.same_origin_url(params["final_url"], mapping)
    search.need(params["remaining_automation_acknowledged"] is True,
                "APP_PMAX_AUTOMATION_ACKNOWLEDGMENT")
    goal = f.exact(params["conversion_goal"], ("customer_id", "category",
                   "account_default_only", "primary_action_ids", "owner_use_approved"))
    search.need(goal["customer_id"] == customer and goal["category"] in ("LEAD", "PURCHASE")
                and goal["account_default_only"] is True and goal["owner_use_approved"] is True,
                "APP_PMAX_GOAL_SCOPE")
    # Require an explicit declaration of the existing account-default goal set.
    # This is NOT a provider verification or a mutation of conversion goals.
    ids = f.arr(goal["primary_action_ids"], 10)
    search.need(bool(ids), "APP_PMAX_GOAL_REQUIRED")
    goals = [own_resource(x, customer, "conversionActions") for x in ids]
    search.need(len(goals) == len(set(goals)), "APP_PMAX_DUPLICATE_GOAL")
    business = search.local_text(params["business_name"], 25)
    headlines = search.unique_texts(params["headlines"], 3, 15, 30)
    long_headlines = search.unique_texts(params["long_headlines"], 1, 5, 90)
    descriptions = search.unique_texts(params["descriptions"], 2, 5, 90)
    search.need(any(sum(2 if search.unicodedata.east_asian_width(c) in ("W", "F")
                        else 1 for c in t) <= 60 for t in descriptions),
                "APP_PMAX_SHORT_DESCRIPTION_REQUIRED")
    images = f.exact(params["images"], ("landscape", "square", "logo"))
    landscape = visual.image(images["landscape"], customer, 600, 314, 191, 100)["asset"]
    square = visual.image(images["square"], customer, 300, 300, 1, 1)["asset"]
    logo = visual.image(images["logo"], customer, 128, 128, 1, 1)["asset"]
    search.need(len({landscape, square, logo}) == 3, "APP_PMAX_IMAGE_REUSE")
    campaign.update(advertisingChannelType="PERFORMANCE_MAX", brandGuidelinesEnabled=True,
                    maximizeConversions={},
                    assetAutomationSettings=[{"assetAutomationType": kind,
                                              "assetAutomationStatus": "OPTED_OUT"}
                                             for kind in PMAX_AUTOMATIONS])
    parent = campaign["resourceName"]
    group = f"customers/{customer}/assetGroups/-2"
    asset_creates, campaign_links, group_links = [], [], []
    # Temporary IDs are unique across the whole mutate request and created
    # before use; each text is bound to its exact field type.
    def text_asset(value):
        resource = f"customers/{customer}/assets/-{3 + len(asset_creates)}"
        asset_creates.append(search.create_operation("asset", {
            "resourceName": resource, "textAsset": {"text": value},
        }))
        return resource

    campaign_links.append(search.create_operation("campaignAsset", {
        "campaign": parent, "asset": text_asset(business), "fieldType": "BUSINESS_NAME",
    }))
    campaign_links.append(search.create_operation("campaignAsset", {
        "campaign": parent, "asset": logo, "fieldType": "LOGO",
    }))
    for field_type, texts in (("HEADLINE", headlines), ("LONG_HEADLINE", long_headlines),
                              ("DESCRIPTION", descriptions)):
        for value in texts:
            group_links.append(search.create_operation("assetGroupAsset", {
                "assetGroup": group, "asset": text_asset(value), "fieldType": field_type,
            }))
    for field_type, resource in (("MARKETING_IMAGE", landscape), ("SQUARE_MARKETING_IMAGE", square)):
        group_links.append(search.create_operation("assetGroupAsset", {
            "assetGroup": group, "asset": resource, "fieldType": field_type,
        }))
    operations = asset_creates + [search.create_operation("campaign", campaign)] + campaign_links
    operations += criteria + [search.create_operation("assetGroup", {
        "resourceName": group, "campaign": parent, "name": group_name,
        "status": "PAUSED", "finalUrls": [url],
    })] + group_links
    return customer, login, operations, {
        "asset_groups": 1, "text_asset_creates": len(asset_creates),
        "existing_images": 3, "campaign_asset_links": len(campaign_links),
        "asset_group_links": len(group_links), "campaign_criteria": len(criteria),
    }


def build(cfg, client, params, baseline):
    f.obj(params)
    kind = params.get("campaign_type")
    search.need(type(kind) is str and kind in TYPES, "APP_PMAX_CAMPAIGN_TYPE")
    builder = app_install if kind == "APP_INSTALL" else standard_pmax
    customer, login, operations, counts = builder(cfg, client, params, baseline)
    search.need(len(operations) <= 150, "APP_PMAX_OPERATION_LIMIT")
    plan = RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": operations, "partialFailure": False,
                        "validateOnly": True}, login_customer_id=login)
    return plan, {**counts, "campaigns": 1, "operations": len(operations)}


def review(cfg, client, params, baseline):
    plan, counts = build(cfg, client, params, baseline)
    receipt = {"schema_version": 1, "campaign_type": params["campaign_type"],
               "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
               "declarations_sha256": sha(params), "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "counts": counts,
            "status": "OFFLINE_APP_STANDARD_PMAX_REVIEW",
            "app_asset_and_goal_eligibility_verified": False,
            "automated_asset_behavior_verified": False,
            "test_account_identity": "OWNER_DECLARED_UNVERIFIED",
            "request_body_exported": False, "signed_owner_approval": "NOT_RUN",
            "provider_validation": "NOT_RUN", "provider_readback": "NOT_RUN",
            "mutation_execution": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False, "production_release": "BLOCKED"}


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
        print(json.dumps({"status": "BLOCKED_INVALID_APP_STANDARD_PMAX_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
