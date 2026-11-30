"""Bounded configuration summaries. No names, IDs, event names or tag payloads returned."""
import re
from collections import Counter
from .core import Blocked, OPERATIONS, build_plan, validate_dates

NEW_OPERATIONS = ("ads.campaigns", "ads.conversion_actions", "ga4.key_events",
                  "ga4.ads_links", "gtm.live_version")
MAX_ROWS = 1001


def rows(data, key, max_rows=MAX_ROWS):
    values = data.get(key)
    if not isinstance(values, list) or len(values) > max_rows or any(not isinstance(x, dict) for x in values):
        raise Blocked("UNEXPECTED_RESPONSE")
    return values


def status_counts(items, allowed):
    counts = Counter()
    for item in items:
        raw = item.get("status")
        counts[raw if isinstance(raw, str) and raw in allowed else "UNKNOWN"] += 1
    return dict(sorted(counts.items()))


def distinct_resource_names(items, field, prefix, *, ads=False):
    seen = set()
    for item in items:
        value = item.get(field)
        if not isinstance(value, str):
            raise Blocked("UNEXPECTED_RESPONSE")
        if not value.startswith(prefix):
            raise Blocked("CROSS_ACCOUNT_REVIEW_REQUIRED" if ads else "TARGET_MISMATCH")
        suffix = value[len(prefix):]
        if not re.fullmatch(r"[0-9]{1,30}", suffix):
            raise Blocked("UNEXPECTED_RESPONSE")
        if value in seen:
            raise Blocked("DUPLICATE_RESOURCE")
        seen.add(value)


def summarize_inventory(plan, data):
    op = plan.operation
    if not isinstance(data, dict) or "error" in data:
        raise Blocked("UNEXPECTED_RESPONSE")
    if op in ("ads.campaigns", "ads.conversion_actions"):
        is_campaign = op == "ads.campaigns"
        key = "campaign" if is_campaign else "conversionAction"
        collection = "campaigns" if is_campaign else "conversionActions"
        if "results" not in data:
            return {"data_status":"PARTIAL_PAGE" if data.get("nextPageToken") else "UNCONFIRMED_EMPTY_RESPONSE","count":None}
        result_rows = rows(data, "results")
        items = [r.get(key) for r in result_rows]
        if any(not isinstance(x, dict) for x in items):
            raise Blocked("UNEXPECTED_RESPONSE")
        distinct_resource_names(items, "resourceName",
                                f"customers/{plan.target}/{collection}/", ads=True)
        partial = bool(data.get("nextPageToken")) or len(items) >= MAX_ROWS
        items = items[:1000]
        allowed = {"ENABLED", "PAUSED", "REMOVED"} if is_campaign else {"ENABLED", "REMOVED", "HIDDEN"}
        summary = {"data_status": "PARTIAL_PAGE" if partial else "DATA",
                   "count": len(items), "status_counts": status_counts(items, allowed)}
        if not is_campaign:
            # Primary-for-goal is not equivalent to inclusion in bidding:
            # custom goals and campaign/customer goal settings still need review.
            primary = Counter()
            for item in items:
                val = item.get("primaryForGoal")
                primary["primary" if val is True else "secondary" if val is False else "unknown"] += 1
            summary["primary_for_goal_counts"] = dict(sorted(primary.items()))
            summary["campaign_goal_binding"] = "NOT_RUN"
        return summary
    if op in ("ga4.key_events", "ga4.ads_links"):
        key = "keyEvents" if op == "ga4.key_events" else "googleAdsLinks"
        if key not in data:
            return {"data_status":"PARTIAL_PAGE" if data.get("nextPageToken") else "UNCONFIRMED_EMPTY_RESPONSE","count":None}
        items = rows(data, key, 50)
        distinct_resource_names(items, "name", f"properties/{plan.target}/{key}/")
        return {"data_status": "PARTIAL_PAGE" if data.get("nextPageToken") else "DATA",
                "count": len(items), "individual_configuration_review": "NOT_RUN"}
    if op == "gtm.live_version":
        a, c = plan.target.split("/")[1::2]
        if data.get("accountId") != a or data.get("containerId") != c:
            raise Blocked("TARGET_MISMATCH")
        version = data.get("containerVersionId")
        if (not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,30}", version)
                or data.get("path") != f"{plan.target}/versions/{version}"
                or data.get("deleted") is True):
            raise Blocked("UNEXPECTED_RESPONSE")
        summary = {"data_status": "DATA", "published_configuration": True,
                   "runtime_tag_execution": "NOT_RUN"}
        for key, label in (("tag", "tags"), ("trigger", "triggers"), ("variable", "variables"),
                           ("customTemplate", "custom_templates"), ("gtagConfig", "google_tag_configs")):
            summary[label] = len(rows(data, key, 10000)) if key in data else None
        if any(value is None for value in summary.values()):
            summary["data_status"] = "PARTIAL_FIELD_DATA"
        return summary
    raise Blocked("UNSUPPORTED_OPERATION")


def audit_plan(cfg, client, start, end):
    """Prepare a single-client baseline; never call a provider or issue approval."""
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    validate_dates(start, end, True)
    result = []
    for op, (provider, field, dated) in sorted(OPERATIONS.items()):
        if field not in cfg["clients"][client]:
            result.append({"operation": op, "provider": provider, "status": "TARGET_NOT_CONFIGURED"})
        else:
            result.append(build_plan(cfg, client, op, start if dated else None,
                                     end if dated else None).preview())
    return {"status": "AUDIT_PLAN_ONLY", "operations": result, "configured": sum(
            x["status"] == "PLAN_ONLY" for x in result), "total": len(result),
            "provider_access": "NOT_RUN", "production": "BLOCKED", "live_write_allowed": False}
