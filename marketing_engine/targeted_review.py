"""Offline review of recorded targeted responses; no provider authentication."""
import re
import hashlib
from datetime import datetime
from decimal import Decimal
from dataclasses import replace
from urllib.parse import urlencode
from .core import Blocked, bounded_json_loads
from .export_check import _read_bound
from .targeted_plans import TARGETED_REPORTS, STREAM_ROUTES, targeted_plan, EVENT
from .report_pages import _headers, _values, _number

RULE_OPS={"ga4.event_create_rules","ga4.event_edit_rules"}
PAGED_TARGETS=RULE_OPS|{"gbp.reviews"}
MEASUREMENT_FLAGS=("streamEnabled","scrollsEnabled","outboundClicksEnabled","siteSearchEnabled",
                   "videoEngagementEnabled","fileDownloadsEnabled","pageChangesEnabled","formInteractionsEnabled")
ENUMS={
    "verdict":{"VERDICT_UNSPECIFIED","PASS","PARTIAL","FAIL","NEUTRAL"},
    "robotsTxtState":{"ROBOTS_TXT_STATE_UNSPECIFIED","ALLOWED","DISALLOWED"},
    "indexingState":{"INDEXING_STATE_UNSPECIFIED","INDEXING_ALLOWED","BLOCKED_BY_META_TAG",
                    "BLOCKED_BY_HTTP_HEADER","BLOCKED_BY_ROBOTS_TXT"},
    "pageFetchState":{"PAGE_FETCH_STATE_UNSPECIFIED","SUCCESSFUL","SOFT_404","BLOCKED_ROBOTS_TXT",
                     "NOT_FOUND","ACCESS_DENIED","SERVER_ERROR","REDIRECT_ERROR","ACCESS_FORBIDDEN",
                     "BLOCKED_4XX","INTERNAL_CRAWL_ERROR","INVALID_URL"},
    "crawledAs":{"CRAWLING_USER_AGENT_UNSPECIFIED","DESKTOP","MOBILE"},
}

COMPARISONS={"EQUALS","EQUALS_CASE_INSENSITIVE","CONTAINS","CONTAINS_CASE_INSENSITIVE",
             "STARTS_WITH","STARTS_WITH_CASE_INSENSITIVE","ENDS_WITH","ENDS_WITH_CASE_INSENSITIVE",
             "GREATER_THAN","GREATER_THAN_OR_EQUAL","LESS_THAN","LESS_THAN_OR_EQUAL",
             "REGULAR_EXPRESSION","REGULAR_EXPRESSION_CASE_INSENSITIVE"}

def _rule_shape(conditions,mutations,edit):
    if (not isinstance(conditions,list) or not 1<=len(conditions)<=10
        or not isinstance(mutations,list) or not (1 if edit else 0)<=len(mutations)<=20):
        raise Blocked("TARGETED_INVALID_RULE_SHAPE")
    for condition in conditions:
        _mapping(condition)
        field=condition.get("field")
        compare=condition.get("comparisonType")
        value=condition.get("value")
        if (not isinstance(field,str) or not 1<=len(field)<=256 or
            any(c.isspace() or ord(c)<32 for c in field) or
            not isinstance(compare,str) or compare not in COMPARISONS or
            not isinstance(value,str) or len(value)>4096 or
            ("negated" in condition and type(condition["negated"]) is not bool)):
            raise Blocked("TARGETED_INVALID_RULE_CONDITION")
    parameters=set()
    for mutation in mutations:
        _mapping(mutation)
        param=mutation.get("parameter")
        value=mutation.get("parameterValue")
        if (not isinstance(param,str) or not re.fullmatch(r"[A-Za-z0-9_]{1,39}",param)
            or (not edit and param=="eventName") or not isinstance(value,str) or len(value)>=100
            or param in parameters):
            raise Blocked("TARGETED_INVALID_RULE_MUTATION")
        parameters.add(param)

def _reported_url_count(index,key):
    if key not in index:
        return None
    value=index[key]
    if (not isinstance(value,list) or len(value)>10000 or
        any(not isinstance(x,str) or not 1<=len(x)<=4096 for x in value)):
        raise Blocked("TARGETED_INVALID_INSPECTION_CONTEXT")
    return len(value)

def _crawl_time(index):
    if "lastCrawlTime" not in index:
        return None
    value=index["lastCrawlTime"]
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z",value):
        raise Blocked("TARGETED_INVALID_INSPECTION_TIME")
    try:
        datetime.strptime(value[:19],"%Y-%m-%dT%H:%M:%S")
    except ValueError:
        raise Blocked("TARGETED_INVALID_INSPECTION_TIME") from None
    return value

def page_digest(plan,token=""):
    if (not isinstance(token,str) or len(token)>8192
            or any(not 33<=ord(c)<=126 for c in token)
            or plan.operation not in TARGETED_REPORTS):
        raise Blocked("TARGETED_INVALID_TOKEN")
    if token and plan.operation not in PAGED_TARGETS:
        raise Blocked("TARGETED_UNEXPECTED_PAGINATION")
    return replace(plan,url=plan.url+"&"+urlencode({"pageToken":token})).digest if token else plan.digest

def _mapping(value):
    if not isinstance(value,dict) or "error" in value:
        raise Blocked("TARGETED_INVALID_RESPONSE")
    return value

def _measurement(plan,response):
    expected=plan.url.split("/v1alpha/",1)[1]
    if response.get("name")!=expected:
        raise Blocked("TARGETED_RESOURCE_MISMATCH")
    flags={}
    for field in MEASUREMENT_FLAGS:
        if field in response and type(response[field]) is not bool:
            raise Blocked("TARGETED_INVALID_MEASUREMENT_FLAG")
        flags[field]=response.get(field)
    # Omitted flags are unknown, not false. Stream master switch determines effectiveness.
    effective={k:(False if flags["streamEnabled"] is False else
                  v if flags["streamEnabled"] is True else None)
               for k,v in flags.items() if k!="streamEnabled"}
    query_parameters={}
    for field in ("searchQueryParameter","uriQueryParameter"):
        if field in response and (not isinstance(response[field],str) or len(response[field])>1024):
            raise Blocked("TARGETED_INVALID_MEASUREMENT_PARAMETER")
        query_parameters[field]="UNREPORTED" if field not in response else (
            "PRESENT_NONEMPTY" if response[field] else "PRESENT_EMPTY")
    missing=sum(v is None for v in flags.values())
    return {"result_scope":"RECORDED_MEASUREMENT_SETTINGS","resource_name_match":True,
            "configured_flags":flags,"effective_flags_if_capture_accurate":effective,
            "explicit_flag_evidence":"NONE" if missing==len(flags) else "PARTIAL" if missing else "ALL_REPORTED",
            "missing_boolean_fields":missing,"query_parameter_presence":query_parameters,
            "page_changes_scope":"BROWSER_HISTORY_STATE_CHANGES_ONLY"}

def _rules(plan,pages):
    collection=STREAM_ROUTES[plan.operation]
    parent=plan.url.split("/v1alpha/",1)[1].split("?",1)[0]+"/"
    seen=set()
    orders=set()
    tokens=set()
    token=""
    terminal=False
    missing_orders=0
    for page in pages:
        if terminal:
            raise Blocked("TARGETED_PAGE_AFTER_END")
        response=_page(plan,page,token)
        token=response.get("nextPageToken","")
        page_digest(plan,token)
        if token in tokens:
            raise Blocked("TARGETED_REPEATED_TOKEN")
        if token:
            tokens.add(token)
        # Omitted lists can represent an empty protobuf field; no affirmative
        # completeness or zero claim without an explicit list.
        rows=response.get(collection)
        if not isinstance(rows,list) or len(rows)>200 or len(seen)+len(rows)>10000:
            raise Blocked("TARGETED_RULE_LIST_UNCONFIRMED")
        for rule in rows:
            _mapping(rule)
            name=rule.get("name")
            if (not isinstance(name,str) or not name.startswith(parent)
                or not re.fullmatch(r"[1-9][0-9]{0,19}",name[len(parent):])):
                raise Blocked("TARGETED_RESOURCE_MISMATCH")
            if name in seen:
                raise Blocked("TARGETED_DUPLICATE_RULE")
            seen.add(name)
            conditions=rule.get("eventConditions")
            mutations=rule.get("parameterMutations",[])
            _rule_shape(conditions,mutations,plan.operation=="ga4.event_edit_rules")
            if plan.operation=="ga4.event_create_rules":
                event=rule.get("destinationEvent")
                if (not isinstance(event,str) or len(event)>=40 or not EVENT.fullmatch(event)
                    or ("sourceCopyParameters" in rule and type(rule["sourceCopyParameters"]) is not bool)):
                    raise Blocked("TARGETED_INVALID_RULE_SHAPE")
            else:
                label=rule.get("displayName")
                if not isinstance(label,str) or not 1<=len(label)<=255:
                    raise Blocked("TARGETED_INVALID_RULE_SHAPE")
                order=rule.get("processingOrder")
                if "processingOrder" not in rule:
                    missing_orders+=1
                elif (not isinstance(order,str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}",order)
                      or int(order)>2**63-1):
                    raise Blocked("TARGETED_INVALID_RULE_ORDER")
                elif order in orders:
                    raise Blocked("TARGETED_DUPLICATE_RULE_ORDER")
                else:
                    orders.add(order)
        terminal=not bool(token)
    if not terminal:
        raise Blocked("TARGETED_CAPTURE_INCOMPLETE")
    return {"result_scope":"RECORDED_RULE_NAMES_AND_SHAPES","rule_count":len(seen),
            "pagination_status":"RECORDED_TERMINAL_TOKEN","missing_processing_orders":missing_orders,
            "rule_semantics_validated":False}

def _inspection(plan,response):
    r=_mapping(response.get("inspectionResult"))
    index=_mapping(r.get("indexStatusResult"))
    values={}
    for field,allowed in ENUMS.items():
        if field in index and (not isinstance(index[field],str) or index[field] not in allowed):
            raise Blocked("TARGETED_INVALID_INSPECTION_ENUM")
        values[field]=index.get(field)
    comparison={}
    for field in ("googleCanonical","userCanonical"):
        if field in index and (not isinstance(index[field],str) or len(index[field])>4096):
            raise Blocked("TARGETED_INVALID_INSPECTION_CANONICAL")
        comparison[field]="EXACT_MATCH" if index.get(field)==plan.body["inspectionUrl"] else (
            "DIFFERENT" if index.get(field) else "UNREPORTED")
    coverage=index.get("coverageState")
    if "coverageState" in index and (not isinstance(coverage,str) or len(coverage)>4096):
        raise Blocked("TARGETED_INVALID_INSPECTION_CONTEXT")
    return {"result_scope":"RECORDED_GOOGLE_INDEX_STATE","index_status":values,
            "canonical_comparison":comparison,"response_target_echo":"NOT_AVAILABLE",
            "last_crawl_time":_crawl_time(index),"coverage_state_present":"coverageState" in index,
            "coverage_state_nonempty":bool(coverage) if "coverageState" in index else None,
            "reported_sitemap_count":_reported_url_count(index,"sitemap"),
            "reported_referring_url_count":_reported_url_count(index,"referringUrls"),
            "context_count_scope":"REPORTED_LIST_ENTRIES_NOT_UNIQUE_OR_URL_VALIDATED",
            "live_http_status":"NOT_RUN","indexed_url_identity":"UNVERIFIED"}

def _page(plan,page,token=""):
    if (not isinstance(page,dict) or set(page)!={"request_sha256","response"}
        or page["request_sha256"]!=page_digest(plan,token)):
        raise Blocked("TARGETED_PAGE_REQUEST_MISMATCH")
    return _mapping(page["response"])

def _funnel_part(data,metrics,steps):
    data=_mapping(data)
    if "nextPageToken" in data:
        raise Blocked("TARGETED_UNEXPECTED_PAGINATION")
    _headers(data,"dimensionHeaders",("funnelStepName",))
    _headers(data,"metricHeaders",metrics)
    raw=data.get("rows")
    if not isinstance(raw,list) or len(raw)>len(steps):
        raise Blocked("TARGETED_FUNNEL_ROWS_UNCONFIRMED")
    by_step={}
    for row in raw:
        row=_mapping(row)
        label=_values(row,"dimensionValues",1)[0]
        if not isinstance(label,str) or label not in steps or label in by_step:
            raise Blocked("TARGETED_FUNNEL_STEP_MISMATCH")
        values={}
        for name,value in zip(metrics,_values(row,"metricValues",len(metrics))):
            if not isinstance(value,str):
                raise Blocked("TARGETED_INVALID_FUNNEL_METRIC")
            text,num=_number(value)
            if name in ("activeUsers","funnelStepAbandonments"):
                if not re.fullmatch(r"0|[1-9][0-9]{0,18}",text) or num>2**63-1:
                    raise Blocked("TARGETED_INVALID_FUNNEL_METRIC")
                values[name]=int(text)
            else:
                if num>1:
                    raise Blocked("TARGETED_INVALID_FUNNEL_METRIC")
                values[name]=text
        by_step[label]=values
    metadata=_mapping(data.get("metadata",{}))
    sampling=metadata.get("samplingMetadatas")
    if "samplingMetadatas" in metadata:
        if not isinstance(sampling,list) or len(sampling)>1:
            raise Blocked("TARGETED_INVALID_FUNNEL_METADATA")
        for item in sampling:
            item=_mapping(item)
            numbers=[item.get(k) for k in ("samplesReadCount","samplingSpaceSize")]
            if any(not isinstance(x,str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}",x) for x in numbers):
                raise Blocked("TARGETED_INVALID_FUNNEL_METADATA")
            if not 0<=int(numbers[0])<=int(numbers[1]) or int(numbers[1])==0:
                raise Blocked("TARGETED_INVALID_FUNNEL_METADATA")
    sampling_info=None
    if sampling:
        sampling_info={k:int(sampling[0][k]) for k in ("samplesReadCount","samplingSpaceSize")}
    return by_step, {"status":"SAMPLING_INDICATED" if sampling else "NO_SAMPLING_METADATA_REPORTED",
                     "recorded_counts":sampling_info}

def _funnel_review(plan,response):
    if response.get("kind")!="analyticsData#runFunnelReport":
        raise Blocked("TARGETED_FUNNEL_KIND_MISMATCH")
    steps=[f"{i+1}. {s['name']}" for i,s in enumerate(plan.body["funnel"]["steps"])]
    table_metrics=("activeUsers","funnelStepCompletionRate","funnelStepAbandonments","funnelStepAbandonmentRate")
    table,table_quality=_funnel_part(response.get("funnelTable"),table_metrics,steps)
    vis,vis_quality=_funnel_part(response.get("funnelVisualization"),("activeUsers",),steps)
    if set(table)!=set(vis) or any(table[k]["activeUsers"]!=vis[k]["activeUsers"] for k in table):
        raise Blocked("TARGETED_FUNNEL_SUBREPORT_MISMATCH")
    tolerance=Decimal("0.000001")
    for label,row in table.items():
        active=row["activeUsers"]
        abandoned=row["funnelStepAbandonments"]
        completion=Decimal(row["funnelStepCompletionRate"])
        abandonment=Decimal(row["funnelStepAbandonmentRate"])
        if abandoned>active:
            raise Blocked("TARGETED_FUNNEL_INCONSISTENT_METRICS")
        if label!=steps[-1]:
            if active and (abs(completion+abandonment-1)>tolerance or
                           abs(abandonment-Decimal(abandoned)/Decimal(active))>tolerance or
                           abs(completion-(1-Decimal(abandoned)/Decimal(active)))>tolerance):
                raise Blocked("TARGETED_FUNNEL_INCONSISTENT_METRICS")
            if not active and (completion!=0 or abandonment!=0):
                raise Blocked("TARGETED_FUNNEL_INCONSISTENT_METRICS")
    return {"result_scope":"RECORDED_FUNNEL_SUBREPORTS","steps":[
        {"step":i+1,"data_status":"RECORDED" if name in table else "UNREPORTED",
         "metrics":table.get(name)} for i,name in enumerate(steps)],
        "reported_steps":len(table),"table_sampling":table_quality,"visualization_sampling":vis_quality,
        "funnel_semantics_verified":False,"within_row_consistency":"CHECKED_NONTERMINAL_RATES_AND_ABANDONMENT_BOUNDS",
        "final_step_rate_relationship":"NOT_ASSERTED"}

def _reviews(plan,pages):
    from collections import Counter
    from urllib.parse import urlsplit
    prefix=urlsplit(plan.url).path.removeprefix("/v4/")+"/"
    seen=set(); tokens=set(); token=""; terminal=False; declared=None; average=None
    distribution=Counter(); replied=0
    for page in pages:
        if terminal:
            raise Blocked("TARGETED_PAGE_AFTER_END")
        response=_page(plan,page,token)
        token=response.get("nextPageToken","")
        page_digest(plan,token)
        if token and token in tokens:
            raise Blocked("TARGETED_REPEATED_TOKEN")
        if token: tokens.add(token)
        total=response.get("totalReviewCount")
        if type(total) is not int or not 0<=total<=5000 or declared is not None and declared!=total:
            raise Blocked("GBP_REVIEW_COUNT_MISMATCH_OR_LIMIT")
        declared=total
        raw_average=response.get("averageRating")
        if raw_average is None and total==0:
            current=None
        elif type(raw_average) not in (int,float) or not (1<=raw_average<=5):
            raise Blocked("GBP_INVALID_AVERAGE_RATING")
        else:
            current=float(raw_average)
        if average is not None and current!=average:
            raise Blocked("GBP_REVIEW_AVERAGE_CHANGED")
        average=current
        items=response.get("reviews",[] if total==0 else None)
        if not isinstance(items,list) or len(items)>50:
            raise Blocked("GBP_UNCONFIRMED_REVIEWS")
        for item in items:
            _mapping(item)
            name=item.get("name")
            ident=item.get("reviewId")
            if (not isinstance(ident,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}",ident)
                or name!=prefix+ident or ident in seen):
                raise Blocked("GBP_REVIEW_IDENTITY_MISMATCH")
            rating=item.get("starRating")
            if not isinstance(rating,str) or rating not in ("ONE","TWO","THREE","FOUR","FIVE"):
                raise Blocked("GBP_INVALID_REVIEW_RATING")
            seen.add(ident); distribution[rating]+=1
            if "reviewReply" in item:
                reply=_mapping(item["reviewReply"])
                if not isinstance(reply.get("comment"),str):
                    raise Blocked("GBP_INVALID_REPLY")
                replied+=1
        if len(seen)>total:
            raise Blocked("GBP_REVIEW_COUNT_MISMATCH_OR_LIMIT")
        terminal=not token
    if not terminal or len(seen)!=declared:
        raise Blocked("GBP_REVIEW_CAPTURE_INCOMPLETE")
    return {"result_scope":"REVIEW_RATINGS_AND_REPLY_COUNTS_ONLY","review_count":len(seen),
            "provider_reported_average_rating":average,"rating_distribution":dict(distribution),
            "reviews_with_reply":replied,"pagination_status":"RECORDED_TOTAL_MATCH",
            "reviewer_identity_exported":False,"comments_exported":False}

def review_capture(cfg,client,operation,capture,start=None,end=None):
    if (not isinstance(capture,dict) or set(capture)!={"schema_version","parameters","plan_sha256","pages"}
        or type(capture["schema_version"]) is not int or capture["schema_version"]!=1):
        raise Blocked("TARGETED_CAPTURE_INVALID")
    plan=targeted_plan(cfg,client,operation,capture["parameters"],start,end)
    if capture["plan_sha256"]!=plan.digest:
        raise Blocked("TARGETED_CAPTURE_PLAN_MISMATCH")
    pages=capture["pages"]
    if not isinstance(pages,list) or not 1<=len(pages)<=100:
        raise Blocked("TARGETED_PAGE_LIMIT")
    if operation=="gbp.reviews":
        summary=_reviews(plan,pages)
    elif operation in RULE_OPS:
        summary=_rules(plan,pages)
    else:
        if len(pages)!=1:
            raise Blocked("TARGETED_UNEXPECTED_PAGINATION")
        response=_page(plan,pages[0])
        if "nextPageToken" in response:
            raise Blocked("TARGETED_UNEXPECTED_PAGINATION")
        summary=(_measurement(plan,response) if operation=="ga4.enhanced_measurement" else
                 _inspection(plan,response) if operation=="gsc.url_inspection" else _funnel_review(plan,response))
    return {"status":"RECORDED_TARGETED_REVIEW","operation":operation,"plan_sha256":plan.digest,
            "pages":len(pages),**summary,"capture_origin":"OWNER_SUPPLIED_UNVERIFIED",
            "provider_identity":"UNVERIFIED","report_completeness":"UNVERIFIED",
            "import_compatibility":"NOT_RUN","live_read_allowed":False,"live_write_allowed":False}

def review_from_file(cfg,client,operation,filename,start=None,end=None):
    suffix,raw=_read_bound(filename)
    if suffix!=".json":
        raise Blocked("REPORT_CAPTURE_JSON_REQUIRED")
    try:
        capture=bounded_json_loads(raw)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("TARGETED_CAPTURE_INVALID") from None
    return {**review_capture(cfg,client,operation,capture,start,end),
            "capture_file_sha256":hashlib.sha256(raw).hexdigest(),
            "capture_integrity_scope":"LOCAL_BYTES_ONLY"}
