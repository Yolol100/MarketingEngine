"""No arbitrary endpoint, no redirects, no writes, no automatic retries."""
import json
import math
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from .core import Blocked, MAX_RESPONSE, CANCEL, OPERATIONS, SLUG, audit, build_plan, canonical, load_config, unique_pairs, valid_http_url

# Candidate release: no real network transport is enabled, even with a config
# flag or a checksum. A reviewed, isolated execution release must lift this
# gate. The public source is not an independently enforceable OS sandbox.
REAL_TRANSPORT_RELEASED = False

HOSTS = {
    "ads.summary": "googleads.googleapis.com",
    "ads.campaigns": "googleads.googleapis.com",
    "ads.conversion_actions": "googleads.googleapis.com",
    "ga4.key_events": "analyticsadmin.googleapis.com",
    "ga4.ads_links": "analyticsadmin.googleapis.com",
    "gtm.live_version": "tagmanager.googleapis.com",
    "ga4.summary": "analyticsdata.googleapis.com",
    "ga4.streams": "analyticsadmin.googleapis.com",
    "gtm.workspaces": "tagmanager.googleapis.com",
    "gsc.summary": "www.googleapis.com",
    "pagespeed.mobile": "www.googleapis.com",
    "crux.mobile": "chromeuxreport.googleapis.com",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Blocked("REDIRECT_BLOCKED")


def get_credential(plan):
    # Intentionally no ambient ADC, shell, environment token or refresh flow.
    # Local operator provisions a short-lived token/limited API key in WinVault.
    if sys.platform != "win32":
        raise Blocked("WINDOWS_CREDENTIAL_BACKEND_REQUIRED")
    try:
        from keyring.backends.Windows import WinVaultKeyring
        name = "api-key" if plan.provider in ("pagespeed", "crux") else "access-token"
        value = WinVaultKeyring().get_password(f"marketingengine-read/{plan.client}/{plan.provider}", name)
    except Exception:
        raise Blocked("CREDENTIAL_BACKEND_UNAVAILABLE") from None
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{8,4096}", value):
        raise Blocked("CREDENTIAL_MISSING_OR_INVALID")
    return value


def numeric(value):
    if isinstance(value, bool):
        raise Blocked("UNEXPECTED_RESPONSE")
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        raise Blocked("UNEXPECTED_RESPONSE") from None
    if not math.isfinite(n):
        raise Blocked("UNEXPECTED_RESPONSE")
    return n


def integer(value):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)):
        raise Blocked("UNEXPECTED_RESPONSE")
    return int(value)


def summarize(plan, data):
    """Keep only bounded numeric aggregates; never emit account IDs, URL, names or raw bodies."""
    if not isinstance(data, dict) or "error" in data:
        raise Blocked("UNEXPECTED_RESPONSE")
    op = plan.operation
    try:
        if op in ("ads.campaigns", "ads.conversion_actions", "ga4.key_events", "ga4.ads_links", "gtm.live_version"):
            from .inventory import summarize_inventory
            return summarize_inventory(plan, data)
        if op == "ads.summary":
            rows = data.get("results", [])
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                return {"data_status": "NO_DATA"}
            if len(rows) != 1 or data.get("nextPageToken"):
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            row = rows[0]
            if str(row["customer"]["id"]) != plan.target:
                raise Blocked("TARGET_MISMATCH")
            m = row.get("metrics", {})
            currency = row["customer"]["currencyCode"]
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise Blocked("UNEXPECTED_RESPONSE")
            return {"data_status": "DATA", "currency": currency, "impressions": integer(m.get("impressions", 0)),
                    "clicks": integer(m.get("clicks", 0)), "cost_micros": integer(m.get("costMicros", 0)),
                    "conversions": numeric(m.get("conversions", 0))}
        if op == "ga4.summary":
            rows = data.get("rows", [])
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                return {"data_status": "NO_DATA"}
            names = [h["name"] for h in data["metricHeaders"]]
            if names != ["sessions", "activeUsers", "keyEvents"] or len(rows) != 1 or data.get("rowCount", 1) != 1:
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            values = rows[0]["metricValues"]
            if len(values) != 3:
                raise Blocked("UNEXPECTED_RESPONSE")
            return {"data_status": "DATA", "sessions": integer(values[0]["value"]),
                    "active_users": integer(values[1]["value"]), "key_events": numeric(values[2]["value"]),
                    "thresholded": data.get("metadata", {}).get("subjectToThresholding") is True}
        if op in ("ga4.streams", "gtm.workspaces"):
            key = "dataStreams" if op == "ga4.streams" else "workspace"
            rows = data.get(key, [])
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            prefix = f"properties/{plan.target}/dataStreams/" if op == "ga4.streams" else plan.target + "/workspaces/"
            field = "name" if op == "ga4.streams" else "path"
            if any(not str(row.get(field, "")).startswith(prefix) for row in rows):
                raise Blocked("TARGET_MISMATCH")
            return {"data_status": "PARTIAL_PAGE" if data.get("nextPageToken") else "DATA", "count": len(rows)}
        if op == "gsc.summary":
            rows = data.get("rows", [])
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                return {"data_status": "NO_GSC_DATA"}
            if len(rows) != 1:
                raise Blocked("UNEXPECTED_RESPONSE")
            row = rows[0]
            return {"data_status": "DATA", **{k: numeric(row[k]) for k in ("clicks", "impressions", "ctr", "position")}}
        if op == "pagespeed.mobile":
            result = data["lighthouseResult"]
            if result.get("runtimeError"):
                raise Blocked("LIGHTHOUSE_RUNTIME_ERROR")
            requested = result["requestedUrl"]
            final = result["finalUrl"]
            if requested != plan.target + "/":
                raise Blocked("TARGET_MISMATCH")
            valid_http_url(requested)
            valid_http_url(final)
            score = numeric(result["categories"]["performance"]["score"])
            if not 0 <= score <= 1:
                raise Blocked("UNEXPECTED_RESPONSE")
            return {"data_status": "DATA", "measurement": "LAB_ONLY", "performance_score": score,
                    "target_redirected": final != requested,
                    "target_redirect_not_independently_verified": True}
        if op == "crux.mobile":
            record = data["record"]
            if record["key"].get("origin") != plan.target or record["key"].get("formFactor") != "PHONE":
                raise Blocked("TARGET_MISMATCH")
            names = ("largest_contentful_paint", "interaction_to_next_paint", "cumulative_layout_shift")
            metrics = {name: numeric(record["metrics"][name]["percentiles"]["p75"])
                       for name in names if name in record.get("metrics", {})}
            return {"data_status": "DATA" if len(metrics) == 3 else "PARTIAL_FIELD_DATA",
                    "measurement": "FIELD_P75", "metrics": metrics}
    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
        raise Blocked("UNEXPECTED_RESPONSE") from None
    raise Blocked("UNSUPPORTED_OPERATION")


def verify_fixed_plan(plan):
    if plan.operation not in OPERATIONS or not isinstance(plan.client, str) or not SLUG.fullmatch(plan.client):
        raise Blocked("ENDPOINT_BLOCKED")
    provider, field, _ = OPERATIONS[plan.operation]
    mapping = {field: plan.target}
    if plan.login_customer_id is not None:
        if provider != "ads":
            raise Blocked("ENDPOINT_BLOCKED")
        from .core import valid_field
        valid_field("ads_login_customer_id", plan.login_customer_id)
        mapping["ads_login_customer_id"] = plan.login_customer_id
    expected = build_plan({"clients": {plan.client: mapping}}, plan.client,
                          plan.operation, plan.start, plan.end)
    if expected != plan:
        raise Blocked("ENDPOINT_BLOCKED")


def fetch(plan, credential):
    verify_fixed_plan(plan)
    url = plan.url
    p = urlsplit(url)
    if p.scheme != "https" or p.netloc != HOSTS.get(plan.operation) or p.fragment:
        raise Blocked("ENDPOINT_BLOCKED")
    if not REAL_TRANSPORT_RELEASED:
        raise Blocked("LIVE_RUNTIME_NOT_RELEASED")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if plan.provider in ("pagespeed", "crux"):
        url += ("&" if p.query else "?") + urlencode({"key": credential})
    else:
        headers["Authorization"] = "Bearer " + credential
    if plan.login_customer_id is not None:
        headers["login-customer-id"] = plan.login_customer_id
    req = Request(url, data=canonical(plan.body) if plan.body is not None else None,
                  headers=headers, method=plan.method)
    # No redirects, ambient proxy credentials or automatic retries. Standard TLS verification.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=90 if plan.provider == "pagespeed" else 30) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        if plan.operation == "crux.mobile" and exc.code == 404:
            raise Blocked("NO_CRUX_DATA_OR_NOT_FOUND") from None
        raise Blocked({401: "AUTH_EXPIRED", 403: "ACCESS_DENIED", 429: "QUOTA_EXCEEDED"}.get(
            exc.code, "PROVIDER_HTTP_ERROR")) from None
    except (URLError, TimeoutError, OSError):
        raise Blocked("NETWORK_ERROR") from None
    if len(raw) > MAX_RESPONSE:
        raise Blocked("RESPONSE_TOO_LARGE")
    try:
        return json.loads(raw, object_pairs_hook=unique_pairs)
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("INVALID_PROVIDER_JSON") from None


def execute(config_path, client, operation, start, end, confirm, *, credentials=get_credential, transport=fetch):
    path, cfg = load_config(config_path)
    plan = build_plan(cfg, client, operation, start, end)
    if cfg["live_reads_enabled"] is not True:
        raise Blocked("LIVE_READS_DISABLED")
    if (path.parent / CANCEL).exists():
        raise Blocked("READS_STOPPED")
    if confirm != plan.digest:
        raise Blocked("PLAN_MISMATCH")
    if not REAL_TRANSPORT_RELEASED and (transport is fetch or credentials is get_credential):
        raise Blocked("LIVE_RUNTIME_NOT_RELEASED")
    audit(path, plan, "READ_STARTED")
    try:
        credential = credentials(plan)
        if (path.parent / CANCEL).exists():
            raise Blocked("READS_STOPPED")
        summary = summarize(plan, transport(plan, credential))
    except Blocked:
        audit(path, plan, "READ_BLOCKED")
        raise
    except Exception:
        audit(path, plan, "READ_FAILED")
        raise Blocked("READ_FAILED") from None
    audit(path, plan, "READ_RETURNED")
    return {"status": "READ_RETURNED", "operation": operation, "plan_sha256": plan.digest,
            "start": start, "end": end, "evidence": "PROVIDER_RESPONSE_NOT_INDEPENDENT_QA",
            "live_write_allowed": False, "summary": summary}
