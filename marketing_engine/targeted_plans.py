"""Offline, explicit-target request planning. No provider transport."""
import re
from .core import Blocked, RequestPlan, valid_field, valid_http_url, validate_dates, bounded_json_loads
from .export_check import _read_bound

STREAM_ROUTES={
    "ga4.enhanced_measurement":"enhancedMeasurementSettings",
    "ga4.event_create_rules":"eventCreateRules",
    "ga4.event_edit_rules":"eventEditRules",
}
TARGETED_REPORTS=frozenset(STREAM_ROUTES)|{"ga4.funnel","gsc.url_inspection","gbp.reviews"}
SIMPLE_PATH=re.compile(r"/[A-Za-z0-9._~/-]*")
EVENT=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")

def _target(cfg,client,field):
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    mapping=cfg["clients"][client]
    if field not in mapping:
        raise Blocked("TARGET_NOT_CONFIGURED")
    target=mapping[field]
    valid_field(field,target)
    return target

def _simple_url(value):
    if not isinstance(value,str) or len(value)>2048:
        raise Blocked("INVALID_INSPECTION_URL")
    p=valid_http_url(value)
    # Conservative subset: refuse query strings, fragments, encoded paths,
    # ports, noncanonical authority and ambiguous path normalization.
    if (p.netloc!=p.hostname or not p.path or not SIMPLE_PATH.fullmatch(p.path)
            or "//" in p.path or any(x in (".","..") for x in p.path.split("/"))
            or "?" in value or "#" in value or "%" in value):
        raise Blocked("INVALID_INSPECTION_URL")
    if value!=p.scheme+"://"+p.netloc+p.path:
        raise Blocked("INVALID_INSPECTION_URL")
    return p

def _inspection(target,value):
    p=_simple_url(value)
    if target.startswith("sc-domain:"):
        host=target[len("sc-domain:"):]
        if p.hostname!=host and not p.hostname.endswith("."+host):
            raise Blocked("INSPECTION_OUTSIDE_PROPERTY")
    else:
        base=_simple_url(target)
        if not base.path.endswith("/"):
            raise Blocked("INSPECTION_PREFIX_REQUIRES_TRAILING_SLASH")
        if p.scheme!=base.scheme or p.netloc!=base.netloc or not p.path.startswith(base.path):
            raise Blocked("INSPECTION_OUTSIDE_PROPERTY")
    return {"inspectionUrl":value,"siteUrl":target,"languageCode":"en-US"}

def _funnel(params,start,end):
    validate_dates(start,end,True)
    if set(params)!={"event_names","is_open","direct","within_seconds"}:
        raise Blocked("INVALID_FUNNEL_PARAMETERS")
    names=params["event_names"]
    direct=params["direct"]
    duration=params["within_seconds"]
    if (not isinstance(names,list) or not 2<=len(names)<=10
        or any(not isinstance(n,str) or not EVENT.fullmatch(n) for n in names)
        or type(params["is_open"]) is not bool or not isinstance(direct,list)
        or len(direct)!=len(names)-1 or any(type(v) is not bool for v in direct)
        or not isinstance(duration,list) or len(duration)!=len(names)-1
        or any(v is not None and (type(v) is not int or not 1<=v<=30*86400) for v in duration)):
        raise Blocked("INVALID_FUNNEL_PARAMETERS")
    steps=[]
    for i,name in enumerate(names):
        step={"name":f"Step {i+1}","filterExpression":{"funnelEventFilter":{"eventName":name}}}
        if i:
            step["isDirectlyFollowedBy"]=direct[i-1]
            if duration[i-1] is not None:
                step["withinDurationFromPriorStep"]=str(duration[i-1])+"s"
        steps.append(step)
    return {"dateRanges":[{"startDate":start,"endDate":end}],
            "funnel":{"isOpenFunnel":params["is_open"],"steps":steps},
            "funnelVisualizationType":"STANDARD_FUNNEL","limit":"100",
            "returnPropertyQuota":True}

def targeted_plan(cfg,client,operation,params,start=None,end=None):
    if operation not in TARGETED_REPORTS:
        raise Blocked("UNSUPPORTED_TARGETED_REPORT")
    if not isinstance(params,dict):
        raise Blocked("INVALID_TARGET_PARAMETERS")
    if operation=="gbp.reviews":
        validate_dates(start,end,False)
        target=_target(cfg,client,"gbp_location_id")
        if set(params)!={"account_id"} or not isinstance(params["account_id"],str) or not re.fullmatch(r"[1-9][0-9]{0,19}",params["account_id"]):
            raise Blocked("INVALID_GBP_ACCOUNT_ID")
        return RequestPlan(operation,"gbp",client,target,"GET",
            f"https://mybusiness.googleapis.com/v4/accounts/{params['account_id']}/locations/{target}/reviews?pageSize=50",None)
    if operation in STREAM_ROUTES:
        validate_dates(start,end,False)
        target=_target(cfg,client,"ga4_property_id")
        if set(params)!={"stream_id"} or not isinstance(params["stream_id"],str) or not re.fullmatch(r"[1-9][0-9]{0,19}",params["stream_id"]):
            raise Blocked("INVALID_STREAM_ID")
        url=f"https://analyticsadmin.googleapis.com/v1alpha/properties/{target}/dataStreams/{params['stream_id']}/{STREAM_ROUTES[operation]}"
        if operation!="ga4.enhanced_measurement":
            url+="?pageSize=200"
        return RequestPlan(operation,"ga4",client,target,"GET",url,None)
    if operation=="ga4.funnel":
        target=_target(cfg,client,"ga4_property_id")
        body=_funnel(params,start,end)
        return RequestPlan(operation,"ga4",client,target,"POST",
                           f"https://analyticsdata.googleapis.com/v1alpha/properties/{target}:runFunnelReport",
                           body,start,end)
    validate_dates(start,end,False)
    target=_target(cfg,client,"gsc_property")
    if set(params)!={"inspection_url"}:
        raise Blocked("INVALID_TARGET_PARAMETERS")
    body=_inspection(target,params["inspection_url"])
    return RequestPlan(operation,"gsc",client,target,"POST",
                       "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",body)

def targeted_preview(cfg,client,operation,params,start=None,end=None):
    plan=targeted_plan(cfg,client,operation,params,start,end)
    limitations=["Offline first-request plan; no provider request, result or export.",
                 "Owner authorization, provider access and current API compatibility are unverified."]
    if operation in STREAM_ROUTES:
        limitations.append("Explicit stream ID is structurally bound to the property, not independently verified as its web stream.")
        if operation!="ga4.enhanced_measurement":
            limitations.append("Only the selected stream's first list request; other settings and pagination remain unverified.")
    elif operation=="gbp.reviews":
        limitations.append("Verified owned location required. Account ID is explicit; account ownership is not independently confirmed. Review counts/ratings/reply presence only; no reviewer identities or comments are returned.")
    elif operation=="ga4.funnel":
        limitations.append("Owner-supplied event sequence and semantics; no confirmation events exist or represent a booking. User funnel, not session/event-count totals; do not sum chunks.")
    else:
        limitations.append("Inspection of Google's indexed URL state, not a live HTTP/404 test, bulk index report or proof of canonical identity.")
    return {**plan.preview(),"status":"TARGETED_PLAN_ONLY","provider_access":"NOT_RUN",
            "collection_command":"read-parameterized","collection_runtime":"BLOCKED_PENDING_RELEASE",
            "export_status":"NOT_RUN","live_read_allowed":False,
            "target_verification":"UNVERIFIED","limitations":limitations}

def targeted_from_file(cfg,client,operation,filename,start=None,end=None):
    suffix,raw=_read_bound(filename)
    if suffix!=".json" or len(raw)>16384:
        raise Blocked("TARGET_PARAMETERS_JSON_REQUIRED")
    try:
        params=bounded_json_loads(raw)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("INVALID_TARGET_PARAMETERS") from None
    return targeted_preview(cfg,client,operation,params,start,end)
