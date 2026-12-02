"""Offline Google Ads v26 Search bundle and lifecycle review.

TEST-declared input only. Does not authenticate the snapshot, sign approvals,
retrieve credentials, contact Google, or register a provider transport.
All request bodies remain validateOnly; no execution path is added.
"""
import argparse
import json
import re
import unicodedata

from . import final_routes as f
from .core import Blocked, RequestPlan, load_config, sha, valid_field, valid_http_url

ACTIONS = ("CREATE_PAUSED_SEARCH", "RENAME_PAUSED", "PAUSE", "ENABLE_REVIEW",
           "REMOVE_PAUSED_REVIEW")
OPERATION = "ads.search_campaign_candidate"
MAX_MICROS = 10**14
BASELINE_FIELDS = ("schema_version", "environment", "customer_id", "login_customer_id",
                   "currency", "max_daily_budget_micros", "max_monthly_budget_micros",
                   "budget", "campaign")
BUDGET_FIELDS = ("resource_name", "amount_micros", "period", "status", "type",
                 "explicitly_shared", "reference_count", "aligned_bidding_strategy_id")
CAMPAIGN_FIELDS = ("resource_name", "name", "status", "channel", "budget_resource",
                   "nonpolitical")


def need(condition, code):
    if not condition:
        raise Blocked(code)


def resource_id(value, customer, collection):
    return f.token(value, rf"customers/{customer}/{collection}/[1-9][0-9]{{0,18}}")


def local_text(value, maximum):
    f.text(value, maximum)
    need(value == value.strip() and value == unicodedata.normalize("NFC", value)
         and all(not unicodedata.category(c).startswith("C") for c in value),
         "SEARCH_CANDIDATE_UNSAFE_TEXT")
    need(sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
             for c in value) <= maximum, "SEARCH_CANDIDATE_TEXT_LIMIT")
    return value


def identity(value):
    return " ".join(value.casefold().split())


def unique_texts(values, minimum, maximum, length):
    f.arr(values, maximum)
    need(len(values) >= minimum, "SEARCH_CANDIDATE_ASSET_COUNT")
    result = [local_text(v, length) for v in values]
    need(len({identity(v) for v in result}) == len(result), "SEARCH_CANDIDATE_DUPLICATE_ASSET")
    return result


def keyword(value):
    f.exact(value, ("text", "match_type"))
    txt = local_text(value["text"], 80)
    # Narrow local subset: literal words, spaces, hyphens and apostrophes.
    # Google permits more symbols; support those only in a later reviewed schema.
    need(len(txt.split()) <= 10 and len(txt.encode("utf-8")) <= 255
         and any(c.isalnum() for c in txt)
         and all(c.isalnum() or unicodedata.category(c).startswith("M")
                 or c in " -'" for c in txt)
         and value["match_type"] in ("EXACT", "PHRASE"),
         "SEARCH_CANDIDATE_KEYWORD_UNSUPPORTED")
    return {"text": txt, "matchType": value["match_type"]}


def constants(values, maximum):
    f.arr(values, maximum)
    need(bool(values), "SEARCH_CANDIDATE_TARGETING_REQUIRED")
    result = [f.token(v, r"[1-9][0-9]{0,11}") for v in values]
    need(len(set(result)) == len(result), "SEARCH_CANDIDATE_DUPLICATE_TARGET")
    return result


def same_origin_url(value, mapping):
    # No calls or redirects. Verify the actual landing page separately.
    f.text(value, 2048)
    p = valid_http_url(value)
    expected = mapping.get("public_origin")
    valid_field("public_origin", expected)
    need(p.scheme == "https" and "https://" + p.netloc == expected
         and p.port is None and not p.query and not p.fragment
         and "?" not in value and "#" not in value,
         "SEARCH_CANDIDATE_LANDING_SCOPE")
    return value


def baseline_check(cfg, client, baseline, action, *, allowed_channels=("SEARCH",)):
    f.exact(baseline, BASELINE_FIELDS)
    need(type(baseline["schema_version"]) is int and baseline["schema_version"] == 1
         and baseline["environment"] == "TEST" and cfg.get("live_reads_enabled") is False,
         "SEARCH_CANDIDATE_TEST_ONLY")
    mapping = f.mapping(cfg, client)
    customer = f.target(cfg, client, "ads_customer_id")
    login = mapping.get("ads_login_customer_id")
    if login is not None:
        valid_field("ads_login_customer_id", login)
    need(baseline["customer_id"] == customer and baseline["login_customer_id"] == login,
         "SEARCH_CANDIDATE_ACCOUNT_MISMATCH")
    f.token(baseline["currency"], r"[A-Z]{3}")
    daily = f.integer(baseline["max_daily_budget_micros"], MAX_MICROS)
    monthly = f.integer(baseline["max_monthly_budget_micros"], MAX_MICROS * 100)
    budget = f.exact(baseline["budget"], BUDGET_FIELDS)
    resource_id(budget["resource_name"], customer, "campaignBudgets")
    amount = f.integer(budget["amount_micros"], MAX_MICROS)
    need(0 < amount <= daily and 304 * daily <= 10 * monthly, "SEARCH_CANDIDATE_BUDGET_LIMIT")
    # Local constraints, not actual account/spend evidence or a hard daily cap.
    need(budget["period"] == "DAILY" and budget["status"] == "ENABLED"
         and budget["type"] == "STANDARD" and budget["explicitly_shared"] is False
         and budget["aligned_bidding_strategy_id"] is None,
         "SEARCH_CANDIDATE_BUDGET_UNSUPPORTED")
    references = f.integer(budget["reference_count"], 100000)
    if action == "CREATE_PAUSED_SEARCH":
        need(references == 0 and baseline["campaign"] is None,
             "SEARCH_CANDIDATE_BUDGET_IN_USE_OR_CAMPAIGN_EXISTS")
    else:
        need(references == 1, "SEARCH_CANDIDATE_BUDGET_DEPENDENCIES")
        campaign = f.exact(baseline["campaign"], CAMPAIGN_FIELDS)
        resource_id(campaign["resource_name"], customer, "campaigns")
        local_text(campaign["name"], 128)
        need(campaign["channel"] in allowed_channels and campaign["nonpolitical"] is True
             and campaign["budget_resource"] == budget["resource_name"]
             and campaign["status"] in ("PAUSED", "ENABLED"),
             "SEARCH_CANDIDATE_CAMPAIGN_MISMATCH")
    return mapping, customer, login, amount


def create_operation(resource, body):
    return {resource + "Operation": {"create": body}}


def bundle(cfg, client, params, baseline, mapping, customer, amount):
    f.exact(params, ("action", "name", "nonpolitical", "geo_ids", "language_ids",
                     "negative_keywords", "ad_groups"))
    need(params["nonpolitical"] is True, "SEARCH_CANDIDATE_NONPOLITICAL_REQUIRED")
    name = local_text(params["name"], 128)
    geos = constants(params["geo_ids"], 20)
    # Current Search API rejects manual language criteria. Do not silently
    # ignore an explicitly requested target. The legacy field must be empty.
    need(type(params["language_ids"]) is list and not params["language_ids"],
         "SEARCH_CANDIDATE_MANUAL_LANGUAGE_UNSUPPORTED")
    languages = []
    budget_id = baseline["budget"]["resource_name"].split("/")[-1]
    # Preserve the existing paused Search planner's fixed network/strategy fields.
    base = f.paused_plan(cfg, client, budget_id, name, True)
    campaign = dict(base["request_body"]["operations"][0]["create"])
    parent = f"customers/{customer}/campaigns/-1"
    campaign["resourceName"] = parent
    campaign["geoTargetTypeSetting"] = {"positiveGeoTargetType": "PRESENCE",
                                        "negativeGeoTargetType": "PRESENCE"}
    operations = [create_operation("campaign", campaign)]
    groups = f.arr(params["ad_groups"], 5)
    need(bool(groups), "SEARCH_CANDIDATE_GROUP_REQUIRED")
    group_ops, criterion_ops, ad_ops = [], [], []
    group_names, positive = set(), set()
    for i, group in enumerate(groups, 2):
        f.exact(group, ("name", "cpc_bid_micros", "keywords", "headlines",
                        "descriptions", "final_url"))
        group_name = local_text(group["name"], 128)
        normalized = identity(group_name)
        need(normalized not in group_names, "SEARCH_CANDIDATE_DUPLICATE_GROUP")
        group_names.add(normalized)
        bid = f.integer(group["cpc_bid_micros"], MAX_MICROS)
        need(0 < bid <= amount, "SEARCH_CANDIDATE_BID_LIMIT")
        group_resource = f"customers/{customer}/adGroups/-{i}"
        group_ops.append(create_operation("adGroup", {
            "resourceName": group_resource, "campaign": parent, "name": group_name,
            "status": "PAUSED", "type": "SEARCH_STANDARD", "cpcBidMicros": str(bid),
        }))
        keywords = f.arr(group["keywords"], 25)
        need(bool(keywords), "SEARCH_CANDIDATE_KEYWORD_REQUIRED")
        for value in keywords:
            kw = keyword(value)
            key = (identity(kw["text"]), kw["matchType"])
            need(key not in positive, "SEARCH_CANDIDATE_DUPLICATE_KEYWORD")
            positive.add(key)
            criterion_ops.append(create_operation("adGroupCriterion", {
                "adGroup": group_resource, "status": "PAUSED", "keyword": kw,
            }))
        headlines = unique_texts(group["headlines"], 3, 15, 30)
        descriptions = unique_texts(group["descriptions"], 2, 4, 90)
        ad_ops.append(create_operation("adGroupAd", {
            "adGroup": group_resource, "status": "PAUSED",
            "ad": {"finalUrls": [same_origin_url(group["final_url"], mapping)],
                   "responsiveSearchAd": {
                       "headlines": [{"text": text} for text in headlines],
                       "descriptions": [{"text": text} for text in descriptions],
                   }},
        }))
    campaign_criteria = []
    for geo in geos:
        campaign_criteria.append(create_operation("campaignCriterion", {
            "campaign": parent, "location": {"geoTargetConstant": "geoTargetConstants/" + geo},
        }))
    negatives = f.arr(params["negative_keywords"], 25)
    seen_negative, positive_text = set(), {key[0] for key in positive}
    for value in negatives:
        kw = keyword(value)
        normalized = identity(kw["text"])
        key = (normalized, kw["matchType"])
        need(key not in seen_negative and normalized not in positive_text,
             "SEARCH_CANDIDATE_NEGATIVE_CONFLICT")
        seen_negative.add(key)
        campaign_criteria.append(create_operation("campaignCriterion", {
            "campaign": parent, "negative": True, "keyword": kw,
        }))
    operations += group_ops + criterion_ops + ad_ops + campaign_criteria
    need(len(operations) <= 200, "SEARCH_CANDIDATE_OPERATION_LIMIT")
    return ("googleAds:mutate",
            {"mutateOperations": operations, "partialFailure": False, "validateOnly": True},
            {"campaigns": 1, "ad_groups": len(group_ops), "positive_keywords": len(criterion_ops),
             "responsive_search_ads": len(ad_ops), "geo_targets": len(geos),
             "languages": len(languages), "negative_keywords": len(negatives),
             "operations": len(operations)})


def lifecycle(params, baseline):
    action = params["action"]
    fields = ("action", "name") if action == "RENAME_PAUSED" else ("action",)
    f.exact(params, fields)
    campaign = baseline["campaign"]
    resource = campaign["resource_name"]
    current = campaign["status"]
    if action == "REMOVE_PAUSED_REVIEW":
        need(current == "PAUSED", "SEARCH_CANDIDATE_PAUSE_BEFORE_REMOVE")
        operation = {"remove": resource}
    elif action == "RENAME_PAUSED":
        name = local_text(params["name"], 128)
        need(current == "PAUSED" and name != campaign["name"],
             "SEARCH_CANDIDATE_RENAME_STATE")
        operation = {"update": {"resourceName": resource, "name": name}, "updateMask": "name"}
    else:
        desired, required = ("PAUSED", "ENABLED") if action == "PAUSE" else ("ENABLED", "PAUSED")
        need(current == required, "SEARCH_CANDIDATE_STATE_OR_NOOP")
        operation = {"update": {"resourceName": resource, "status": desired}, "updateMask": "status"}
    return ("campaigns:mutate",
            {"operations": [operation], "partialFailure": False, "validateOnly": True},
            {"operations": 1})


def build(cfg, client, params, baseline):
    """Internal preview request; neither endpoint is added to a transport."""
    f.obj(params)
    action = params.get("action")
    need(type(action) is str and action in ACTIONS, "SEARCH_CANDIDATE_ACTION")
    mapping, customer, login, amount = baseline_check(cfg, client, baseline, action)
    if action == "CREATE_PAUSED_SEARCH":
        suffix, body, counts = bundle(cfg, client, params, baseline, mapping, customer, amount)
    else:
        suffix, body, counts = lifecycle(params, baseline)
    plan = RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/{suffix}",
                       body, login_customer_id=login)
    return plan, counts


def review(cfg, client, params, baseline):
    """Redacted receipt binds exact baseline, config and request; not approval."""
    plan, counts = build(cfg, client, params, baseline)
    action = params["action"]
    risks = {
        "CREATE_PAUSED_SEARCH": "PAUSED_TREE_EXISTING_BUDGET_ONLY",
        "RENAME_PAUSED": "RENAME_MAY_SYNC_NONSHARED_BUDGET_NAME",
        "PAUSE": "PAUSE_PROPAGATION_AND_BUDGET_STATUS_UNVERIFIED",
        "ENABLE_REVIEW": "POTENTIAL_SERVING_AND_SPEND_SEPARATE_PUBLICATION_APPROVAL",
        "REMOVE_PAUSED_REVIEW": "IRREVERSIBLE_REMOVAL_INCLUDING_NONSHARED_BUDGET",
    }
    receipt = {"schema_version": 1, "action": action, "config_sha256": sha(cfg),
               "baseline_sha256": sha(baseline), "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "counts": counts,
            "status": "OFFLINE_SEARCH_CANDIDATE_REVIEW", "risk": risks[action],
            "request_body_exported": False, "test_account_identity": "OWNER_DECLARED_UNVERIFIED",
            "baseline_authenticity": "UNVERIFIED", "provider_validation": "NOT_RUN",
            "signed_owner_approval": "NOT_RUN", "durable_replay_check": "NOT_RUN",
            "provider_readback": "NOT_RUN", "budget_enforcement": "NOT_RUN",
            "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("config", "client", "parameters", "baseline"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    try:
        _, cfg = load_config(args.config)
        params, _ = f.load_json(args.parameters)
        baseline, _ = f.load_json(args.baseline)
        result = review(cfg, args.client, params, baseline)
    except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError):
        # No parameters, paths, identifiers or credentials in error output.
        print(json.dumps({"status": "BLOCKED_INVALID_SEARCH_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
