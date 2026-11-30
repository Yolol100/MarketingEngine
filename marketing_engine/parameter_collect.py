"""Fixed parameterized Google report execution; real network remains release-gated."""
import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from urllib.parse import urlencode,urlsplit
from .core import Blocked, stop_requested, MAX_RESPONSE, SLUG, audit, bounded_json_loads, load_config
from .export_check import _read_bound
from .planning import OPERATIONS as PLANNING, plan as planning_plan
from .planning_results import assemble_planning
from .targeted_plans import TARGETED_REPORTS, targeted_plan
from .targeted_review import PAGED_TARGETS, review_capture
from .report_pages import _write_new_csv, MAX_ROWS
from .report_collect import MAX_CAPTURE_BYTES, _bad_json
from .ads_pages import _token
from . import transport

OPERATIONS=PLANNING|TARGETED_REPORTS
PAGED=PAGED_TARGETS|{"ads.keyword_ideas","ads.change_history"}
HOSTS={"ads":{"googleads.googleapis.com"},
       "ga4":{"analyticsdata.googleapis.com","analyticsadmin.googleapis.com"},
       "gsc":{"searchconsole.googleapis.com"},"gbp":{"mybusiness.googleapis.com"}}
MAX_PAGES=100

def build(cfg,client,operation,params,start=None,end=None):
    if not isinstance(client,str) or not SLUG.fullmatch(client):
        raise Blocked("INVALID_CLIENT")
    if operation in PLANNING:
        if start is not None or end is not None:
            raise Blocked("UNEXPECTED_DATE_RANGE")
        return planning_plan(cfg,client,operation,params)
    if operation in TARGETED_REPORTS:
        return targeted_plan(cfg,client,operation,params,start,end)
    raise Blocked("UNSUPPORTED_PARAMETERIZED_REPORT")

def page_plan(base,token):
    token=_token(token)
    if not token:
        return base
    if base.operation not in PAGED:
        raise Blocked("UNEXPECTED_REPORT_PAGINATION")
    if base.operation in PAGED_TARGETS:
        return replace(base,url=base.url+"&"+urlencode({"pageToken":token}))
    return replace(base,body={**base.body,"pageToken":token})

def fetch_page(cfg,client,operation,params,start,end,base,token,credential):
    # A caller cannot substitute arbitrary endpoints, queries, bodies or accounts.
    if build(cfg,client,operation,params,start,end)!=base:
        raise Blocked("ENDPOINT_BLOCKED")
    page=page_plan(base,token)
    host=urlsplit(page.url).netloc
    if host not in HOSTS[base.provider]:
        raise Blocked("ENDPOINT_BLOCKED")
    return transport._send_verified(page,host,credential,
             parse_float=Decimal if base.provider=="ads" else float)

def collect(cfg,client,operation,params,start,end,get_page,*,before_page=lambda:None):
    base=build(cfg,client,operation,params,start,end)
    pages=[]; responses=[]; seen_tokens=set(); token=""; size=0; total=0
    limit=MAX_PAGES if operation in PAGED else 1
    for _ in range(limit):
        before_page()
        page=page_plan(base,token)
        response=get_page(base,token)
        before_page()
        if not isinstance(response,dict) or "error" in response:
            raise Blocked("INVALID_REPORT_RESPONSE")
        try:
            n=len(json.dumps(response,ensure_ascii=True,allow_nan=False,
                  default=lambda x:str(x) if isinstance(x,Decimal) else _bad_json()).encode("ascii"))
        except (ValueError,TypeError,RecursionError,OverflowError):
            raise Blocked("INVALID_REPORT_RESPONSE") from None
        size+=n
        if n>MAX_RESPONSE or size>MAX_CAPTURE_BYTES:
            raise Blocked("REPORT_CAPTURE_LIMIT")
        next_token=_token(response.get("nextPageToken",""))
        if next_token and operation not in PAGED:
            raise Blocked("UNEXPECTED_REPORT_PAGINATION")
        if next_token in seen_tokens:
            raise Blocked("REPORT_PAGE_TOKEN_REPEATED")
        if next_token:
            seen_tokens.add(next_token)
        if operation in ("ads.keyword_ideas","ads.keyword_history","ads.change_history"):
            items=response.get("results")
            if items is None and not next_token and "results" not in response:
                items=[] # assembler requires explicit zero evidence
            if not isinstance(items,list) or len(items)>(10000 if operation=="ads.change_history" else 1000):
                raise Blocked("PLANNING_UNCONFIRMED_RESULTS")
            total+=len(items)
            if total>MAX_ROWS or operation=="ads.change_history" and (total>10000 or total==10000 and next_token):
                raise Blocked("REPORT_ROW_LIMIT")
        pages.append({"request_sha256":page.digest,"response":response})
        responses.append(response)
        if not next_token:
            break
        token=next_token
    else:
        raise Blocked("REPORT_PAGE_LIMIT")
    before_page()
    if operation in PLANNING:
        blob,result=assemble_planning(base,responses)
    else:
        capture={"schema_version":1,"parameters":params,"plan_sha256":base.digest,"pages":pages}
        result=review_capture(cfg,client,operation,capture,start,end)
        blob=None
    return blob,{**result,"status":"PARAMETERIZED_REPORT_COLLECTED",
                 "capture_origin":"CALLER_SUPPLIED_TRANSPORT","provider_identity":"UNVERIFIED",
                 "provider_status":"NOT_RUN","request_binding":"DERIVED_FIXED_PAGE_REQUESTS",
                 "live_read_allowed":False,"live_write_allowed":False}

def load_json(path,max_bytes,*,parse_float=float):
    suffix,raw=_read_bound(path)
    if suffix!=".json" or len(raw)>max_bytes:
        raise Blocked("PARAMETERIZED_JSON_REQUIRED")
    try:
        return bounded_json_loads(raw,parse_float=parse_float),hashlib.sha256(raw).hexdigest()
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("INVALID_PARAMETERIZED_JSON") from None

def execute(config_path,client,operation,parameters,start,end,confirm,output=None):
    path,cfg=load_config(config_path)
    params,_=load_json(parameters,256*1024 if operation in PLANNING else 16384)
    base=build(cfg,client,operation,params,start,end)
    if output is not None and operation not in PLANNING:
        raise Blocked("TARGETED_SUMMARY_ONLY")
    if cfg["live_reads_enabled"] is not True:
        raise Blocked("LIVE_READS_DISABLED")
    def check_stop():
        if stop_requested(path):
            raise Blocked("READS_STOPPED")
        if not transport.REAL_TRANSPORT_RELEASED:
            raise Blocked("LIVE_RUNTIME_NOT_RELEASED")
    check_stop()
    if confirm!=base.digest:
        raise Blocked("PLAN_MISMATCH")
    audit(path,base,"PARAMETERIZED_REPORT_STARTED")
    try:
        check_stop()
        credential=transport.get_credential(base)
        blob,result=collect(cfg,client,operation,params,start,end,
             lambda plan,token:fetch_page(cfg,client,operation,params,start,end,plan,token,credential),
             before_page=check_stop)
        check_stop()
        if output is not None:
            _write_new_csv(output,blob)
    except Blocked:
        audit(path,base,"PARAMETERIZED_REPORT_BLOCKED")
        raise
    except Exception:
        audit(path,base,"PARAMETERIZED_REPORT_FAILED")
        raise Blocked("REPORT_FAILED") from None
    audit(path,base,"PARAMETERIZED_REPORT_RETURNED")
    return {**result,"status":"PARAMETERIZED_REPORT_RETURNED",
             "capture_origin":"DIRECT_PROVIDER_TRANSPORT","provider_status":"RESPONSE_RETURNED_NOT_INDEPENDENT_QA",
             "artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output else "SUMMARY_OR_PREVIEW_ONLY"}

def export_recorded_planning(cfg,client,operation,capture_path,output=None):
    if operation not in PLANNING:
        raise Blocked("PLANNING_UNSUPPORTED")
    capture,sha=load_json(capture_path,MAX_CAPTURE_BYTES,parse_float=Decimal)
    if (not isinstance(capture,dict) or set(capture)!={"schema_version","parameters","plan_sha256","pages"}
        or type(capture["schema_version"]) is not int or capture["schema_version"]!=1
        or not isinstance(capture["pages"],list) or not 1<=len(capture["pages"])<=MAX_PAGES):
        raise Blocked("PLANNING_INVALID_CAPTURE")
    params=capture["parameters"]
    base=build(cfg,client,operation,params)
    if capture["plan_sha256"]!=base.digest:
        raise Blocked("PLAN_MISMATCH")
    index=0
    def replay(plan,token):
        nonlocal index
        if index>=len(capture["pages"]):
            raise Blocked("REPORT_PAGES_INCOMPLETE")
        p=capture["pages"][index]; index+=1
        if not isinstance(p,dict) or set(p)!={"request_sha256","response"} or p["request_sha256"]!=page_plan(plan,token).digest:
            raise Blocked("REPORT_PAGE_REQUEST_MISMATCH")
        return p["response"]
    blob,result=collect(cfg,client,operation,params,None,None,replay)
    if index!=len(capture["pages"]):
        raise Blocked("REPORT_PAGE_AFTER_END")
    if output is not None:
        _write_new_csv(output,blob)
    return {**result,"status":"RECORDED_PLANNING_REPORT_ASSEMBLED",
                 "capture_origin":"OWNER_SUPPLIED_UNVERIFIED","request_binding":"DECLARED_PAGE_DIGESTS_ONLY",
                 "capture_file_sha256":sha,"capture_integrity_scope":"LOCAL_BYTES_ONLY",
                 "artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output else "PREVIEW_ONLY"}
