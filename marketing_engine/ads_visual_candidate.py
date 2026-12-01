"""Offline static-image Display and Demand Gen request candidates.

Existing customer-owned image references only. No uploads, new budgets, provider
validation, activation, credentials, transport registration or live execution.
Every resource/eligibility observation is an unauthenticated TEST declaration.
"""
import argparse
import json

from . import ads_search_candidate as search, final_routes as f
from .core import Blocked, RequestPlan, is_domain, load_config, sha

OPERATION = "ads.visual_campaign_candidate"
TYPES = ("STANDARD_DISPLAY", "DEMAND_GEN_DISCOVER_IMAGE")
CHANNELS = ("discover", "display", "gmail", "maps", "youtubeInFeed",
            "youtubeInStream", "youtubeShorts")


def image(row, customer, minimum_width, minimum_height, ratio_num, ratio_den):
    f.exact(row, ("resource_name", "width", "height", "mime_type", "owner_use_approved"))
    resource = search.resource_id(row["resource_name"], customer, "assets")
    search.need(int(resource.rsplit("/", 1)[1]) <= 2**63 - 1, "VISUAL_ASSET_ID_RANGE")
    width = f.integer(row["width"], 20000)
    height = f.integer(row["height"], 20000)
    search.need(row["mime_type"] in ("image/jpeg", "image/png")
                and row["owner_use_approved"] is True
                and width >= minimum_width and height >= minimum_height
                and abs(width * ratio_den - height * ratio_num) * 100
                <= height * ratio_num, "VISUAL_IMAGE_DECLARATION")
    return {"asset": resource}


def build(cfg, client, params, baseline):
    f.obj(params)
    kind = params.get("campaign_type")
    search.need(type(kind) is str and kind in TYPES, "VISUAL_CAMPAIGN_TYPE")
    fields = ("campaign_type", "name", "group_name", "nonpolitical",
              "geo_ids", "language_ids", "business_name", "headlines",
              "descriptions", "final_url", "images")
    if kind == "STANDARD_DISPLAY":
        fields += ("long_headline", "cpc_bid_micros", "placement_domains")
    else:
        fields += ("minimum_budget", "audience", "discover_only")
    f.exact(params, fields)
    mapping, customer, login, amount = search.baseline_check(
        cfg, client, baseline, "CREATE_PAUSED_SEARCH")
    search.need(params["nonpolitical"] is True, "VISUAL_NONPOLITICAL_REQUIRED")
    name = search.local_text(params["name"], 128)
    group_name = search.local_text(params["group_name"], 128)
    geos = search.constants(params["geo_ids"], 20)
    languages = search.constants(params["language_ids"], 10)
    url = search.same_origin_url(params["final_url"], mapping)
    images = f.exact(params["images"], ("landscape", "square", "logo"))
    landscape = image(images["landscape"], customer, 600, 314, 191, 100)
    square = image(images["square"], customer, 300, 300, 1, 1)
    logo = image(images["logo"], customer, 128, 128, 1, 1)
    search.need(len({x["asset"] for x in (landscape, square, logo)}) == 3,
                "VISUAL_ASSET_REUSE_UNSUPPORTED")
    creative = {
        "businessName": search.local_text(params["business_name"], 25),
        "headlines": [{"text": t} for t in search.unique_texts(params["headlines"], 1, 5, 30)],
        "descriptions": [{"text": t} for t in search.unique_texts(params["descriptions"], 1, 5, 90)],
        "marketingImages": [landscape], "squareMarketingImages": [square],
    }
    parent = f"customers/{customer}/campaigns/-1"
    group = f"customers/{customer}/adGroups/-2"
    campaign = {
        "resourceName": parent, "name": name, "status": "PAUSED",
        "campaignBudget": baseline["budget"]["resource_name"],
        "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
    }
    ad_group = {"resourceName": group, "campaign": parent, "name": group_name,
                "status": "PAUSED", "optimizedTargetingEnabled": False}
    criteria = []
    placements = 0
    if kind == "STANDARD_DISPLAY":
        bid = f.integer(params["cpc_bid_micros"], search.MAX_MICROS)
        search.need(0 < bid <= amount, "VISUAL_DISPLAY_BID")
        domains = f.arr(params["placement_domains"], 20)
        search.need(bool(domains) and all(is_domain(v) and v == v.lower()
                    and v != "adsenseformobileapps.com" for v in domains),
                    "VISUAL_PLACEMENT_DOMAIN")
        search.need(len(set(domains)) == len(domains), "VISUAL_DUPLICATE_PLACEMENT")
        campaign.update(advertisingChannelType="DISPLAY", manualCpc={},
                        geoTargetTypeSetting={"positiveGeoTargetType": "PRESENCE",
                                              "negativeGeoTargetType": "PRESENCE"})
        ad_group.update(type="DISPLAY_STANDARD", cpcBidMicros=str(bid),
                        targetingSetting={"targetRestrictions": [
                            {"targetingDimension": "PLACEMENT", "bidOnly": False}]})
        for domain in domains:
            criteria.append(search.create_operation("adGroupCriterion", {
                "adGroup": group, "status": "ENABLED", "placement": {"url": domain},
            }))
        placements = len(domains)
        creative.update(longHeadline={"text": search.local_text(params["long_headline"], 90)},
                        squareLogoImages=[logo], allowFlexibleColor=True,
                        controlSpec={"enableAssetEnhancements": False,
                                     "enableAutogenVideo": False})
        creative_field = "responsiveDisplayAd"
        criterion_kind, criterion_parent = "campaignCriterion", {"campaign": parent}
    else:
        minimum = f.exact(params["minimum_budget"], ("currency", "daily_micros",
                                                      "source"))
        floor = f.integer(minimum["daily_micros"], search.MAX_MICROS)
        search.need(minimum["currency"] == baseline["currency"]
                    and minimum["source"] == "DECLARED_V26_CURRENCY_CONSTANT"
                    and 0 < floor <= amount, "VISUAL_DEMAND_GEN_MINIMUM_BUDGET")
        audience = f.exact(params["audience"], ("resource_name", "owner_use_approved",
                                              "eligible_non_sensitive_no_customer_match"))
        audience_id = search.resource_id(audience["resource_name"], customer, "audiences")
        search.need(int(audience_id.rsplit("/", 1)[1]) <= 2**63 - 1
                    and audience["owner_use_approved"] is True
                    and audience["eligible_non_sensitive_no_customer_match"] is True
                    and params["discover_only"] is True, "VISUAL_DEMAND_GEN_AUDIENCE_SCOPE")
        campaign.update(advertisingChannelType="DEMAND_GEN", maximizeConversions={},
                        demandGenCampaignSettings={"upgradedTargeting": True})
        ad_group.update(audienceSetting={"useAudienceGrouped": True},
                        demandGenAdGroupSettings={"channelControls": {
                            "selectedChannels": {k: k == "discover" for k in CHANNELS}}})
        criteria.append(search.create_operation("adGroupCriterion", {
            "adGroup": group, "status": "ENABLED", "audience": {"audience": audience_id},
        }))
        creative["logoImages"] = [logo]
        creative_field = "demandGenMultiAssetAd"
        criterion_kind, criterion_parent = "adGroupCriterion", {"adGroup": group}
    for geo in geos:
        criteria.append(search.create_operation(criterion_kind, {
            **criterion_parent, "location": {"geoTargetConstant": "geoTargetConstants/" + geo},
        }))
    for language in languages:
        criteria.append(search.create_operation(criterion_kind, {
            **criterion_parent, "language": {"languageConstant": "languageConstants/" + language},
        }))
    operations = [search.create_operation("campaign", campaign),
                  search.create_operation("adGroup", ad_group)] + criteria
    operations.append(search.create_operation("adGroupAd", {
        "adGroup": group, "status": "PAUSED",
        "ad": {"finalUrls": [url], creative_field: creative},
    }))
    plan = RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": operations, "partialFailure": False,
                        "validateOnly": True}, login_customer_id=login)
    return plan, {"campaigns": 1, "ad_groups": 1, "ads": 1, "existing_images": 3,
                  "geo_targets": len(geos), "languages": len(languages),
                  "placement_domains": placements, "audiences": int(kind != "STANDARD_DISPLAY"),
                  "operations": len(operations)}


def review(cfg, client, params, baseline):
    plan, counts = build(cfg, client, params, baseline)
    receipt = {"schema_version": 1, "campaign_type": params["campaign_type"],
               "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
               "declarations_sha256": sha(params), "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "counts": counts,
            "status": "OFFLINE_VISUAL_CANDIDATE_REVIEW",
            "asset_metadata_and_rights_verified": False,
            "actual_audience_and_targeting_verified": False,
            "currency_minimum_and_conversion_goals_verified": False,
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
        print(json.dumps({"status": "BLOCKED_INVALID_VISUAL_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
