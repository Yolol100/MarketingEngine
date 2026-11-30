"""No arbitrary endpoint, no redirects, no writes, no automatic retries."""
import math
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlencode, quote, parse_qsl
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from .core import Blocked, MAX_RESPONSE, stop_requested, OPERATIONS, SLUG, audit, build_plan, canonical, load_config, bounded_json_loads, valid_http_url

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


def _credential(plan, purpose):
    # The validation namespace is separate: do not reuse a read credential for
    # a request which can disclose first-party data, even with validateOnly.
    if sys.platform != "win32":
        raise Blocked("WINDOWS_CREDENTIAL_BACKEND_REQUIRED")
    if purpose not in ("read", "validate") or not isinstance(plan.client,str) or not SLUG.fullmatch(plan.client):
        raise Blocked("CREDENTIAL_SCOPE_BLOCKED")
    try:
        from keyring.backends.Windows import WinVaultKeyring
        name = "api-key" if purpose=="read" and plan.provider in ("pagespeed", "crux") else "access-token"
        value = WinVaultKeyring().get_password(f"marketingengine-{purpose}/{plan.client}/{plan.provider}", name)
    except Exception:
        raise Blocked("CREDENTIAL_BACKEND_UNAVAILABLE") from None
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{8,4096}", value):
        raise Blocked("CREDENTIAL_MISSING_OR_INVALID")
    return value


def get_credential(plan):
    return _credential(plan,"read")


def get_validation_credential(plan):
    from .provider_validation import VALIDATION_TRANSPORT_RELEASED, OPERATIONS as VALIDATIONS
    if not REAL_TRANSPORT_RELEASED or not VALIDATION_TRANSPORT_RELEASED:
        raise Blocked("VALIDATION_RUNTIME_NOT_RELEASED")
    if plan.operation not in VALIDATIONS or plan.provider != ("ads" if plan.operation=="ads.mutation_paused" else "datamanager"):
        raise Blocked("CREDENTIAL_SCOPE_BLOCKED")
    return _credential(plan,"validate")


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
    if "nextPageToken" in data and not isinstance(data["nextPageToken"],str):
        raise Blocked("UNEXPECTED_RESPONSE")
    try:
        if op in ("ads.campaigns", "ads.conversion_actions", "ga4.key_events", "ga4.ads_links", "gtm.live_version"):
            from .inventory import summarize_inventory
            return summarize_inventory(plan, data)
        if op == "ads.summary":
            if "results" not in data:
                return {"data_status": "UNCONFIRMED_EMPTY_RESPONSE"}
            rows = data["results"]
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                if data.get("nextPageToken"):
                    raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
                return {"data_status": "NO_DATA"}
            if len(rows) != 1 or data.get("nextPageToken"):
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            row = rows[0]
            if str(row["customer"]["id"]) != plan.target:
                raise Blocked("TARGET_MISMATCH")
            m = row.get("metrics", {})
            if not isinstance(m, dict):
                raise Blocked("UNEXPECTED_RESPONSE")
            currency = row["customer"]["currencyCode"]
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise Blocked("UNEXPECTED_RESPONSE")
            fields = (("impressions","impressions",integer),("clicks","clicks",integer),
                      ("costMicros","cost_micros",integer),("conversions","conversions",numeric))
            values = {label:convert(m[key]) for key,label,convert in fields if key in m}
            missing = [label for key,label,convert in fields if key not in m]
            return {"data_status":"PARTIAL_FIELD_DATA" if missing else "DATA",
                    "currency":currency, **values, "missing_metrics":missing}
        if op == "ga4.summary":
            if data.get("nextPageToken"):
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            if "rows" not in data:
                return {"data_status": "UNCONFIRMED_EMPTY_RESPONSE"}
            rows = data["rows"]
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            row_count=data.get("rowCount")
            if "rowCount" in data and (type(row_count) is not int or row_count<0):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                if row_count not in (None,0):
                    raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
                return {"data_status": "NO_DATA"}
            names = [h["name"] for h in data["metricHeaders"]]
            if names != ["sessions", "activeUsers", "keyEvents"] or len(rows) != 1 or data.get("rowCount") != 1:
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            values = rows[0]["metricValues"]
            if len(values) != 3:
                raise Blocked("UNEXPECTED_RESPONSE")
            metadata = data.get("metadata", {})
            if not isinstance(metadata, dict):
                raise Blocked("UNEXPECTED_RESPONSE")
            flags = {}
            for field, label in (("subjectToThresholding", "thresholded"),
                                 ("dataLossFromOtherRow", "data_loss_from_other_row")):
                if field in metadata and type(metadata[field]) is not bool:
                    raise Blocked("UNEXPECTED_RESPONSE")
                flags[label] = metadata.get(field)
            sampling = metadata.get("samplingMetadatas")
            if "samplingMetadatas" in metadata and (not isinstance(sampling, list) or
                    any(not isinstance(item, dict) for item in sampling)):
                raise Blocked("UNEXPECTED_RESPONSE")
            flags["sampling_metadata_present"] = bool(sampling) if sampling is not None else None
            quality = ("LIMITATION_INDICATED" if any(x is True for x in flags.values()) else
                       "UNCONFIRMED" if any(x is None for x in flags.values()) else "NO_LISTED_FLAGS")
            return {"data_status": "DATA", "sessions": integer(values[0]["value"]),
                    "active_users": integer(values[1]["value"]), "key_events": numeric(values[2]["value"]),
                    **flags, "report_quality": quality}
        if op in ("ga4.streams", "gtm.workspaces"):
            key = "dataStreams" if op == "ga4.streams" else "workspace"
            if key not in data:
                return {"data_status":"PARTIAL_PAGE" if data.get("nextPageToken") else "UNCONFIRMED_EMPTY_RESPONSE", "count":None}
            rows = data[key]
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            prefix = f"properties/{plan.target}/dataStreams/" if op == "ga4.streams" else plan.target + "/workspaces/"
            field = "name" if op == "ga4.streams" else "path"
            if any(not str(row.get(field, "")).startswith(prefix) for row in rows):
                raise Blocked("TARGET_MISMATCH")
            return {"data_status": "PARTIAL_PAGE" if data.get("nextPageToken") else "DATA", "count": len(rows)}
        if op == "gsc.summary":
            if data.get("nextPageToken"):
                raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
            if "rows" not in data:
                return {"data_status": "UNCONFIRMED_EMPTY_RESPONSE"}
            rows = data["rows"]
            if not isinstance(rows, list):
                raise Blocked("UNEXPECTED_RESPONSE")
            if not rows:
                return {"data_status": "NO_GSC_DATA"}
            if len(rows) != 1:
                raise Blocked("UNEXPECTED_RESPONSE")
            row = rows[0]
            if not isinstance(row, dict) or ("keys" in row and row["keys"] != []):
                raise Blocked("UNEXPECTED_RESPONSE")
            metrics = {k: numeric(row[k]) for k in ("clicks", "impressions", "ctr", "position")}
            if any(metrics[k] < 0 for k in ("clicks", "impressions", "position")) or not 0 <= metrics["ctr"] <= 1:
                raise Blocked("UNEXPECTED_RESPONSE")
            return {"data_status": "DATA", **metrics}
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
            if final != requested:
                return {"data_status": "UNVERIFIED_REDIRECT_TARGET", "measurement": "LAB_ONLY",
                        "target_redirected": True, "target_redirect_not_independently_verified": True}
            return {"data_status": "DATA", "measurement": "LAB_ONLY", "performance_score": score,
                    "target_redirected": False, "target_redirect_not_independently_verified": False}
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
    return _send_verified(plan, HOSTS.get(plan.operation), credential)


# A second, provider-specific route boundary. Fixed-plan builders remain the
# authority for exact target and query/body content. This is not an OS sandbox.
READ_PATHS = {
    ("ads","googleads.googleapis.com","POST"): r"/v26/customers/[0-9]{10}(?:/googleAds:search|:generateKeyword(?:Ideas|HistoricalMetrics|ForecastMetrics))",
    ("ga4","analyticsdata.googleapis.com","POST"): r"/v1(?:beta|alpha)/properties/[0-9]+:(?:runReport|runRealtimeReport|runFunnelReport)",
    ("ga4","analyticsadmin.googleapis.com","GET"): r"/v1(?:beta|alpha)/properties/[0-9]+/(?:attributionSettings|bigQueryLinks|customDimensions|customMetrics|dataRetentionSettings|dataStreams(?:/[0-9]+/(?:enhancedMeasurementSettings|eventCreateRules|eventEditRules))?|googleAdsLinks|keyEvents)",
    ("gsc","www.googleapis.com","POST"): r"/webmasters/v3/sites/[^/]+/searchAnalytics/query",
    ("gsc","www.googleapis.com","GET"): r"/webmasters/v3/sites/[^/]+/sitemaps",
    ("gsc","searchconsole.googleapis.com","POST"): r"/v1/urlInspection/index:inspect",
    ("gtm","tagmanager.googleapis.com","GET"): r"/tagmanager/v2/accounts/[0-9]+/containers/[0-9]+/(?:versions:live|workspaces)",
    ("pagespeed","www.googleapis.com","GET"): r"/pagespeedonline/v5/runPagespeed",
    ("crux","chromeuxreport.googleapis.com","POST"): r"/v1/records:query(?:History)?Record",
    ("gbp","businessprofileperformance.googleapis.com","GET"): r"/v1/locations/[0-9]+(?:/searchkeywords/impressions/monthly|:fetchMultiDailyMetricsTimeSeries)",
    ("gbp","mybusinessbusinessinformation.googleapis.com","GET"): r"/v1/locations/[0-9]+",
    ("gbp","mybusinessplaceactions.googleapis.com","GET"): r"/v1/locations/[0-9]+/placeActionLinks",
    ("gbp","mybusiness.googleapis.com","GET"): r"/v4/accounts/[0-9]+/locations/[0-9]+/reviews",
    ("merchant","merchantapi.googleapis.com","GET"): r"/(?:accounts/v1/accounts/[0-9]+/(?:onlineReturnPolicies|shippingSettings)|datasources/v1/accounts/[0-9]+/dataSources|products/v1/accounts/[0-9]+/products)",
    ("merchant","merchantapi.googleapis.com","POST"): r"/reports/v1/accounts/[0-9]+/reports:search",
    ("youtube","www.googleapis.com","GET"): r"/youtube/v3/channels",
    ("youtube","youtubeanalytics.googleapis.com","GET"): r"/v2/reports",
    ("cloud","cloudresourcemanager.googleapis.com","POST"): r"/v3/projects/[a-z0-9-]+:testIamPermissions",
    ("datamanager","datamanager.googleapis.com","GET"): r"/v1/requestStatus:retrieve",
}


def _check_read_route(plan, expected_host=None):
    p = urlsplit(plan.url)
    if p.scheme != "https" or p.fragment or (expected_host is not None and p.netloc != expected_host):
        raise Blocked("ENDPOINT_BLOCKED")
    if not REAL_TRANSPORT_RELEASED:
        raise Blocked("LIVE_RUNTIME_NOT_RELEASED")
    pattern = READ_PATHS.get((plan.provider,p.netloc,plan.method))
    if (not pattern or not re.fullmatch(pattern,p.path) or
        (plan.method=="GET" and plan.body is not None) or
        (plan.method=="POST" and not isinstance(plan.body,dict))):
        raise Blocked("READ_METHOD_BLOCKED")
    # No caller-supplied credential query fields, including PageSpeed/CrUX.
    try:
        pairs=parse_qsl(p.query,keep_blank_values=True,strict_parsing=True,max_num_fields=64)
    except ValueError:
        raise Blocked("ENDPOINT_BLOCKED") from None
    if any(key.casefold() in ("key","access_token","oauth_token","authorization","api_key") for key,_ in pairs):
        raise Blocked("ENDPOINT_BLOCKED")
    query={key:value for key,value in pairs if key!="dailyMetrics"}
    if len(query)!=sum(key!="dailyMetrics" for key,_ in pairs):
        raise Blocked("ENDPOINT_BLOCKED")
    # Structural request target binding, distinct from verified provider identity.
    target=plan.target
    if not isinstance(target,str):
        raise Blocked("TARGET_MISMATCH")
    body=plan.body or {}
    provider=plan.provider
    if provider=="ads":
        actual=p.path.split("/")[3].split(":",1)[0]
    elif provider=="ga4":
        actual=p.path.split("/")[3].split(":",1)[0]
    elif provider=="gtm":
        actual="/".join(p.path.split("/")[3:7])
    elif provider=="gsc":
        actual=body.get("siteUrl") if p.netloc=="searchconsole.googleapis.com" else p.path.split("/")[4]
        if p.netloc=="www.googleapis.com":
            target=quote(target,safe="")
    elif provider=="gbp":
        actual=p.path.split("/locations/",1)[1].split("/",1)[0].split(":",1)[0]
    elif provider=="merchant":
        actual=p.path.rsplit("/accounts/",1)[1].split("/",1)[0]
    elif provider=="pagespeed":
        actual=query.get("url"); target=target+"/"
    elif provider=="crux":
        actual=body.get("origin")
    elif provider=="youtube":
        actual=query.get("id") if p.netloc=="www.googleapis.com" else query.get("ids")
        if p.netloc=="youtubeanalytics.googleapis.com": target="channel=="+target
    elif provider=="cloud":
        actual=p.path.split("/")[3].split(":",1)[0]
    else:
        # Data Manager status retrieval has an opaque request ID; response
        # validation must verify the exact operating account and destination.
        actual=target
    if actual!=target:
        raise Blocked("TARGET_MISMATCH")


def _send_verified(plan, expected_host, credential, *, parse_float=float):
    _check_read_route(plan,expected_host)
    return _http_json(plan,credential,parse_float=parse_float)


def _check_validation_route(plan):
    from .provider_validation import VALIDATION_TRANSPORT_RELEASED
    if not REAL_TRANSPORT_RELEASED or not VALIDATION_TRANSPORT_RELEASED:
        raise Blocked("VALIDATION_RUNTIME_NOT_RELEASED")
    endpoints={"ads.mutation_paused":("ads",f"https://googleads.googleapis.com/v26/customers/{plan.target}/campaigns:mutate"),
               "datamanager.conversions":("datamanager","https://datamanager.googleapis.com/v1/events:ingest"),
               "datamanager.audiences":("datamanager","https://datamanager.googleapis.com/v1/audienceMembers:ingest")}
    if (not isinstance(plan.target,str) or not re.fullmatch(r"[0-9]{10}",plan.target)
        or endpoints.get(plan.operation)!=(plan.provider,plan.url) or plan.method!="POST"
        or not isinstance(plan.body,dict) or plan.body.get("validateOnly") is not True):
        raise Blocked("VALIDATE_ONLY_REQUIRED")
    if plan.provider=="ads":
        body=plan.body
        if set(body)!={"validateOnly","partialFailure","operations"} or body["partialFailure"] is not False:
            raise Blocked("VALIDATE_ONLY_REQUIRED")
        operations=body["operations"]
        if not isinstance(operations,list) or len(operations)!=1 or not isinstance(operations[0],dict) or set(operations[0])!={"create"}:
            raise Blocked("VALIDATE_ONLY_REQUIRED")
        c=operations[0]["create"]
        if (not isinstance(c,dict) or c.get("status")!="PAUSED" or c.get("advertisingChannelType")!="SEARCH"
            or not isinstance(c.get("campaignBudget"),str) or not re.fullmatch(r"customers/"+plan.target+r"/campaignBudgets/[1-9][0-9]{0,19}",c["campaignBudget"])):
            raise Blocked("VALIDATE_ONLY_REQUIRED")
    else:
        destinations=plan.body.get("destinations")
        if not isinstance(destinations,list) or len(destinations)!=1 or not isinstance(destinations[0],dict):
            raise Blocked("VALIDATE_ONLY_REQUIRED")
        d=destinations[0]
        if ("linkedAccount" in d or d.get("operatingAccount")!={"accountType":"GOOGLE_ADS","accountId":plan.target}):
            raise Blocked("VALIDATE_ONLY_REQUIRED")


def _send_validate_only(plan,credential):
    _check_validation_route(plan)
    return _http_json(plan,credential,validation_only=True)


def _http_json(plan,credential,*,parse_float=float,validation_only=False):
    # Defense in depth even if a future caller bypasses a wrapper.
    if validation_only is True:
        _check_validation_route(plan)
    elif validation_only is False:
        _check_read_route(plan)
    else:
        raise Blocked("READ_METHOD_BLOCKED")
    url=plan.url
    p=urlsplit(url)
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
        return bounded_json_loads(raw, parse_float=parse_float)
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("INVALID_PROVIDER_JSON") from None


def execute(config_path, client, operation, start, end, confirm, *, credentials=get_credential, transport=fetch):
    path, cfg = load_config(config_path)
    plan = build_plan(cfg, client, operation, start, end)
    if cfg["live_reads_enabled"] is not True:
        raise Blocked("LIVE_READS_DISABLED")
    if stop_requested(path):
        raise Blocked("READS_STOPPED")
    if confirm != plan.digest:
        raise Blocked("PLAN_MISMATCH")
    if not REAL_TRANSPORT_RELEASED and (transport is fetch or credentials is get_credential):
        raise Blocked("LIVE_RUNTIME_NOT_RELEASED")
    audit(path, plan, "READ_STARTED")
    try:
        credential = credentials(plan)
        if stop_requested(path):
            raise Blocked("READS_STOPPED")
        summary = summarize(plan, transport(plan, credential))
        if stop_requested(path):
            raise Blocked("READS_STOPPED")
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
