"""Deterministic offline Ads optimization review; no provider or scheduler.

Consumes bounded, owner-declared campaign aggregates and explicit thresholds.
No account access, arbitrary code, provider requests, signed approvals,
recommendation application, mutations or budget changes. Dates, conversion
lag, tracking, metric comparability and provenance are declarations, not proof.
"""
import argparse
import json
import re
from datetime import date

from . import ads_campaign_lifecycle as life, ads_search_candidate as search
from . import ads_search_edit_candidate as edit, final_routes as f
from .core import Blocked, load_config, sha

SCALE = 1000000
MAX = 10**18
REPORT_FIELDS = ("customer_id", "campaign", "currency", "campaign_type", "account_timezone",
                 "as_of_date", "snapshot_date", "metric_basis", "scope_sha256",
                 "current", "previous", "quality", "recommendation_types")
PERIOD_FIELDS = ("start", "end", "impressions", "clicks", "cost_micros",
                 "conversions_millionths", "conversion_value_micros")
QUALITY_FIELDS = ("complete", "comparable", "conversion_lag_reviewed",
                  "tracking_status", "value_measurement_reviewed",
                  "same_goal_and_attribution", "learning_or_recent_changes",
                  "policy_issue_count", "limited_by_budget")
POLICY_FIELDS = ("minimum_days", "conversion_lag_days", "minimum_spend_micros",
                 "minimum_clicks", "minimum_impressions", "minimum_conversions_millionths",
                 "target_cpa_micros", "target_roas_bps", "search_min_ctr_bps",
                 "decline_bps")
BUDGET_RECOMMENDATIONS = frozenset((
    "CAMPAIGN_BUDGET", "MOVE_UNUSED_BUDGET", "FORECASTING_CAMPAIGN_BUDGET",
    "MARGINAL_ROI_CAMPAIGN_BUDGET"))
BID_RECOMMENDATIONS = frozenset((
    "TARGET_CPA_OPT_IN", "MAXIMIZE_CONVERSIONS_OPT_IN", "MAXIMIZE_CONVERSION_VALUE_OPT_IN",
    "TARGET_ROAS_OPT_IN", "MAXIMIZE_CLICKS_OPT_IN", "RAISE_TARGET_CPA",
    "LOWER_TARGET_ROAS", "SET_TARGET_CPA", "SET_TARGET_ROAS", "ENHANCED_CPC_OPT_IN"))
TARGET_RECOMMENDATIONS = frozenset((
    "KEYWORD", "KEYWORD_MATCH_TYPE", "USE_BROAD_MATCH_KEYWORD", "SEARCH_PARTNERS_OPT_IN"))
CREATIVE_RECOMMENDATIONS = frozenset((
    "TEXT_AD", "RESPONSIVE_SEARCH_AD", "RESPONSIVE_SEARCH_AD_ASSET",
    "RESPONSIVE_SEARCH_AD_IMPROVE_AD_STRENGTH", "IMPROVE_PERFORMANCE_MAX_AD_STRENGTH",
    "SITELINK_ASSET", "CALLOUT_ASSET", "CALL_ASSET", "LEAD_FORM_ASSET"))


def day(value):
    f.token(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise Blocked("OPTIMIZATION_DATE") from exc


def positive(value, maximum):
    value = f.integer(value, maximum)
    search.need(value > 0, "OPTIMIZATION_POSITIVE_THRESHOLD")
    return value


def validate_policy(policy):
    f.exact(policy, POLICY_FIELDS)
    search.need(7 <= f.integer(policy["minimum_days"], 31)
                and 2 <= f.integer(policy["conversion_lag_days"], 90),
                "OPTIMIZATION_PERIOD_POLICY")
    for key in ("minimum_spend_micros", "minimum_clicks", "minimum_impressions"):
        positive(policy[key], MAX)
    search.need(positive(policy["minimum_conversions_millionths"], MAX) >= SCALE,
                "OPTIMIZATION_MINIMUM_CONVERSIONS")
    for key, maximum in (("target_cpa_micros", MAX), ("target_roas_bps", 10000000),
                         ("search_min_ctr_bps", 10000)):
        if policy[key] is not None:
            positive(policy[key], maximum)
    search.need(0 < f.integer(policy["decline_bps"], 10000) < 10000,
                "OPTIMIZATION_DECLINE_POLICY")


def validate_period(row):
    f.exact(row, PERIOD_FIELDS)
    start, end = day(row["start"]), day(row["end"])
    length = (end - start).days + 1
    search.need(1 <= length <= 31, "OPTIMIZATION_PERIOD_LENGTH")
    for key in PERIOD_FIELDS[2:]:
        # Missing conversion value is not zero. Other metrics are required.
        if key == "conversion_value_micros" and row[key] is None:
            continue
        f.integer(row[key], MAX)
    return start, end, length


def validate_quality(row):
    f.exact(row, QUALITY_FIELDS)
    for key in QUALITY_FIELDS:
        if key not in ("tracking_status", "policy_issue_count"):
            search.need(type(row[key]) is bool, "OPTIMIZATION_QUALITY_FLAG")
    search.need(row["tracking_status"] in ("OK", "ISSUE", "UNKNOWN"),
                "OPTIMIZATION_TRACKING_STATUS")
    f.integer(row["policy_issue_count"], 100000)


def validate(cfg, client, report, policy):
    f.exact(report, REPORT_FIELDS)
    search.need(cfg.get("live_reads_enabled") is False, "OPTIMIZATION_OFFLINE_ONLY")
    customer = f.target(cfg, client, "ads_customer_id")
    edit.identifier(report["campaign"], customer, "campaigns")
    kind = report["campaign_type"]
    search.need(report["customer_id"] == customer and type(kind) is str
                and kind in life.CHANNELS, "OPTIMIZATION_ACCOUNT_SCOPE")
    f.token(report["currency"], r"[A-Z]{3}")
    f.token(report["account_timezone"], r"[A-Za-z0-9_+/-]{1,64}")
    search.need(report["metric_basis"] == "ADS_INTERACTION_DATE_PRIMARY_CONVERSIONS",
                "OPTIMIZATION_METRIC_BASIS")
    life.evidence(report["scope_sha256"])
    validate_policy(policy)
    validate_quality(report["quality"])
    if report["quality"]["value_measurement_reviewed"]:
        search.need(all(report[key]["conversion_value_micros"] is not None
                        for key in ("current", "previous")),
                    "OPTIMIZATION_CONVERSION_VALUE_MISSING")
    now, snap = day(report["as_of_date"]), day(report["snapshot_date"])
    start, end, days = validate_period(report["current"])
    prev_start, prev_end, prev_days = validate_period(report["previous"])
    search.need((start - prev_end).days == 1 and days == prev_days
                and prev_start < start and days >= policy["minimum_days"],
                "OPTIMIZATION_PERIOD_ALIGNMENT")
    search.need(0 <= (now - snap).days <= 1 and end <= snap,
                "OPTIMIZATION_SNAPSHOT_DATE")
    recs = f.arr(report["recommendation_types"], 100)
    for value in recs:
        f.token(value, r"[A-Z][A-Z0-9_]{0,127}")
    search.need(len(recs) == len(set(recs)), "OPTIMIZATION_DUPLICATE_RECOMMENDATION_TYPE")
    return (snap - end).days >= policy["conversion_lag_days"]


def evaluate(cfg, client, report, policy):
    mature = validate(cfg, client, report, policy)
    q, current, previous = report["quality"], report["current"], report["previous"]
    findings = []

    def add(code, priority, review):
        findings.append({"code": code, "priority": priority, "next_review": review,
                         "action": "REVIEW_ONLY"})

    if q["policy_issue_count"]:
        add("POLICY_ISSUES", "HIGH", "Inspect exact disapprovals and affected resources.")
    if q["tracking_status"] != "OK":
        add("TRACKING_UNCERTAIN", "HIGH", "Reconcile primary conversions and actual tracking before optimization.")
    comparable = (q["complete"] and q["comparable"] and q["same_goal_and_attribution"]
                  and q["conversion_lag_reviewed"] and mature)
    if not comparable:
        add("PERIOD_OR_DATA_QUALITY_UNCERTAIN", "HIGH",
            "Verify completeness, conversion delay, scope, goal settings and equal periods.")
    if q["learning_or_recent_changes"]:
        add("RECENT_CHANGE_OR_LEARNING", "MEDIUM",
            "Check change history and bidding learning before interpreting differences.")
    usable = comparable and q["tracking_status"] == "OK" and not q["learning_or_recent_changes"]
    enough = (current["cost_micros"] >= policy["minimum_spend_micros"]
              and current["clicks"] >= policy["minimum_clicks"])
    if usable:
        cost, conversions, value = (current["cost_micros"], current["conversions_millionths"],
                                    current["conversion_value_micros"])
        if enough and conversions == 0:
            add("SPEND_WITHOUT_PRIMARY_CONVERSIONS", "HIGH",
                "Inspect search terms, targeting, landing pages and tracking; do not automatically pause.")
        elif not enough or conversions < policy["minimum_conversions_millionths"]:
            add("INSUFFICIENT_PERFORMANCE_SAMPLE", "LOW",
                "Collect a larger comparable sample before bidding or budget changes.")
        else:
            target = policy["target_cpa_micros"]
            if target is not None and cost * SCALE > target * conversions:
                add("CPA_ABOVE_DECLARED_TARGET", "MEDIUM",
                    "Review cost per primary conversion, queries, device/placement segments and bidding.")
            target = policy["target_roas_bps"]
            if target is not None:
                if not q["value_measurement_reviewed"]:
                    add("CONVERSION_VALUE_UNVERIFIED", "HIGH",
                        "Verify value and currency consistency before using ROAS.")
                elif cost > 0 and value * 10000 < target * cost:
                    add("ROAS_BELOW_DECLARED_TARGET", "MEDIUM",
                        "Review conversion value, margin, attribution and product or campaign mix.")
            before = previous["conversions_millionths"]
            if (previous["cost_micros"] >= policy["minimum_spend_micros"]
                    and previous["clicks"] >= policy["minimum_clicks"]
                    and before >= policy["minimum_conversions_millionths"]
                    and conversions * 10000 < before * (10000 - policy["decline_bps"])):
                add("PRIMARY_CONVERSIONS_DECLINED", "MEDIUM",
                    "Compare spend, volume and change history; investigate without inferring causation.")
        if (report["campaign_type"] == "SEARCH" and policy["search_min_ctr_bps"] is not None
                and current["impressions"] >= policy["minimum_impressions"]
                and current["clicks"] * 10000 < current["impressions"] * policy["search_min_ctr_bps"]):
            add("SEARCH_CTR_BELOW_DECLARED_TARGET", "MEDIUM",
                "Review query relevance, ad copy and impression segments.")
    if q["limited_by_budget"]:
        add("DECLARED_BUDGET_LIMITATION", "MEDIUM",
            "Review profitability, actual spend and budgetholder limits; never automatically increase.")
    classifications = set()
    for rec in report["recommendation_types"]:
        if rec in BUDGET_RECOMMENDATIONS:
            classifications.add("GOOGLE_BUDGET_RECOMMENDATION_REVIEW")
        elif rec in BID_RECOMMENDATIONS:
            classifications.add("GOOGLE_BID_RECOMMENDATION_REVIEW")
        elif rec in TARGET_RECOMMENDATIONS:
            classifications.add("GOOGLE_TARGETING_RECOMMENDATION_REVIEW")
        elif rec in CREATIVE_RECOMMENDATIONS:
            classifications.add("GOOGLE_CREATIVE_RECOMMENDATION_REVIEW")
        else:
            classifications.add("GOOGLE_OTHER_RECOMMENDATION_REVIEW")
    for item in sorted(classifications):
        add(item, "LOW", "Fetch fresh exact recommendation and review impacts; no automatic application.")
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    findings.sort(key=lambda row: (order[row["priority"]], row["code"]))
    receipt = {"schema_version": 1, "config_sha256": sha(cfg), "report_sha256": sha(report),
               "policy_sha256": sha(policy)}
    return {**receipt, "review_sha256": sha(receipt),
            "status": "OFFLINE_OPTIMIZATION_REVIEW",
            "source_authenticity": "UNVERIFIED", "actual_data_quality_verified": False,
            "declared_performance_comparable": usable,
            "findings": findings, "findings_count": len(findings),
            "auto_apply": False, "provider_recommendation_applied": False,
            "budget_changed": False, "scheduler_verified": False,
            "provider_readback": "NOT_RUN", "mutation_execution": "NOT_RUN",
            "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("config", "client", "report", "policy"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args(argv)
    try:
        _, cfg = load_config(args.config)
        report, _ = f.load_json(args.report)
        policy, _ = f.load_json(args.policy)
        result = evaluate(cfg, args.client, report, policy)
    except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError):
        print(json.dumps({"status": "BLOCKED_INVALID_OPTIMIZATION_INPUT",
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
