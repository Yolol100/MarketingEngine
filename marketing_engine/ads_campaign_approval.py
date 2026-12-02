"""Shared synthetic approval entry point for the supported campaign builders.

The external approval v1.0 envelope remains authoritative. Only exact
CREATE_PAUSED proposals and bounded parent PAUSE/ACTIVATE intents are
supported. Search keeps its existing payload and lifecycle contract. No signer, Google
credentials, provider transport, production approval or automatic retry.
"""
from . import (
    ads_app_pmax_candidate as app_pmax,
    ads_campaign_lifecycle as lifecycle,
    ads_retail_candidate as retail,
    ads_search_approval as search_approval,
    ads_visual_candidate as visual,
    approval_bridge as approval,
    final_routes as f,
    replay_guard,
)
from .core import Blocked, sha

# Do not accept a module name, arbitrary method, URL, request body or callback
# from the caller. Dispatch is a fixed reviewed code path.
NEW_TYPES = (
    "STANDARD_SHOPPING", "RETAIL_PMAX_FEED_ONLY", "STANDARD_DISPLAY",
    "DEMAND_GEN_DISCOVER_IMAGE", "APP_INSTALL", "STANDARD_PMAX",
)
TYPE_CHANNEL = {
    "STANDARD_SHOPPING": "SHOPPING", "RETAIL_PMAX_FEED_ONLY": "PERFORMANCE_MAX",
    "STANDARD_DISPLAY": "DISPLAY", "DEMAND_GEN_DISCOVER_IMAGE": "DEMAND_GEN",
    "APP_INSTALL": "MULTI_CHANNEL", "STANDARD_PMAX": "PERFORMANCE_MAX",
}
ALLOWED_CREATE_OPERATIONS = {
    "STANDARD_SHOPPING": {"campaignOperation", "campaignCriterionOperation",
                          "adGroupOperation", "adGroupAdOperation", "adGroupCriterionOperation"},
    "RETAIL_PMAX_FEED_ONLY": {"campaignOperation", "campaignCriterionOperation",
                             "assetGroupOperation", "assetGroupListingGroupFilterOperation"},
    "STANDARD_DISPLAY": {"campaignOperation", "campaignCriterionOperation",
                         "adGroupOperation", "adGroupCriterionOperation", "adGroupAdOperation"},
    "DEMAND_GEN_DISCOVER_IMAGE": {"campaignOperation", "adGroupOperation",
                                  "adGroupCriterionOperation", "adGroupAdOperation"},
    "APP_INSTALL": {"campaignOperation", "campaignCriterionOperation",
                    "adGroupOperation", "adGroupAdOperation"},
    "STANDARD_PMAX": {"campaignOperation", "campaignCriterionOperation",
                      "campaignAssetOperation", "assetOperation", "assetGroupOperation",
                      "assetGroupAssetOperation"},
}


def _assert_paused_create(plan, kind, baseline):
    """Defense in depth over a fresh builder output, not API schema validation."""
    expected = f"https://googleads.googleapis.com/v26/customers/{plan.target}/googleAds:mutate"
    if plan.provider != "ads" or plan.method != "POST" or plan.url != expected:
        raise Blocked("CAMPAIGN_APPROVAL_ENDPOINT")
    f.exact(plan.body, ("mutateOperations", "partialFailure", "validateOnly"))
    if plan.body["validateOnly"] is not True or plan.body["partialFailure"] is not False:
        raise Blocked("CAMPAIGN_APPROVAL_VALIDATION_ONLY")
    operations = f.arr(plan.body["mutateOperations"], 200)
    campaigns = []
    for operation in operations:
        f.obj(operation)
        if len(operation) != 1 or not set(operation) <= ALLOWED_CREATE_OPERATIONS[kind]:
            raise Blocked("CAMPAIGN_APPROVAL_OPERATION")
        resource_type, mutation = next(iter(operation.items()))
        f.exact(mutation, ("create",))
        body = f.obj(mutation["create"])
        if resource_type == "campaignOperation":
            campaigns.append(body)
        if resource_type in ("adGroupOperation", "assetGroupOperation"):
            if body.get("status") != "PAUSED":
                raise Blocked("CAMPAIGN_APPROVAL_CHILD_NOT_PAUSED")
        if resource_type == "adGroupAdOperation":
            expected_ad = "ENABLED" if kind == "APP_INSTALL" else "PAUSED"
            if body.get("status") != expected_ad:
                raise Blocked("CAMPAIGN_APPROVAL_AD_STATUS")
    if len(campaigns) != 1:
        raise Blocked("CAMPAIGN_APPROVAL_SINGLE_CAMPAIGN")
    c = campaigns[0]
    if (c.get("status") != "PAUSED"
            or c.get("advertisingChannelType") != TYPE_CHANNEL[kind]
            or c.get("campaignBudget") != baseline["budget"]["resource_name"]
            or c.get("resourceName") != f"customers/{plan.target}/campaigns/-1"):
        raise Blocked("CAMPAIGN_APPROVAL_SCOPE")


def payload(cfg, client, params, baseline, *, merchant=None):
    """Private exact hypothetical mutation for synthetic signing verification.

    This function does not grant authority. In particular, the separately
    declared asset rights, app identity, feed, conversion goals, targeting,
    baseline and environment are not authenticated by reconstructing them.
    """
    f.obj(params)
    # Preserve the exact Search signature domain and payload shape; never
    # promote its rename/remove proposals to a different approval action.
    if "action" in params:
        if merchant is not None:
            raise Blocked("CAMPAIGN_APPROVAL_UNEXPECTED_MERCHANT")
        action = params['action']
        if type(action) is str and action in lifecycle.ACTIONS:
            return lifecycle.payload(cfg, client, params, baseline)
        return search_approval.payload(cfg, client, params, baseline)
    kind = params.get("campaign_type")
    if type(kind) is not str or kind not in NEW_TYPES:
        raise Blocked("CAMPAIGN_APPROVAL_UNSUPPORTED_TYPE")
    if kind in retail.TYPES:
        if merchant is None:
            raise Blocked("CAMPAIGN_APPROVAL_MERCHANT_REQUIRED")
        plan, _ = retail.build(cfg, client, params, baseline, merchant)
    else:
        if merchant is not None:
            raise Blocked("CAMPAIGN_APPROVAL_UNEXPECTED_MERCHANT")
        if kind in visual.TYPES:
            plan, _ = visual.build(cfg, client, params, baseline)
        else:
            plan, _ = app_pmax.build(cfg, client, params, baseline)
    _assert_paused_create(plan, kind, baseline)
    # Exact authoritative envelope budget maxima; planning candidates may
    # have a broader ceiling. No silent cast, clamp or scope expansion.
    f.integer(baseline["max_daily_budget_micros"], 10**15)
    f.integer(baseline["max_monthly_budget_micros"], 10**15)
    amount = f.integer(baseline["budget"]["amount_micros"], 10**14)
    return {
        "ads_customer_id": plan.target, "action_type": "CREATE_PAUSED",
        "target_resource_id": baseline["budget"]["resource_name"],
        "amount_micros": amount,
        "max_daily_budget_micros": baseline["max_daily_budget_micros"],
        "max_monthly_budget_micros": baseline["max_monthly_budget_micros"],
        "currency": baseline["currency"], "operation_environment": "TEST",
        "intent_kind": "CAMPAIGN_BUNDLE_V1",
        "campaign_type": kind, "client": client,
        "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
        # Bind declarations even where they do not appear in provider JSON.
        "parameters_sha256": sha(params),
        "merchant_declaration_sha256": sha(merchant) if merchant is not None else None,
        "validate_only_plan_sha256": plan.digest,
        "request": {"method": plan.method, "url": plan.url,
                    "login_customer_id": plan.login_customer_id,
                    "body": dict(plan.body, validateOnly=False)},
    }


def review(cfg, client, params, baseline, envelope, *, merchant=None, **trust):
    p = payload(cfg, client, params, baseline, merchant=merchant)
    digest = approval._verify_bound_payload(p, envelope, **trust)
    return {
        "status": "OFFLINE_CAMPAIGN_SIGNED_INTENT_CHECK_ONLY",
        "action_type": p["action_type"], "payload_sha256": digest,
        "signature_and_context_valid": True,
        "external_identity_verified": False, "baseline_authenticity": "UNVERIFIED",
        "provider_validation_done": False, "provider_readback": "NOT_RUN",
        "requires_durable_replay_check": True, "mutation_execution": "NOT_RUN",
        "live_read_allowed": False, "live_write_allowed": False, "production": "BLOCKED",
    }


def reserve_fixture(path, identity, cfg, client, params, baseline, envelope,
                    *, merchant=None, **trust):
    """Existing synthetic ledger; an approval or nonce cannot be reused."""
    result = review(cfg, client, params, baseline, envelope, merchant=merchant, **trust)
    replay_guard.reserve(path, identity, envelope["approval_id"], envelope["nonce"],
                         result["payload_sha256"])
    return {**result, "status": "OFFLINE_CAMPAIGN_SIGNED_FIXTURE_RESERVED",
            "replay_reservation": "OFFLINE_RECORDED"}
