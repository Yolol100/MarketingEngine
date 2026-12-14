"""Local request templates for Google-only marketing. No HTTP client, OAuth, or execution."""
from urllib.parse import quote
from .core import Blocked, RequestPlan, valid_field, validate_dates
from .report_plans import REPORTS, GA4, GSC, EXTRA_DATED, report_plan
from .ads_report_plans import ADS_REPORTS
from .planning import OPERATIONS, plan
from .targeted_plans import TARGETED_REPORTS, STREAM_ROUTES, targeted_plan
from .authorization import authorization_for_plan, catalog_profiles, profile_for

# Retain all fixed legacy read request templates, not separate duplicated MCP actions.
# API acceptance of each legacy report is still NOT_RUN.
AI_TYPES = {"gsc.ai_search": "web", "gsc.ai_multimodal": "webMultimodal",
            "gsc.ai_discover": "discover", "gsc.multimodal": "webMultimodal"}
TARGET_FIELDS = {"ads": "ads_customer_id", "ga4": "ga4_property_id", "gsc": "gsc_property",
                 "gbp": "gbp_location_id", "crux": "public_origin", "pagespeed": "public_origin",
                 "merchant": "merchant_account_id", "youtube": "youtube_channel_id"}
ALL_OPERATIONS = frozenset(REPORTS) | OPERATIONS | TARGETED_REPORTS | frozenset(AI_TYPES)
UNAVAILABLE = {
    "Google Trends": "Alpha access only; no public API entitlement assumed",
    "Google Data Manager": "Requires separate authorized consent-aware import validation; no upload here",
    "Google Maps and Places": "Business Profile report templates available; Places API cost and access separate",
    "Google Lens": "Search Console multimodal reporting; no standalone ranking measurement",
    "Google Discover": "Search Console report templates available",
    "Google AI Mode and AI Overviews": "Combined generative AI report; no individual-query or rank metric",
    "Google Jobs": "Indexing API only for eligible JobPosting pages; no submission here",
    "Lighthouse, Tag Assistant, Consent Mode": "Existing Webactueel evidence workflow; browser/website test required",
    "BigQuery, Data Studio": "GA4 link inventory only; data processing and dashboard access require separate setup",
    "Google Hotel Center, Actions Center, Things to do, Search Ads 360, DV360, CM360, Ads Data Hub": "Eligibility, project access and costs must be checked per customer",
    "Free listings, local inventory, UCP, product reviews": "Merchant Center base reports available; specialized operations require review",
    "YouTube": "Metadata, Analytics and Search Console platform-property templates; authenticated channel rights required",
    "Google Ads Transparency": "Public-source research only; no unofficial endpoint integration",
}

PARAMETER_KEYS = {
    "ads.keyword_ideas": ["geo_ids", "language_id", "keywords", "network"],
    "ads.keyword_history": ["geo_ids", "language_id", "keywords", "network", "start_month", "end_month"],
    "ads.keyword_forecast": ["geo_ids", "language_id", "ad_groups", "daily_budget_micros", "max_cpc_bid_micros", "start_date", "end_date", "currency"],
    "ads.change_history": ["window_days", "account_today"],
    "ga4.funnel": ["event_names", "is_open", "direct", "within_seconds"],
    "gbp.reviews": ["account_id"], "gsc.url_inspection": ["inspection_url"],
    **{n: ["stream_id"] for n in STREAM_ROUTES},
}

def is_dated(operation):
    if operation in TARGETED_REPORTS:
        return operation == "ga4.funnel"
    if operation in AI_TYPES:
        return True
    if operation in ADS_REPORTS:
        return ADS_REPORTS[operation][3]
    return operation in GA4 or operation in GSC or operation in EXTRA_DATED

def catalog():
    return {"status": "PLAN_ONLY", "provider_access": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False,
            "authorization_profiles": catalog_profiles(),
            "operations": [{"operation": n, "authorization_profile": profile_for(n),
                             "target_type": TARGET_FIELDS[n.split(".")[0]],
                             "required_parameter_keys": PARAMETER_KEYS.get(n, []),
                             "optional_parameter_keys": ["dimensions"] if n in AI_TYPES else [],
                             "date_range_required": is_dated(n),
                             "parameter_dates_internal": n in OPERATIONS}
                            for n in sorted(ALL_OPERATIONS)],
            "limitations": UNAVAILABLE}

def make_plan(operation, target=None, start=None, end=None, parameters=None, login_customer_id=None):
    if operation == "catalog":
        if any(x is not None for x in (target, start, end, parameters, login_customer_id)):
            raise Blocked("UNEXPECTED_CATALOG_PARAMETERS")
        return catalog()
    if operation not in ALL_OPERATIONS:
        raise Blocked("UNSUPPORTED_REPORT")
    provider = operation.split(".")[0]
    if not isinstance(target, str) or not 1 <= len(target) <= 2048:
        raise Blocked("INVALID_TARGET")
    if login_customer_id is not None and provider != "ads":
        raise Blocked("UNEXPECTED_LOGIN_CUSTOMER")
    if target.startswith("sc-creator-profile:") and not (operation in GSC or operation in AI_TYPES):
        raise Blocked("PLATFORM_PROPERTY_REPORTS_ONLY")
    mapping = {TARGET_FIELDS[provider]: target}
    if login_customer_id is not None:
        valid_field("ads_login_customer_id", login_customer_id)
        mapping["ads_login_customer_id"] = login_customer_id
    cfg = {"clients": {"explicit_target": mapping}}
    if operation in OPERATIONS:
        if start is not None or end is not None:
            raise Blocked("UNEXPECTED_DATE_RANGE")
        p = plan(cfg, "explicit_target", operation, parameters)
    elif operation in TARGETED_REPORTS:
        p = targeted_plan(cfg, "explicit_target", operation, parameters, start, end)
    elif operation in AI_TYPES:
        valid_field("gsc_property", target)
        validate_dates(start, end, True)
        if parameters is not None and (not isinstance(parameters, dict) or set(parameters) != {"dimensions"}):
            raise Blocked("INVALID_GSC_DIMENSIONS")
        dims = ["page"] if parameters is None else parameters["dimensions"]
        allowed = {"page", "country", "device", "date"}
        if (not isinstance(dims, list) or not 1 <= len(dims) <= 4 or
                any(not isinstance(d, str) or d not in allowed for d in dims) or len(set(dims)) != len(dims)):
            raise Blocked("INVALID_GSC_DIMENSIONS")
        ai = operation != "gsc.multimodal"
        if ai and start < "2026-05-18":
            raise Blocked("AI_DATA_NOT_AVAILABLE_BEFORE_2026_05_18")
        body = {"startDate": start, "endDate": end, "type": AI_TYPES[operation],
                "dimensions": dims, "dataState": "final", "rowLimit": 1000, "startRow": 0}
        if ai:
            body["scope"] = "generativeAi"
        p = RequestPlan(operation, "gsc", "explicit_target", target, "POST",
                        "https://www.googleapis.com/webmasters/v3/sites/" + quote(target, safe="") +
                        "/searchAnalytics/query", body, start, end)
    else:
        if parameters is not None:
            raise Blocked("UNEXPECTED_REPORT_PARAMETERS")
        p = report_plan(cfg, "explicit_target", operation, start, end)
    return {**p.preview(), "provider_access": "NOT_RUN", "live_read_allowed": False,
            "authorization_requirements": authorization_for_plan(operation, p.url),
            "request_template": {"method": p.method, "url": p.url, "body": p.body,
                                 "login_customer_id": p.login_customer_id},
            "limitations": ["Offline request construction only. No data was retrieved or changed.",
                            "Exact account authorization, current API schema, quota and pagination require live acceptance.",
                            "Missing or suppressed rows are not zero; do not infer rankings from AI reports.",
                            "Keyword forecasts are estimates, never a budget or spend approval."]}

INPUT_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["operation"],
                "properties": {
                    "operation": {"type": "string", "enum": ["catalog", *sorted(ALL_OPERATIONS)]},
                    "target": {"type": "string", "maxLength": 2048, "description": "Exact explicit resource ID or property; not credentials"},
                    "start": {"type": "string", "format": "date"},
                    "end": {"type": "string", "format": "date"},
                    "parameters": {"type": "object", "description": "Exact keyword/change parameters, or dimensions for AI reports"},
                    "login_customer_id": {"type": "string", "pattern": "^[0-9]{10}$"}
                }}
