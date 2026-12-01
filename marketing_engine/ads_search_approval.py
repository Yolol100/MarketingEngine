"""Synthetic Search approval bridge using the existing v1.0 contract.

No signer, real credential lookup, external identity verification or transport.
Only reconstructed TEST requests are accepted. In particular, RENAME and REMOVE
are not actions in the authoritative v1.0 approval schema and remain blocked.
"""
from . import approval_bridge as a, ads_search_candidate as search, replay_guard
from .core import Blocked, sha

ACTIONS = {"CREATE_PAUSED_SEARCH": "CREATE_PAUSED", "PAUSE": "PAUSE",
           "ENABLE_REVIEW": "ACTIVATE"}


def payload(cfg, client, params, baseline):
    plan, _ = search.build(cfg, client, params, baseline)
    action = ACTIONS.get(params["action"])
    if action is None:
        raise Blocked("SEARCH_APPROVAL_ACTION_NOT_IN_V1_CONTRACT")
    # The authoritative approval envelope caps both budget limits at 10^15
    # micros; a broader planning limit must never widen signed acceptance.
    if baseline["max_monthly_budget_micros"] > 10**15:
        raise Blocked("SEARCH_APPROVAL_BUDGET_SCHEMA_LIMIT")
    # All metadata is reconstructed from the same validated baseline used to
    # build the request. An independently authenticated baseline is still
    # necessary before any actual provider mutation.
    target = (baseline["budget"]["resource_name"] if action == "CREATE_PAUSED"
              else baseline["campaign"]["resource_name"])
    return {
        "ads_customer_id": plan.target, "action_type": action,
        "target_resource_id": target,
        "amount_micros": baseline["budget"]["amount_micros"],
        "max_daily_budget_micros": baseline["max_daily_budget_micros"],
        "max_monthly_budget_micros": baseline["max_monthly_budget_micros"],
        "currency": baseline["currency"], "operation_environment": "TEST",
        "intent_kind": "SEARCH_BUNDLE_LIFECYCLE_V1",
        "client": client, "config_sha256": sha(cfg), "baseline_sha256": sha(baseline),
        "validate_only_plan_sha256": plan.digest,
        # Bind the hypothetical exact mutation, not merely its validation
        # body. Never pass this object to a transport or print it.
        "request": {"method": plan.method, "url": plan.url,
                    "login_customer_id": plan.login_customer_id,
                    "body": dict(plan.body, validateOnly=False)},
    }


def review(cfg, client, params, baseline, approval, **trust):
    p = payload(cfg, client, params, baseline)
    digest = a._verify_bound_payload(p, approval, **trust)
    return {
        "status": "OFFLINE_SEARCH_SIGNED_INTENT_CHECK_ONLY",
        "action_type": p["action_type"], "payload_sha256": digest,
        "signature_and_context_valid": True,
        "external_identity_verified": False, "baseline_authenticity": "UNVERIFIED",
        "provider_validation_done": False, "provider_readback": "NOT_RUN",
        "requires_durable_replay_check": True, "mutation_execution": "NOT_RUN",
        "live_read_allowed": False, "live_write_allowed": False,
        "production": "BLOCKED",
    }


def reserve_fixture(path, identity, cfg, client, params, baseline, approval, **trust):
    """Consume an irrevocable synthetic reservation after signature verification."""
    result = review(cfg, client, params, baseline, approval, **trust)
    replay_guard.reserve(path, identity, approval["approval_id"], approval["nonce"],
                         result["payload_sha256"])
    return {**result, "status": "OFFLINE_SEARCH_SIGNED_FIXTURE_RESERVED",
            "replay_reservation": "OFFLINE_RECORDED"}
