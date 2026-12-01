"""Offline retail campaign request candidates. Never contacts Google.

Only a single standard Shopping or feed-only retail PMax campaign, a dedicated
existing budget and a declared linked merchant/feed are supported. Scope is
the entire eligible feed, explicitly acknowledged. All plans are TEST-only,
validateOnly and blocked from live execution. No new budgets or asset uploads.
"""
import argparse
import json

from . import ads_search_candidate as search, final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

TYPES = ("STANDARD_SHOPPING", "RETAIL_PMAX_FEED_ONLY")
OPERATION = "ads.retail_campaign_candidate"


def build(cfg, client, params, baseline, merchant):
    f.obj(params)
    kind = params.get("campaign_type")
    search.need(type(kind) is str and kind in TYPES, "RETAIL_CANDIDATE_TYPE")
    fields = ("campaign_type", "name", "group_name", "nonpolitical",
              "geo_ids", "language_ids", "feed_label", "all_eligible_feed_products")
    if kind == "STANDARD_SHOPPING":
        fields += ("campaign_priority", "cpc_bid_micros")
    f.exact(params, fields)
    mapping, customer, login, amount = search.baseline_check(
        cfg, client, baseline, "CREATE_PAUSED_SEARCH")
    merchant_id = f.target(cfg, client, "merchant_account_id")
    f.token(merchant_id, r"[1-9][0-9]{0,18}")
    search.need(int(merchant_id) <= 2**63 - 1, "RETAIL_CANDIDATE_MERCHANT_ID_RANGE")
    f.exact(merchant, ("schema_version", "environment", "ads_customer_id",
                       "merchant_account_id", "link_status", "feed_label",
                       "product_scope", "inventory_type", "website_origin"))
    feed = f.token(params["feed_label"], r"[A-Z0-9_-]{1,20}")
    search.need(type(merchant["schema_version"]) is int and merchant["schema_version"] == 1
                and merchant["environment"] == "TEST"
                and merchant["ads_customer_id"] == customer
                and merchant["merchant_account_id"] == merchant_id
                and merchant["link_status"] == "LINKED"
                and merchant["feed_label"] == feed
                and merchant["product_scope"] == "ALL_ELIGIBLE_FEED_PRODUCTS"
                and merchant["inventory_type"] == "STANDARD_ONLINE_RETAIL"
                and merchant["website_origin"] == mapping.get("public_origin")
                and params["all_eligible_feed_products"] is True,
                "RETAIL_CANDIDATE_MERCHANT_SCOPE")
    search.same_origin_url(merchant["website_origin"], mapping)
    search.need(params["nonpolitical"] is True, "RETAIL_CANDIDATE_NONPOLITICAL")
    name = search.local_text(params["name"], 128)
    group_name = search.local_text(params["group_name"], 128)
    geos = search.constants(params["geo_ids"], 20)
    languages = search.constants(params["language_ids"], 10)
    parent = f"customers/{customer}/campaigns/-1"
    campaign = {
        "resourceName": parent, "name": name, "status": "PAUSED",
        "campaignBudget": baseline["budget"]["resource_name"],
        "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
        "shoppingSetting": {"merchantId": merchant_id, "feedLabel": feed,
                            "enableLocal": False},
        "geoTargetTypeSetting": {"positiveGeoTargetType": "PRESENCE",
                                 "negativeGeoTargetType": "PRESENCE"},
    }
    children = []
    if kind == "STANDARD_SHOPPING":
        priority = f.integer(params["campaign_priority"], 2)
        bid = f.integer(params["cpc_bid_micros"], search.MAX_MICROS)
        search.need(0 < bid <= amount, "RETAIL_CANDIDATE_BID")
        campaign.update(advertisingChannelType="SHOPPING", manualCpc={})
        campaign["shoppingSetting"]["campaignPriority"] = priority
        group = f"customers/{customer}/adGroups/-2"
        children = [
            search.create_operation("adGroup", {
                "resourceName": group, "name": group_name, "campaign": parent,
                "type": "SHOPPING_PRODUCT_ADS", "status": "PAUSED",
                "cpcBidMicros": str(bid),
            }),
            search.create_operation("adGroupAd", {
                "adGroup": group, "status": "PAUSED", "ad": {"shoppingProductAd": {}},
            }),
            search.create_operation("adGroupCriterion", {
                "adGroup": group, "status": "ENABLED", "negative": False,
                "listingGroup": {"type": "UNIT"}, "cpcBidMicros": str(bid),
            }),
        ]
        counts = {"ad_groups": 1, "shopping_product_ads": 1, "asset_groups": 0}
    else:
        campaign.update(advertisingChannelType="PERFORMANCE_MAX",
                        maximizeConversionValue={}, brandGuidelinesEnabled=True,
                        assetAutomationSettings=[{
                            "assetAutomationType": "FINAL_URL_EXPANSION_TEXT_ASSET_AUTOMATION",
                            "assetAutomationStatus": "OPTED_OUT"}])
        group = f"customers/{customer}/assetGroups/-2"
        # Retail-only exception: no custom assets; Google can derive assets
        # from the merchant feed. Never treat this as a general PMax builder.
        children = [
            search.create_operation("assetGroup", {
                "resourceName": group, "campaign": parent, "name": group_name,
                "status": "PAUSED",
            }),
            search.create_operation("assetGroupListingGroupFilter", {
                "assetGroup": group, "type": "UNIT_INCLUDED", "listingSource": "SHOPPING",
            }),
        ]
        counts = {"ad_groups": 0, "shopping_product_ads": 0, "asset_groups": 1}
    operations = [search.create_operation("campaign", campaign)]
    for geo in geos:
        operations.append(search.create_operation("campaignCriterion", {
            "campaign": parent, "location": {"geoTargetConstant": "geoTargetConstants/" + geo},
        }))
    for lang in languages:
        operations.append(search.create_operation("campaignCriterion", {
            "campaign": parent, "language": {"languageConstant": "languageConstants/" + lang},
        }))
    operations += children
    plan = RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/googleAds:mutate",
                       {"mutateOperations": operations, "partialFailure": False,
                        "validateOnly": True}, login_customer_id=login)
    return plan, {**counts, "campaigns": 1, "listing_groups": 1,
                  "geo_targets": len(geos), "languages": len(languages),
                  "operations": len(operations)}


def review(cfg, client, params, baseline, merchant):
    plan, counts = build(cfg, client, params, baseline, merchant)
    receipt = {"schema_version": 1, "campaign_type": params["campaign_type"],
               "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
               "merchant_declaration_sha256": sha(merchant),
               "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "counts": counts,
            "status": "OFFLINE_RETAIL_CANDIDATE_REVIEW",
            "product_scope": "ALL_ELIGIBLE_FEED_PRODUCTS",
            "merchant_link_and_inventory_verified": False,
            "test_account_identity": "OWNER_DECLARED_UNVERIFIED",
            "conversion_value_measurement_verified": False,
            "request_body_exported": False, "signed_owner_approval": "NOT_RUN",
            "provider_validation": "NOT_RUN", "provider_readback": "NOT_RUN",
            "mutation_execution": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False, "production_release": "BLOCKED"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("config", "client", "parameters", "baseline", "merchant"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args(argv)
    try:
        _, cfg = load_config(args.config)
        params, _ = f.load_json(args.parameters)
        baseline, _ = f.load_json(args.baseline)
        merchant, _ = f.load_json(args.merchant)
        result = review(cfg, args.client, params, baseline, merchant)
    except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError):
        print(json.dumps({"status": "BLOCKED_INVALID_RETAIL_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
