"""Bounded fixed report collection; default runtime remains hard-disabled."""
from dataclasses import replace
from urllib.parse import urlsplit, urlencode
from decimal import Decimal
from .core import Blocked, stop_requested, MAX_RESPONSE, SLUG, audit, load_config
from .report_plans import REPORTS, GA4, GSC, report_plan
from .ads_report_plans import ADS_REPORTS
from .ads_pages import assemble_ads, MAX_PAGES as ADS_MAX_PAGES, _token
from .report_pages import assemble, MAX_PAGES, MAX_ROWS, _write_new_csv
from .extra_pages import OPTIONAL_REPORTS, TOKEN_LISTS, SNAPSHOTS, assemble_optional, project
from . import transport

COLLECTABLE = frozenset(GA4) | frozenset(GSC) | frozenset(ADS_REPORTS) | OPTIONAL_REPORTS
assert COLLECTABLE == REPORTS
MAX_CAPTURE_BYTES = 32 * 1024 * 1024
HOSTS = {"ads":{"googleads.googleapis.com"},
         "ga4":{"analyticsdata.googleapis.com","analyticsadmin.googleapis.com"},
         "gsc":{"www.googleapis.com"}, "pagespeed":{"www.googleapis.com"},
         "crux":{"chromeuxreport.googleapis.com"},
         "gbp":{"businessprofileperformance.googleapis.com","mybusinessbusinessinformation.googleapis.com","mybusinessplaceactions.googleapis.com"},
         "merchant":{"merchantapi.googleapis.com"}, "youtube":{"youtubeanalytics.googleapis.com","www.googleapis.com"}}

def derive_page(base, cursor):
    """Only protocol-specific cursor fields may change; never follow response URLs."""
    op=base.operation
    if op in GA4 or op in GSC or op=="youtube.performance":
        if type(cursor) is not int or not 0<=cursor<=MAX_ROWS:
            raise Blocked("INVALID_REPORT_OFFSET")
        if op=="youtube.performance":
            return replace(base,url=base.url+"&"+urlencode({"startIndex":cursor+1,"maxResults":100,"sort":"day"}))
        body=dict(base.body)
        if op in GA4:
            body["offset"]=str(cursor)
        else:
            body["startRow"]=cursor
        return replace(base,body=body)
    if op in ADS_REPORTS or op in TOKEN_LISTS:
        token=_token(cursor)
        if not token:
            return base
        if base.method=="POST":
            return replace(base,body={**base.body,"pageToken":token})
        return replace(base,url=base.url+"&"+urlencode({"pageToken":token}))
    if op in SNAPSHOTS and cursor is None:
        return base
    raise Blocked("INVALID_REPORT_CURSOR")

def verify_base(base):
    if base.operation not in COLLECTABLE or not isinstance(base.client,str) or not SLUG.fullmatch(base.client):
        raise Blocked("ENDPOINT_BLOCKED")
    field={"ads":"ads_customer_id","ga4":"ga4_property_id","gsc":"gsc_property",
           "pagespeed":"public_origin","crux":"public_origin","gbp":"gbp_location_id",
           "merchant":"merchant_account_id","youtube":"youtube_channel_id"}.get(base.provider)
    if not field:
        raise Blocked("ENDPOINT_BLOCKED")
    mapping={field:base.target}
    if base.login_customer_id is not None:
        mapping["ads_login_customer_id"]=base.login_customer_id
    expected=report_plan({"clients":{base.client:mapping}},base.client,base.operation,base.start,base.end)
    if expected!=base:
        raise Blocked("ENDPOINT_BLOCKED")

def collect(cfg,client,operation,start,end,get_page,*,before_page=lambda:None):
    """Collect in memory using a caller-supplied transport, then validate/assemble.
    No credentials, writes, or network implementation in this pure orchestration.
    """
    base=report_plan(cfg,client,operation,start,end)
    if operation not in COLLECTABLE:
        raise Blocked("UNSUPPORTED_REPORT")
    verify_base(base)
    offset_mode=operation in GA4 or operation in GSC or operation=="youtube.performance"
    token_mode=operation in ADS_REPORTS or operation in TOKEN_LISTS
    cursor=0 if offset_mode else "" if token_mode else None
    seen=set(); captures=[]; responses=[]; total=0; size=0; expected=None
    page_limit=ADS_MAX_PAGES if operation in ADS_REPORTS else MAX_PAGES
    for _ in range(page_limit):
        before_page()
        page=derive_page(base,cursor)
        response=get_page(base,cursor)
        before_page()
        if not isinstance(response,dict) or "error" in response:
            raise Blocked("INVALID_REPORT_RESPONSE")
        # No unbounded accumulation. Transport already caps each raw response.
        # Decimal values are accepted from the transport for Ads precision.
        import json
        try:
            n=len(json.dumps(response,ensure_ascii=True,allow_nan=False,
                             default=lambda v: str(v) if isinstance(v,Decimal) else _bad_json()).encode("ascii"))
        except (ValueError,TypeError,RecursionError,OverflowError):
            raise Blocked("INVALID_REPORT_RESPONSE") from None
        size+=n
        if n>MAX_RESPONSE or size>MAX_CAPTURE_BYTES:
            raise Blocked("REPORT_CAPTURE_LIMIT")
        terminal=True
        if operation in GA4 or operation in GSC:
            rows=response.get("rows")
            if operation in GA4 and "rows" not in response and response.get("rowCount")==0:
                rows=[]
            limit=int(base.body["limit"]) if operation in GA4 else base.body["rowLimit"]
            if not isinstance(rows,list) or len(rows)>limit or response.get("nextPageToken"):
                raise Blocked("UNCONFIRMED_REPORT_ROWS")
            captures.append({"offset":cursor,"request_sha256":page.digest,"response":response})
            total+=len(rows)
            if operation in GA4:
                declared=response.get("rowCount")
                if type(declared) is not int or not total<=declared<=MAX_ROWS or (
                    expected is not None and declared!=expected) or len(rows)!=min(limit,declared-cursor):
                    raise Blocked("INCOMPLETE_REPORT_PAGE")
                expected=declared; terminal=total==declared
            else:
                terminal=len(rows)<limit
            cursor=total
        elif token_mode:
            token=_token(response.get("nextPageToken",""))
            if token and token in seen:
                raise Blocked("REPORT_PAGE_TOKEN_REPEATED")
            if token:
                seen.add(token)
            if operation in ADS_REPORTS:
                captures.append({"request_sha256":page.digest,"response":response})
                rows=response.get("results")
                if "results" not in response and response.get("totalResultsCount")=="0" and not token:
                    rows=[]
                if not isinstance(rows,list) or len(rows)>10000 or (token and len(rows)!=10000):
                    raise Blocked("UNCONFIRMED_REPORT_ROWS")
                total+=len(rows)
            else:
                _,values=project(base,response); total+=len(values); responses.append(response)
            terminal=not token; cursor=token
        else:
            if response.get("nextPageToken"):
                raise Blocked("UNEXPECTED_REPORT_PAGINATION")
            _,values=project(base,response); total+=len(values); responses.append(response)
            if operation=="youtube.performance":
                terminal=len(values)<100
                cursor=total
        if total>MAX_ROWS:
            raise Blocked("REPORT_ROW_LIMIT")
        if terminal:
            break
    else:
        raise Blocked("REPORT_PAGE_LIMIT")
    before_page()
    if operation in ADS_REPORTS or operation in GA4 or operation in GSC:
        ads=operation in ADS_REPORTS
        capture={"schema_version":1 if ads else 2,"plan_sha256":base.digest,"pages":captures}
        assembler=assemble_ads if ads else assemble
        blob,result=assembler(cfg,client,operation,start,end,capture)
    else:
        blob,result=assemble_optional(base,responses)
    return blob,{**result,"status":"REPORT_COLLECTED","capture_origin":"CALLER_SUPPLIED_TRANSPORT",
                 "request_binding":"DERIVED_FIXED_PAGE_REQUESTS","provider_identity":"UNVERIFIED",
                 "provider_status":"NOT_RUN","live_read_allowed":False,"live_write_allowed":False}

def _bad_json():
    raise TypeError("non-JSON value")

def fetch_report_page(base,cursor,credential):
    verify_base(base)
    page=derive_page(base,cursor)
    host=urlsplit(page.url).netloc
    if host not in HOSTS[base.provider]:
        raise Blocked("ENDPOINT_BLOCKED")
    return transport._send_verified(page,host,credential,
                                    parse_float=Decimal if base.provider=="ads" else float)

def execute_report(config_path,client,operation,start,end,confirm,output_path=None):
    """Real CLI route; no injection, no fallback; gated before credentials."""
    path,cfg=load_config(config_path)
    base=report_plan(cfg,client,operation,start,end)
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
    audit(path,base,"REPORT_STARTED")
    try:
        check_stop()
        credential=transport.get_credential(base)
        blob,result=collect(cfg,client,operation,start,end,
            lambda plan,cursor:fetch_report_page(plan,cursor,credential),before_page=check_stop)
        check_stop()
        if output_path is not None:
            _write_new_csv(output_path,blob)
    except Blocked:
        audit(path,base,"REPORT_BLOCKED")
        raise
    except Exception:
        audit(path,base,"REPORT_FAILED")
        raise Blocked("REPORT_FAILED") from None
    audit(path,base,"REPORT_RETURNED")
    return {**result,"status":"REPORT_RETURNED","capture_origin":"DIRECT_PROVIDER_TRANSPORT",
            "provider_status":"RESPONSE_RETURNED_NOT_INDEPENDENT_QA",
            "artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output_path else "PREVIEW_ONLY"}

def export_optional_capture(cfg,client,operation,start,end,capture_path,output_path=None):
    from .export_check import _read_bound
    from .core import bounded_json_loads
    if operation not in OPTIONAL_REPORTS:
        raise Blocked("UNSUPPORTED_OPTIONAL_REPORT")
    suffix,raw=_read_bound(capture_path)
    if suffix!=".json":
        raise Blocked("REPORT_CAPTURE_JSON_REQUIRED")
    try:
        capture=bounded_json_loads(raw)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("INVALID_REPORT_CAPTURE") from None
    base=report_plan(cfg,client,operation,start,end)
    if (not isinstance(capture,dict) or set(capture)!={"schema_version","plan_sha256","pages"} or
        type(capture["schema_version"]) is not int or capture["schema_version"]!=1 or
        capture["plan_sha256"]!=base.digest or not isinstance(capture["pages"],list) or
        not 1<=len(capture["pages"])<=MAX_PAGES):
        raise Blocked("REPORT_CAPTURE_PLAN_MISMATCH")
    index=0
    def replay(plan,cursor):
        nonlocal index
        if index>=len(capture["pages"]):
            raise Blocked("REPORT_PAGES_INCOMPLETE")
        page=capture["pages"][index]; index+=1
        if (not isinstance(page,dict) or set(page)!={"request_sha256","response"} or
            page["request_sha256"]!=derive_page(plan,cursor).digest):
            raise Blocked("REPORT_PAGE_REQUEST_MISMATCH")
        return page["response"]
    blob,result=collect(cfg,client,operation,start,end,replay)
    if index!=len(capture["pages"]):
        raise Blocked("REPORT_PAGE_AFTER_END")
    if output_path is not None:
        _write_new_csv(output_path,blob)
    return {**result,"status":"RECORDED_OPTIONAL_REPORT_ASSEMBLED",
            "capture_origin":"OWNER_SUPPLIED_UNVERIFIED","request_binding":"DECLARED_PAGE_DIGESTS_ONLY",
            "artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output_path else "PREVIEW_ONLY"}
