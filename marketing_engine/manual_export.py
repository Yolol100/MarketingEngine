"""Owner-operated official UI export intake; never automate sign-in or import."""
import csv
import hashlib
import io
import zipfile
import zlib
from .core import Blocked, SLUG, sha, valid_field, validate_dates, bounded_json_loads
from .export_check import _read_bound, _text, _zip, MAX_COLUMNS
from .local_exports import SENSITIVE
from .report_pages import MAX_ROWS, _append_csv, _dimension, _safe_cell, _write_new_csv
from .gtm_compare import _binding, _sections, _tag_diagnostics, _canonical

GSC_HELP="https://support.google.com/webmasters/answer/12919797"
LINK_HELP="https://support.google.com/webmasters/answer/9049606"
ADS_HELP="https://support.google.com/google-ads/answer/2404176"
GTM_HELP="https://support.google.com/tagmanager/answer/6106997"
ROUTES={}
for name,screen in {
    "crawl_stats":"Settings > Crawl stats > Open report > native export when available",
    "index_pages":"Page indexing",
    "index_reasons":"Page indexing > select reason and examples",
    "https":"HTTPS",
    "cwv_mobile":"Core Web Vitals > Mobile",
    "cwv_desktop":"Core Web Vitals > Desktop",
    "breadcrumbs":"Breadcrumbs enhancement report, when available",
}.items():
    ROUTES["gsc."+name]=("gsc_property","snapshot",("csv","zip"),screen,GSC_HELP)
for name,screen in {
    "external_top_pages":"Links > External links > Top linked pages",
    "internal_top_pages":"Links > Internal links > Top linked pages",
    "top_sites":"Links > Top linking sites",
    "top_link_text":"Links > Top linking text",
    "latest_links":"Links > Export external links > Latest links",
    "sample_links":"Links > Export external links > More sample links",
}.items():
    ROUTES["gsc."+name]=("gsc_property","snapshot",("csv","zip"),screen,LINK_HELP)
ROUTES.update({
    "gsc.ai_search":("gsc_property","period",("csv","zip"),"Generative AI performance > Search > native export when available",GSC_HELP),
    "gsc.ai_discover":("gsc_property","period",("csv","zip"),"Generative AI performance > Discover > native export when available",GSC_HELP),
    "ads.auction_insights":("ads_customer_id","period",("csv",),"Insights and reports > Auction insights, when available",ADS_HELP),
    "ads.editor_csv":("ads_customer_id","snapshot",("csv",),"Ads Editor > Account > Export (selected scope or whole account)","https://support.google.com/google-ads/editor/answer/38657"),
    "gtm.live_export":("gtm_container_path","snapshot",("json",),"Admin > Export Container > choose published version > Download",GTM_HELP),
    "gtm.workspace_export":("gtm_container_path","snapshot",("json",),"Admin > Export Container > choose workspace > Download",GTM_HELP),
    "research.trends":(None,"period",("csv",),"Google Trends Explore > selected chart > Download","https://support.google.com/trends/answer/4365538"),
})
OPERATIONS=frozenset(ROUTES)
MAX_TABLES=32
MAX_TABLE_BYTES=8*1024*1024

def _scope(cfg,client,operation,start,end,selection):
    if operation not in ROUTES or not isinstance(client,str) or not SLUG.fullmatch(client) or client not in cfg["clients"]:
        raise Blocked("MANUAL_ROUTE_OR_CLIENT_INVALID")
    field,kind,formats,screen,source=ROUTES[operation]
    if not isinstance(selection,str) or not 1<=len(selection)<=512 or any(ord(c)<32 for c in selection):
        raise Blocked("MANUAL_SELECTION_REQUIRED")
    validate_dates(start,end,kind=="period")
    target=None
    if field:
        target=cfg["clients"][client].get(field)
        valid_field(field,target)
    binding={"operation":operation,"client":client,"target":target,"start":start,"end":end,"selection":selection}
    return binding,formats,screen,source

def preview(cfg,client,operation,start,end,selection):
    binding,formats,screen,source=_scope(cfg,client,operation,start,end,selection)
    return {"status":"MANUAL_EXPORT_WORKFLOW_READY","operation":operation,"scope_sha256":sha(binding),
            "accepted_formats":list(formats),"screen":screen,"official_help":source,
            "steps":["Owner opens authorized Google account and checks exact target, dates, filters and selection.",
                     "Export the current report using the native download control; if unavailable, stop.",
                     "Keep the original local file; create a matching manifest with its SHA-256 and explicit table layout.",
                     "Run review-manual-export on the original and manifest; review warnings before use."],
            "interpretation_limits":(["Report availability and native export are property dependent.",
                "Exports can truncate rows or represent unavailable values as zeros; do not infer complete coverage or AI rankings."]
                if operation in ("gsc.ai_search","gsc.ai_discover","gsc.crawl_stats") else []),
            "provider_status":"NOT_RUN","report_completeness":"UNVERIFIED",
            "live_read_allowed":False,"live_write_allowed":False}

def _table(raw,spec):
    if (not isinstance(spec,dict) or set(spec)!={"header_row","end_row","headers","delimiter","key_columns"}):
        raise Blocked("MANUAL_TABLE_SCHEMA_INVALID")
    header=spec["headers"]; h=spec["header_row"]; e=spec["end_row"]; keys=spec["key_columns"]
    if (type(h) is not int or not 1<=h<=100 or type(e) is not int or not h<=e<=MAX_ROWS+100
        or e-h>MAX_ROWS or not isinstance(header,list) or not 1<=len(header)<=MAX_COLUMNS
        or any(not isinstance(x,str) or not x.strip() or len(x)>512 for x in header)
        or len(set(header))!=len(header) or spec["delimiter"] not in (",",";","\t")
        or not isinstance(keys,list) or not keys or any(not isinstance(k,str) or k not in header for k in keys)
        or len(set(keys))!=len(keys)):
        raise Blocked("MANUAL_TABLE_SCHEMA_INVALID")
    if len(raw)>MAX_TABLE_BYTES:
        raise Blocked("MANUAL_TABLE_TOO_LARGE")
    positions=[header.index(k) for k in keys]
    seen=set(); safe_identities={}; duplicates=0; missing=0; changed=0; data_rows=0; total=0
    output=bytearray(); buf=io.StringIO(newline=""); writer=csv.writer(buf,lineterminator="\r\n")
    def emit(row):
        nonlocal changed
        cells=[]
        for value in row:
            value,neutralized=_safe_cell(_dimension(value))
            cells.append(value); changed+=int(neutralized)
        _append_csv(output,buf,writer,cells)
    try:
        content=_text(raw)
        if "\x00" in content:
            raise Blocked("INVALID_CSV")
        for total,row in enumerate(csv.reader(io.StringIO(content,newline=""),delimiter=spec["delimiter"],strict=True),1):
            if total>MAX_ROWS+100 or len(row)>MAX_COLUMNS:
                raise Blocked("EXPORT_STRUCTURE_LIMIT")
            if total==h:
                if row!=header:
                    raise Blocked("MANUAL_HEADER_MISMATCH")
                emit(row)
            elif h<total<=e:
                if len(row)!=len(header):
                    raise Blocked("MANUAL_ROW_WIDTH_MISMATCH")
                identity=tuple(row[i] for i in positions)
                missing+=int(any(not x.strip() for x in identity))
                duplicates+=int(identity in seen)
                seen.add(identity)
                safe_identity=tuple(_safe_cell(v)[0] for v in identity)
                if safe_identity in safe_identities and safe_identities[safe_identity]!=identity:
                    raise Blocked("CSV_NEUTRALIZATION_COLLISION")
                safe_identities[safe_identity]=identity
                emit(row); data_rows+=1
    except (UnicodeError,csv.Error):
        raise Blocked("INVALID_CSV") from None
    if total<e:
        raise Blocked("MANUAL_TABLE_TRUNCATED")
    blob=bytes(output)
    return blob,{"rows":data_rows,"duplicate_declared_keys":duplicates,"blank_declared_keys":missing,
                 "formula_cells_neutralized":changed,"excluded_rows":h-1+total-e,
                 "review_csv_sha256":hashlib.sha256(blob).hexdigest()}

def review(cfg,client,operation,manifest_path,export_path,output=None):
    suffix,raw=_read_bound(manifest_path)
    if suffix!=".json" or len(raw)>128*1024:
        raise Blocked("MANUAL_MANIFEST_REQUIRED")
    try:
        m=bounded_json_loads(raw)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("MANUAL_MANIFEST_INVALID") from None
    if (not isinstance(m,dict) or set(m)!={"schema_version","operation","target","start","end","selection","scope_sha256","export_sha256","tables"}
        or type(m["schema_version"]) is not int or m["schema_version"]!=1 or m["operation"]!=operation):
        raise Blocked("MANUAL_MANIFEST_INVALID")
    binding,formats,_,_=_scope(cfg,client,operation,m["start"],m["end"],m["selection"])
    if m["target"]!=binding["target"] or m["scope_sha256"]!=sha(binding):
        raise Blocked("MANUAL_SCOPE_MISMATCH")
    suffix,data=_read_bound(export_path)
    if suffix[1:] not in formats or hashlib.sha256(data).hexdigest()!=m["export_sha256"]:
        raise Blocked("MANUAL_EXPORT_HASH_OR_FORMAT_MISMATCH")
    tables=m["tables"]
    if not isinstance(tables,dict) or len(tables)>MAX_TABLES:
        raise Blocked("MANUAL_TABLE_SCHEMA_INVALID")
    results=[]; blob=None; diagnostics=None
    if suffix==".csv":
        if set(tables)!={""}:
            raise Blocked("MANUAL_TABLE_SCHEMA_INVALID")
        blob,result=_table(data,tables[""])
        results.append(result)
    elif suffix==".zip":
        if output is not None:
            raise Blocked("MANUAL_ZIP_SUMMARY_ONLY")
        try:
            _zip(data,False)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members=[x for x in archive.infolist() if not x.is_dir()]
                if not 1<=len(members)<=MAX_TABLES or {x.filename for x in members}!=set(tables):
                    raise Blocked("MANUAL_ZIP_MEMBER_SCOPE_MISMATCH")
                if sum(x.file_size for x in members)>32*1024*1024:
                    raise Blocked("MANUAL_ZIP_TOTAL_LIMIT")
                for item in members:
                    if not item.filename.lower().endswith(".csv") or SENSITIVE.search(item.filename) or item.file_size>MAX_TABLE_BYTES:
                        raise Blocked("MANUAL_ZIP_MEMBER_UNSUPPORTED")
                _zip(data,True)
                for item in members:
                    with archive.open(item) as stream:
                        member=stream.read(MAX_TABLE_BYTES+1)
                    if len(member)!=item.file_size:
                        raise Blocked("MANUAL_ZIP_MEMBER_LENGTH_MISMATCH")
                    _,r=_table(member,tables[item.filename]);results.append(r)
        except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,NotImplementedError,zlib.error,EOFError):
            raise Blocked("INVALID_OR_UNREADABLE_EXPORT") from None
    else:
        if tables or output is not None:
            raise Blocked("MANUAL_GTM_SUMMARY_ONLY")
        try:
            v=bounded_json_loads(data)
        except (ValueError,UnicodeError,RecursionError):
            raise Blocked("INVALID_GTM_EXPORT") from None
        if not isinstance(v,dict) or type(v.get("exportFormatVersion")) is not int or v["exportFormatVersion"]!=2 or not isinstance(v.get("containerVersion"),dict):
            raise Blocked("GTM_EXPORT_FORMAT_UNSUPPORTED")
        _canonical(v)
        version=v["containerVersion"]
        account,container,_=_binding(version,binding["target"])
        sections=_sections(version,account,container)
        diagnostics={"section_counts":{k:len(x) if x is not None else None for k,x in sections.items()},
                     **_tag_diagnostics(sections)}
    if output is not None:
        _write_new_csv(output,blob)
    return {"status":"MANUAL_EXPORT_REVIEWED","operation":operation,"scope_sha256":sha(binding),
            "export_sha256":hashlib.sha256(data).hexdigest(),"manifest_sha256":hashlib.sha256(raw).hexdigest(),
            "tables":results,"gtm_diagnostics":diagnostics,"target_binding":"DECLARED_AND_GTM_RESOURCE_CHECKED" if diagnostics else "OWNER_DECLARED_ONLY",
            "provider_status":"NOT_RUN","report_identity":"UNVERIFIED","report_period":"OWNER_DECLARED_ONLY",
            "report_completeness":"UNVERIFIED","import_compatibility":"NOT_RUN",
            "artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output else "PREVIEW_ONLY",
            "live_read_allowed":False,"live_write_allowed":False}
