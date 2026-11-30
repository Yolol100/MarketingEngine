"""Bounded offline assembly of recorded GA4/GSC report pages.

The capture is owner-supplied, not an authenticated provider receipt.
No credentials, network, automated retries or release of live operations.
"""
import csv
import hashlib
import io
import os
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from datetime import date
from decimal import Decimal, InvalidOperation

from .core import Blocked, private_path
from .export_check import _read_json
from .local_exports import SENSITIVE, _bound_path, _directory_stamp, _unsafe
from .report_plans import GA4, GSC, report_plan

MAX_PAGES = 101
MAX_ROWS = 100000
MAX_CELL = 16384
MAX_OUTPUT = 16 * 1024 * 1024
REPORTS_WITH_PAGES = frozenset(GA4) | frozenset(GSC)
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?")

def _number(value, *, signed=False):
    if isinstance(value, bool) or not isinstance(value,(str,int,float)):
        raise Blocked("INVALID_REPORT_NUMBER")
    text=str(value)
    magnitude=text[1:] if signed and text.startswith("-") else text
    if len(text)>80 or not NUMBER.fullmatch(magnitude):
        raise Blocked("INVALID_REPORT_NUMBER")
    try:
        n=Decimal(text)
        if not n.is_finite() or (n<0 and not signed) or n.adjusted()>100 or n.adjusted()<-100:
            raise Blocked("INVALID_REPORT_NUMBER")
    except InvalidOperation:
        raise Blocked("INVALID_REPORT_NUMBER") from None
    return text,n

def _dimension(value):
    if not isinstance(value,str) or len(value)>MAX_CELL or "\x00" in value:
        raise Blocked("INVALID_REPORT_DIMENSION")
    # Prevent encoding failures, including unpaired Unicode surrogates.
    try:
        value.encode("utf-8",errors="strict")
    except UnicodeError:
        raise Blocked("INVALID_REPORT_DIMENSION") from None
    return value

def _safe_cell(value):
    # Neutralize potentially executable spreadsheet text. The CSV is review
    # output, not a lossless or provider-import-compatible artifact.
    stripped=value.lstrip()
    if stripped.startswith(("=","+","-","@")) or (
        value and ord(value[0])<32) or (
        stripped and stripped[0] in "\uff1d\uff0b\uff0d\uff20"):
        return "'"+value, True
    return value, False

def _headers(response,key,expected):
    rows=response.get(key)
    if not isinstance(rows,list) or any(not isinstance(x,dict) for x in rows):
        raise Blocked("REPORT_HEADER_MISMATCH")
    if [x.get("name") for x in rows]!=list(expected):
        raise Blocked("REPORT_HEADER_MISMATCH")

def _values(row,key,count):
    values=row.get(key)
    if not isinstance(values,list) or len(values)!=count or any(
        not isinstance(x,dict) or "value" not in x for x in values):
        raise Blocked("INVALID_REPORT_ROW")
    return [x["value"] for x in values]

def _ga4_metadata(response):
    metadata=response.get("metadata",{})
    if not isinstance(metadata,dict):
        raise Blocked("INVALID_REPORT_METADATA")
    flags=[]
    for k in ("subjectToThresholding","dataLossFromOtherRow"):
        if k in metadata and type(metadata[k]) is not bool:
            raise Blocked("INVALID_REPORT_METADATA")
        flags.append(metadata.get(k))
    sampling=metadata.get("samplingMetadatas")
    if "samplingMetadatas" in metadata and (not isinstance(sampling,list) or
            any(not isinstance(x,dict) for x in sampling)):
        raise Blocked("INVALID_REPORT_METADATA")
    flags.append(bool(sampling) if sampling is not None else None)
    if any(x is True for x in flags):
        return "LIMITATION_INDICATED"
    if any(x is None for x in flags):
        return "UNCONFIRMED"
    return "NO_LISTED_FLAGS"

def page_request_digest(plan,offset):
    if plan.operation not in REPORTS_WITH_PAGES or type(offset) is not int or not 0<=offset<=MAX_ROWS:
        raise Blocked("INVALID_REPORT_OFFSET")
    body=dict(plan.body)
    if plan.operation in GA4:
        body["offset"]=str(offset)
    else:
        body["startRow"]=offset
    return replace(plan,body=body).digest

def _append_csv(output,buf,writer,row):
    buf.seek(0)
    buf.truncate(0)
    writer.writerow(row)
    encoded=buf.getvalue().encode("utf-8")
    if len(output)+len(encoded)>MAX_OUTPUT:
        raise Blocked("REPORT_OUTPUT_LIMIT")
    output.extend(encoded)

def assemble(cfg,client,operation,start,end,capture):
    if operation not in REPORTS_WITH_PAGES:
        raise Blocked("UNSUPPORTED_PAGED_REPORT")
    plan=report_plan(cfg,client,operation,start,end)
    if (not isinstance(capture,dict) or set(capture)!={"schema_version","plan_sha256","pages"}
        or type(capture["schema_version"]) is not int or capture["schema_version"]!=2
        or capture["plan_sha256"]!=plan.digest):
        raise Blocked("REPORT_CAPTURE_PLAN_MISMATCH")
    pages=capture["pages"]
    if not isinstance(pages,list) or not 1<=len(pages)<=MAX_PAGES:
        raise Blocked("REPORT_PAGE_LIMIT")
    ga4=operation in GA4
    if ga4:
        dimensions,metrics=GA4[operation]
        limit=int(plan.body["limit"])
    else:
        dimensions=tuple(plan.body["dimensions"])
        metrics=("clicks","impressions","ctr") if plan.body["type"] in ("discover","googleNews") else ("clicks","impressions","ctr","position")
        limit=plan.body["rowLimit"]
    row_count=0
    keys=set()
    safe_keys=set()
    output=bytearray()
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\r\n")
    revenue=operation=="ga4.revenue_daily"
    currency=None
    _append_csv(output,buf,writer,tuple(dimensions)+tuple(metrics)+(("report_currency",) if revenue else ()))
    expected_total=None
    terminal=False
    qualities=[]
    neutralized=0
    for page in pages:
        if terminal:
            raise Blocked("REPORT_PAGE_AFTER_END")
        if (not isinstance(page,dict) or set(page)!={"offset","request_sha256","response"}
            or type(page["offset"]) is not int or page["offset"]!=row_count):
            raise Blocked("REPORT_OFFSET_MISMATCH")
        if page["request_sha256"]!=page_request_digest(plan,page["offset"]):
            raise Blocked("REPORT_PAGE_REQUEST_MISMATCH")
        response=page["response"]
        if not isinstance(response,dict) or "error" in response:
            raise Blocked("INVALID_REPORT_RESPONSE")
        # v1beta runReport and Search Analytics use offset/startRow.
        if "nextPageToken" in response and response["nextPageToken"]!="":
            raise Blocked("UNEXPECTED_REPORT_PAGINATION")
        raw_rows=response.get("rows")
        if ga4 and "rows" not in response and type(response.get("rowCount")) is int and response["rowCount"]==0 and row_count==0:
            raw_rows=[]
        if not isinstance(raw_rows,list) or len(raw_rows)>limit:
            raise Blocked("UNCONFIRMED_REPORT_ROWS")
        if row_count+len(raw_rows)>MAX_ROWS:
            raise Blocked("REPORT_ROW_LIMIT")
        if ga4:
            _headers(response,"dimensionHeaders",dimensions)
            _headers(response,"metricHeaders",metrics)
            total=response.get("rowCount")
            if type(total) is not int or total<0 or total>MAX_ROWS:
                raise Blocked("INVALID_REPORT_ROW_COUNT")
            if expected_total is not None and expected_total!=total:
                raise Blocked("REPORT_ROW_COUNT_CHANGED")
            expected_total=total
            if total<row_count or len(raw_rows)!=min(limit,total-row_count):
                raise Blocked("INCOMPLETE_REPORT_PAGE")
            qualities.append(_ga4_metadata(response))
            if revenue:
                metadata=response.get("metadata",{})
                reported=metadata.get("currencyCode")
                if reported is not None and (not isinstance(reported,str) or not re.fullmatch(r"[A-Z]{3}",reported)):
                    raise Blocked("GA4_INVALID_REPORT_CURRENCY")
                if raw_rows and reported is None:
                    raise Blocked("GA4_REPORT_CURRENCY_MISSING")
                if currency is not None and reported!=currency:
                    raise Blocked("GA4_REPORT_CURRENCY_CHANGED")
                currency=reported
                restriction=metadata.get("schemaRestrictionResponse",{})
                if not isinstance(restriction,dict) or restriction.get("activeMetricRestrictions",[])!=[]:
                    raise Blocked("GA4_REVENUE_ACCESS_RESTRICTED")
                if metadata.get("dataTruncationReasons"):
                    qualities.append("LIMITATION_INDICATED")
        for raw in raw_rows:
            if not isinstance(raw,dict):
                raise Blocked("INVALID_REPORT_ROW")
            if ga4:
                d=tuple(_dimension(x) for x in _values(raw,"dimensionValues",len(dimensions)))
                numbers=[_number(x,signed=revenue and metric in ("purchaseRevenue","totalRevenue"))
                         for metric,x in zip(metrics,_values(raw,"metricValues",len(metrics)))]
                if revenue:
                    try:
                        day=date(int(d[0][:4]),int(d[0][4:6]),int(d[0][6:])).isoformat()
                        if not re.fullmatch(r"[0-9]{8}",d[0]) or not start<=day<=end:
                            raise ValueError()
                    except ValueError:
                        raise Blocked("REPORT_DATE_OUTSIDE_WINDOW") from None
                    if any(not re.fullmatch(r"0|[1-9][0-9]{0,18}",x[0]) or x[1]>2**63-1 for x in numbers[:2]):
                        raise Blocked("INVALID_ECOMMERCE_QUANTITY")
                if operation=="ga4.ecommerce" and any(not re.fullmatch(r"0|[1-9][0-9]{0,18}",x[0]) or x[1]>2**63-1 for x in numbers):
                    raise Blocked("INVALID_ECOMMERCE_QUANTITY")
            else:
                if not isinstance(raw.get("keys"),list) or len(raw["keys"])!=len(dimensions):
                    raise Blocked("INVALID_REPORT_ROW")
                d=tuple(_dimension(x) for x in raw["keys"])
                if any(k not in raw for k in metrics):
                    raise Blocked("INVALID_REPORT_ROW")
                numbers=[_number(raw[k]) for k in metrics]
                if numbers[0][1]>numbers[1][1] or numbers[2][1]>1:
                    raise Blocked("INVALID_GSC_METRIC_RANGE")
                if "date" in dimensions:
                    day=d[dimensions.index("date")]
                    try:
                        if date.fromisoformat(day).isoformat()!=day or not start<=day<=end:
                            raise ValueError()
                    except ValueError:
                        raise Blocked("REPORT_DATE_OUTSIDE_WINDOW") from None
            if d in keys:
                raise Blocked("DUPLICATE_REPORT_KEY")
            keys.add(d)
            safe=[]
            for cell in d:
                cell,changed=_safe_cell(cell)
                safe.append(cell)
                neutralized+=int(changed)
            safe_key=tuple(safe)
            if safe_key in safe_keys:
                raise Blocked("CSV_NEUTRALIZATION_COLLISION")
            safe_keys.add(safe_key)
            _append_csv(output,buf,writer,safe_key+tuple(x[0] for x in numbers)+((currency,) if revenue else ()))
            row_count+=1
        terminal=(row_count==expected_total) if ga4 else (len(raw_rows)<limit)
    if not terminal:
        raise Blocked("REPORT_PAGES_INCOMPLETE")
    quality=("LIMITATION_INDICATED" if "LIMITATION_INDICATED" in qualities else
             "UNCONFIRMED" if "UNCONFIRMED" in qualities else "NO_LISTED_FLAGS") if ga4 else "TOP_ROWS_ONLY"
    blob=bytes(output)
    return blob, {"status":"RECORDED_REPORT_ASSEMBLED","operation":operation,
                  "plan_sha256":plan.digest,"rows":row_count,"pages":len(pages),
                  "pagination_status":"RECORDED_ROW_COUNT_MATCH" if ga4 else "RECORDED_TERMINAL_PAGE",
                  "report_quality":quality,"formula_cells_neutralized":neutralized,
                  "csv_sha256":hashlib.sha256(blob).hexdigest(),
                  "provider_identity":"UNVERIFIED","capture_origin":"OWNER_SUPPLIED_UNVERIFIED","request_binding":"DECLARED_PAGE_DIGESTS_ONLY",
                  "report_completeness":"UNVERIFIED","import_compatibility":"NOT_RUN",
                  "live_read_allowed":False,"live_write_allowed":False}

def _write_new_csv(filename,blob):
    return _write_new_artifact(filename,blob,suffix=".csv")

def _write_new_artifact(filename,blob,*,suffix):
    if suffix not in (".csv", ".json"):
        raise Blocked("INVALID_REPORT_OUTPUT")
    path=private_path(filename,must_exist=False)
    if path.suffix.lower()!=suffix or SENSITIVE.search(path.name):
        raise Blocked("INVALID_REPORT_OUTPUT")
    parent=path.parent
    before=_directory_stamp(parent)[:2]
    try:
        path.lstat()
    except FileNotFoundError:
        pass
    else:
        raise Blocked("REPORT_OUTPUT_EXISTS")
    temp=None
    identity=None
    published=False
    try:
        fd,name=tempfile.mkstemp(prefix="me-report-",suffix=".part",dir=parent)
        temp=Path(name)
        with os.fdopen(fd,"w+b") as stream:
            info=os.fstat(stream.fileno())
            identity=(info.st_dev,info.st_ino)
            _bound_path(stream,temp)
            if _unsafe(info) or _directory_stamp(parent)[:2]!=before:
                raise Blocked("REPORT_OUTPUT_UNSAFE")
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
            stream.seek(0)
            if stream.read(len(blob)+1)!=blob:
                raise Blocked("REPORT_OUTPUT_READBACK_MISMATCH")
            _bound_path(stream,temp)
            if _unsafe(os.fstat(stream.fileno())):
                raise Blocked("REPORT_OUTPUT_UNSAFE")
        info=temp.lstat()
        if (_unsafe(info) or (info.st_dev,info.st_ino)!=identity or
            info.st_size!=len(blob) or _directory_stamp(parent)[:2]!=before or
            private_path(temp)!=temp):
            raise Blocked("REPORT_OUTPUT_UNSAFE")
        # Windows rename fails if destination exists. POSIX link publishes a
        # fully written file exclusively; the temporary name is then removed.
        # Owner-controlled, quiescent directories only; no ACL/race guarantee.
        if os.name=="nt":
            os.rename(temp,path)
            published=True
            temp=None
        else:
            os.link(temp,path,follow_symlinks=False)
            published=True
            if _directory_stamp(parent)[:2]!=before:
                raise Blocked("REPORT_OUTPUT_UNSAFE")
            info=temp.lstat()
            if (info.st_dev,info.st_ino)!=identity:
                raise Blocked("REPORT_OUTPUT_UNSAFE")
            temp.unlink()
            temp=None
        flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)
        with os.fdopen(os.open(path,flags),"rb") as stream:
            _bound_path(stream,path)
            info=os.fstat(stream.fileno())
            if (_unsafe(info) or (info.st_dev,info.st_ino)!=identity or
                _directory_stamp(parent)[:2]!=before or stream.read(len(blob)+1)!=blob or
                private_path(path)!=path or (path.lstat().st_dev,path.lstat().st_ino)!=identity):
                raise Blocked("REPORT_OUTPUT_READBACK_MISMATCH")
    except Blocked:
        if published:
            raise Blocked("REPORT_OUTPUT_PUBLISHED_UNCONFIRMED") from None
        raise
    except FileExistsError:
        if published:
            raise Blocked("REPORT_OUTPUT_PUBLISHED_UNCONFIRMED") from None
        raise Blocked("REPORT_OUTPUT_EXISTS") from None
    except OSError:
        if published:
            raise Blocked("REPORT_OUTPUT_PUBLISHED_UNCONFIRMED") from None
        raise Blocked("REPORT_OUTPUT_WRITE_FAILED") from None
    finally:
        # Only clean our staging name when the recorded identity still matches.
        # Never delete/replace the final destination on errors.
        if temp is not None and identity is not None:
            try:
                info=temp.lstat()
                if (_directory_stamp(parent)[:2]==before and
                    (info.st_dev,info.st_ino)==identity and private_path(temp)==temp):
                    temp.unlink()
            except (OSError,Blocked):
                pass

def _replay_recorded_pages(pages, derive, collect):
    """Consume only the recorded pages bound to each derived request."""
    index=0
    def replay(plan,cursor):
        nonlocal index
        if index>=len(pages):
            raise Blocked("REPORT_PAGES_INCOMPLETE")
        page=pages[index]; index+=1
        if (not isinstance(page,dict) or set(page)!={"request_sha256","response"} or
            page["request_sha256"]!=derive(plan,cursor).digest):
            raise Blocked("REPORT_PAGE_REQUEST_MISMATCH")
        return page["response"]
    result=collect(replay)
    if index!=len(pages):
        raise Blocked("REPORT_PAGE_AFTER_END")
    return result

def export_recorded_report(cfg,client,operation,start,end,capture_path,output_path=None):
    capture,_=_read_json(capture_path, required_code="REPORT_CAPTURE_JSON_REQUIRED",
        invalid_code="INVALID_REPORT_CAPTURE")
    blob,result=assemble(cfg,client,operation,start,end,capture)
    if output_path is not None:
        _write_new_csv(output_path,blob)
    return {**result,"artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output_path else "PREVIEW_ONLY"}