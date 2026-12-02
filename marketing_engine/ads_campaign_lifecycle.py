"""Parent campaign lifecycle plans for supported Google Ads v26 variants.

Fixed, TEST-only, offline plans. Source declarations are not authenticated.
Never issue signatures, send requests, change a budget, or execute a mutation.
Rename and remove remain proposals because v1.0 has no approval actions for them.
"""
import argparse
import json

from . import ads_search_candidate as search, final_routes as f
from .core import Blocked, RequestPlan, load_config, sha

OPERATION = "ads.parent_campaign_lifecycle_candidate"
CHANNELS = {
    "SEARCH": "SEARCH", "STANDARD_SHOPPING": "SHOPPING",
    "RETAIL_PMAX_FEED_ONLY": "PERFORMANCE_MAX", "STANDARD_PMAX": "PERFORMANCE_MAX",
    "STANDARD_DISPLAY": "DISPLAY", "DEMAND_GEN_DISCOVER_IMAGE": "DEMAND_GEN",
    "APP_INSTALL": "MULTI_CHANNEL",
}
ACTIONS = {
    "CAMPAIGN_PAUSE": "PAUSE",
    "CAMPAIGN_RESUME_REVIEW": "ENABLE_REVIEW",
    "CAMPAIGN_RENAME_REVIEW": "RENAME_PAUSED",
    "CAMPAIGN_REMOVE_REVIEW": "REMOVE_PAUSED_REVIEW",
}
APPROVAL_ACTIONS = {"CAMPAIGN_PAUSE": "PAUSE", "CAMPAIGN_RESUME_REVIEW": "ACTIVATE"}
COMMON_FIELDS = ("action", "campaign_type", "observation")
OBSERVATION_FIELDS = ("observed_campaign_type", "experiment_type",
                      "has_active_experiment", "dependent_campaign_count",
                      "snapshot_sha256")
READINESS_FLAGS = ("policy_reviewed", "conversion_configuration_reviewed",
                   "destination_reviewed", "targeting_reviewed",
                   "budget_and_schedule_reviewed")


def evidence(value):
    f.token(value, r"[a-f0-9]{64}")
    search.need(value != "0" * 64, "LIFECYCLE_EMPTY_EVIDENCE")
    return value


def build(cfg, client, params, baseline):
    f.obj(params)
    action, kind = params.get("action"), params.get("campaign_type")
    search.need(type(action) is str and action in ACTIONS
                and type(kind) is str and kind in CHANNELS,
                "LIFECYCLE_UNSUPPORTED_ACTION_OR_VARIANT")
    extras = {
        "CAMPAIGN_PAUSE": (),
        "CAMPAIGN_RESUME_REVIEW": ("readiness",),
        "CAMPAIGN_RENAME_REVIEW": ("name", "budget_name_sync_acknowledged"),
        "CAMPAIGN_REMOVE_REVIEW": ("impact",),
    }
    f.exact(params, COMMON_FIELDS + extras[action])
    observation = f.exact(params["observation"], OBSERVATION_FIELDS)
    search.need(observation["observed_campaign_type"] == kind
                and observation["experiment_type"] == "BASE"
                and observation["has_active_experiment"] is False
                and f.integer(observation["dependent_campaign_count"]) == 0,
                "LIFECYCLE_EXPERIMENT_OR_DEPENDENCY_SCOPE")
    evidence(observation["snapshot_sha256"])
    internal_action = ACTIONS[action]
    _, customer, login, amount = search.baseline_check(
        cfg, client, baseline, internal_action, allowed_channels=(CHANNELS[kind],))
    campaign = baseline["campaign"]
    budget = baseline["budget"]
    for resource in (campaign["resource_name"], budget["resource_name"]):
        search.need(int(resource.rsplit("/", 1)[1]) <= 2**63 - 1,
                    "LIFECYCLE_RESOURCE_ID_RANGE")
    simple = {"action": internal_action}
    if action == "CAMPAIGN_RENAME_REVIEW":
        search.need(params["budget_name_sync_acknowledged"] is True,
                    "LIFECYCLE_RENAME_BUDGET_ACK_REQUIRED")
        simple["name"] = params["name"]
    elif action == "CAMPAIGN_RESUME_REVIEW":
        r = f.exact(params["readiness"], READINESS_FLAGS + (
            "enabled_child_groups", "eligible_creatives", "qa_manifest_sha256"))
        search.need(all(r[key] is True for key in READINESS_FLAGS)
                    and f.integer(r["enabled_child_groups"], 10000) > 0
                    and f.integer(r["eligible_creatives"], 100000) > 0,
                    "LIFECYCLE_LAUNCH_READINESS_REQUIRED")
        evidence(r["qa_manifest_sha256"])
    elif action == "CAMPAIGN_REMOVE_REVIEW":
        impact = f.exact(params["impact"], (
            "dependencies_reviewed", "nonshared_budget_removal_acknowledged",
            "irreversible_removal_acknowledged", "backup_manifest_sha256"))
        search.need(all(impact[k] is True for k in (
            "dependencies_reviewed", "nonshared_budget_removal_acknowledged",
            "irreversible_removal_acknowledged")), "LIFECYCLE_REMOVAL_IMPACT_REQUIRED")
        evidence(impact["backup_manifest_sha256"])
    # Reuse the previously tested narrow one-operation construction. The
    # campaign channel is checked above; only the parent resource is modified.
    suffix, body, counts = search.lifecycle(simple, baseline)
    plan = RequestPlan(OPERATION, "ads", client, customer, "POST",
                       f"https://googleads.googleapis.com/v26/customers/{customer}/{suffix}",
                       body, login_customer_id=login)
    return plan, counts


def review(cfg, client, params, baseline):
    plan, counts = build(cfg, client, params, baseline)
    action = params["action"]
    risks = {
        "CAMPAIGN_PAUSE": "STATUS_PROPAGATION_UNVERIFIED",
        "CAMPAIGN_RESUME_REVIEW": "MAY_START_SERVING_AND_SPEND",
        "CAMPAIGN_RENAME_REVIEW": "NONSHARED_BUDGET_NAME_SYNC",
        "CAMPAIGN_REMOVE_REVIEW": "IRREVERSIBLE_CAMPAIGN_AND_NONSHARED_BUDGET_REMOVAL",
    }
    receipt = {"schema_version": 1, "action": action, "campaign_type": params["campaign_type"],
               "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
               "declarations_sha256": sha(params), "validate_only_plan_sha256": plan.digest}
    return {**receipt, "review_sha256": sha(receipt), "counts": counts,
            "status": "OFFLINE_CAMPAIGN_LIFECYCLE_REVIEW",
            "risk": risks[action], "v1_approval_action": APPROVAL_ACTIONS.get(action),
            "observation_and_qa_authenticity": "UNVERIFIED",
            "budget_enforcement": "NOT_RUN", "provider_validation": "NOT_RUN",
            "signed_owner_approval": "NOT_RUN", "provider_readback": "NOT_RUN",
            "request_body_exported": False, "mutation_execution": "NOT_RUN",
            "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}


def payload(cfg, client, params, baseline):
    """Private reconstructed intent for the existing v1.0 signature verifier."""
    plan, _ = build(cfg, client, params, baseline)
    action = APPROVAL_ACTIONS.get(params["action"])
    if action is None:
        raise Blocked("LIFECYCLE_ACTION_NOT_IN_V1_APPROVAL_CONTRACT")
    f.integer(baseline["max_daily_budget_micros"], 10**15)
    f.integer(baseline["max_monthly_budget_micros"], 10**15)
    return {
        "ads_customer_id": plan.target, "action_type": action,
        "target_resource_id": baseline["campaign"]["resource_name"],
        "amount_micros": baseline["budget"]["amount_micros"],
        "max_daily_budget_micros": baseline["max_daily_budget_micros"],
        "max_monthly_budget_micros": baseline["max_monthly_budget_micros"],
        "currency": baseline["currency"], "operation_environment": "TEST",
        "intent_kind": "PARENT_CAMPAIGN_LIFECYCLE_V1",
        "campaign_type": params["campaign_type"], "client": client,
        "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
        "parameters_sha256": sha(params), "validate_only_plan_sha256": plan.digest,
        "request": {"method": plan.method, "url": plan.url,
                    "login_customer_id": plan.login_customer_id,
                    "body": dict(plan.body, validateOnly=False)},
    }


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
        print(json.dumps({"status": "BLOCKED_INVALID_CAMPAIGN_LIFECYCLE_CANDIDATE",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
