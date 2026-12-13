"""Owner-supplied local evidence review, never a provider call or live QA acceptance."""
import csv
import hashlib
import io
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from .core import Blocked, SLUG, valid_field
from .export_check import _read_json, MAX_BYTES
from .report_pages import _safe_cell, _write_new_csv
from .measurement import review as review_measurement
from .seo_evidence import review_lighthouse, review_html, safe_url
from .config_evidence import ROUTES as CONFIG_ROUTES, review as review_config_evidence

RESEARCH=frozenset(("research.autocomplete","research.people_also_ask","research.related_searches"))
CONSENT_CASES=frozenset(("initial","reject","accept","revoke"))
MEASUREMENT={
    "website.consent":("public_origin","BROWSER_TRACE",CONSENT_CASES),
    "website.conversion_qa":("public_origin","BROWSER_TRACE",None),
    "gtm.tag_assistant_test":("gtm_container_path","TAG_ASSISTANT",None),
    "gtm.consent_test":("gtm_container_path","TAG_ASSISTANT",CONSENT_CASES),
}
MP="ga4.measurement_protocol_validation"
SEO={"gsc.lighthouse":"LIGHTHOUSE_NAVIGATION", "gsc.rich_results":"HTML_SOURCE", "gsc.ai_readiness":"HTML_SOURCE"}
COMMERCE="commerce.product_contribution"
OPERATIONS=RESEARCH|frozenset(MEASUREMENT)|{MP,COMMERCE}|frozenset(SEO)|frozenset(CONFIG_ROUTES)
CODES=frozenset(("VALUE_INVALID","VALUE_REQUIRED","NAME_INVALID","NAME_RESERVED",
                 "VALUE_OUT_OF_BOUNDS","EXCEEDED_MAX_ENTITIES","NAME_DUPLICATED"))

def _text(value,limit):
    if (not isinstance(value,str) or not 1<=len(value)<=limit
        or not value.strip() or any(unicodedata.category(c) in ("Cc","Cs","Cf") for c in value)):
        raise Blocked("INVALID_EVIDENCE_TEXT")
    return value

def _timestamp(value):
    if not isinstance(value,str) or len(value)>40 or "T" not in value:
        raise Blocked("INVALID_EVIDENCE_TIME")
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None or dt>datetime.now(timezone.utc):
            raise ValueError()
    except (ValueError,OverflowError):
        raise Blocked("INVALID_EVIDENCE_TIME") from None

def _research(data,operation,observed_at,output):
    if not isinstance(data,dict) or set(data)!={"query","language","country","device","results"}:
        raise Blocked("INVALID_SEARCH_OBSERVATION")
    query=_text(data["query"],512)
    if (not isinstance(data["language"],str) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Z]{2})?",data["language"])
        or not isinstance(data["country"],str) or not re.fullmatch(r"[A-Z]{2}",data["country"])
        or data["device"] not in ("desktop","mobile")
        or not isinstance(data["results"],list) or len(data["results"])>200):
        raise Blocked("INVALID_SEARCH_OBSERVATION")
    seen=set(); safe=set(); kept=[]; duplicates=0; neutralized=0
    for item in data["results"]:
        value=" ".join(_text(item,1024).split())
        key=unicodedata.normalize("NFKC",value).casefold()
        if key in seen:
            duplicates+=1; continue
        seen.add(key)
        cell,changed=_safe_cell(value)
        if cell in safe:
            raise Blocked("EVIDENCE_CSV_COLLISION")
        safe.add(cell); kept.append(cell); neutralized+=int(changed)
    safe_query,changed=_safe_cell(query)
    buf=io.StringIO(newline=""); writer=csv.writer(buf,lineterminator="\r\n")
    writer.writerow(("source","observed_at","language","country","device","seed","observation_order","text"))
    for i,cell in enumerate(kept,1):
        writer.writerow((operation,observed_at,data["language"],data["country"],data["device"],safe_query,i,cell))
    blob=buf.getvalue().encode("utf-8")
    if output is not None: _write_new_csv(output,blob)
    return {"observation_count":len(data["results"]),"unique_observation_count":len(kept),
            "duplicates_removed":duplicates,"neutralized_observations":neutralized,
            "seed_neutralized":changed,"review_csv_sha256":hashlib.sha256(blob).hexdigest(),
            "search_volume":"NOT_MEASURED","ranking":"NOT_MEASURED",
            "artifact_status":"NEW_PRIVATE_REVIEW_CSV" if output is not None else "SUMMARY_ONLY"}

def _mp(data):
    if not isinstance(data,dict) or set(data)!={"validationMessages"}:
        raise Blocked("INVALID_MP_VALIDATION_RESPONSE")
    rows=data["validationMessages"]
    if not isinstance(rows,list) or len(rows)>1000:
        raise Blocked("INVALID_MP_VALIDATION_RESPONSE")
    counts=Counter()
    for item in rows:
        if not isinstance(item,dict) or set(item)!={"fieldPath","description","validationCode"}:
            raise Blocked("INVALID_MP_VALIDATION_MESSAGE")
        for k in ("fieldPath","description","validationCode"):
            _text(item[k],8192 if k=="description" else 1024)
        counts[item["validationCode"] if item["validationCode"] in CODES else "UNKNOWN_CODE"]+=1
    return {"validation_message_count":len(rows),"validation_code_counts":dict(counts),
            "recorded_response_status":"MESSAGES_PRESENT" if rows else "NO_MESSAGES_RECORDED",
            "credential_validation":"NOT_RUN","event_delivery":"NOT_RUN",
            "descriptions_exported":False,"field_paths_exported":False}

def _commerce(data, observed_at, output):
    """Review owner-declared product-period totals; not accounting or attribution verification."""
    fields=("sales_before_refunds_minor","refunds_minor","product_cost_minor",
            "shipping_handling_minor","payment_fees_minor","return_handling_minor","allocated_ads_minor")
    if not isinstance(data,dict) or set(data)!={"currency","minor_unit_scale","start","end","rows"}:
        raise Blocked("COMMERCE_SCHEMA")
    currency,scale=data["currency"],data["minor_unit_scale"]
    if (not isinstance(currency,str) or not re.fullmatch(r"[A-Z]{3}",currency)
        or type(scale) is not int or not 0<=scale<=3):
        raise Blocked("COMMERCE_CURRENCY")
    try:
        start,end=(date.fromisoformat(data[k]) for k in ("start","end"))
        if (start.isoformat()!=data["start"] or end.isoformat()!=data["end"]
            or start>end or (end-start).days>365 or end>datetime.fromisoformat(observed_at.replace("Z","+00:00")).date()):
            raise ValueError()
    except (TypeError,ValueError,OverflowError):
        raise Blocked("COMMERCE_PERIOD") from None
    rows=data["rows"]
    if not isinstance(rows,list) or not 1<=len(rows)<=2000:
        raise Blocked("COMMERCE_ROW_LIMIT")
    seen=set(); calculated=[]; missing=Counter()
    def subtract(value,*costs):
        return None if value is None or any(c is None for c in costs) else value-sum(costs)
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"product_key",*fields}:
            raise Blocked("COMMERCE_ROW_SCHEMA")
        key=row["product_key"]
        if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",key) or key in seen:
            raise Blocked("COMMERCE_DUPLICATE_OR_KEY")
        seen.add(key)
        vals=[row[k] for k in fields]
        for field,value in zip(fields,vals):
            if value is None: missing[field]+=1
            elif type(value) is not int or not 0<=value<=10**12:
                raise Blocked("COMMERCE_AMOUNT")
        sales,refunds,cost,shipping,fees,returns,ads=vals
        net=subtract(sales,refunds)
        gross=subtract(net,cost)
        before=subtract(gross,shipping,fees,returns)
        after=subtract(before,ads)
        calculated.append((key,*vals,net,gross,before,after))
    labels=(*fields,"net_revenue_minor","gross_profit_minor",
            "contribution_before_ads_minor","contribution_after_ads_minor")
    totals={}
    coverage={}
    for i,label in enumerate(labels,1):
        values=[row[i] for row in calculated if row[i] is not None]
        coverage[label]=len(values)
        totals[label]=sum(values) if len(values)==len(calculated) else None
    result={"currency_declared":currency,"minor_unit_scale":scale,
            "start":start.isoformat(),"end":end.isoformat(),"product_count":len(calculated),
            "missing_value_counts":dict(missing),"known_product_counts":coverage,
            "totals_minor":totals,"negative_contribution_products":sum(row[-1] is not None and row[-1]<0 for row in calculated),
            "financial_reconciliation":"NOT_RUN","ad_allocation":"OWNER_DECLARED_ONLY",
            "overheads_and_tax":"NOT_INCLUDED","net_profit":"NOT_MEASURED",
            "artifact_status":"SUMMARY_ONLY"}
    if output is not None:
        buf=io.StringIO(newline="")
        writer=csv.writer(buf,lineterminator="\r\n")
        writer.writerow(("product_key",*labels))
        for row in calculated:
            cell,_=_safe_cell(row[0])
            writer.writerow((cell,*("" if value is None else value for value in row[1:])))
        blob=buf.getvalue().encode("utf-8")
        _write_new_csv(output,blob)
        result.update(artifact_status="NEW_PRIVATE_REVIEW_CSV",review_csv_sha256=hashlib.sha256(blob).hexdigest())
    return result


def review(cfg,client,operation,filename,output=None):
    if operation not in OPERATIONS or not isinstance(client,str) or not SLUG.fullmatch(client) or client not in cfg["clients"]:
        raise Blocked("INVALID_EVIDENCE_ROUTE")
    envelope,raw=_read_json(filename, required_code="INVALID_EVIDENCE_FILE",
        invalid_code="INVALID_EVIDENCE_FILE", max_bytes=MAX_BYTES if operation in SEO else 1024*1024)
    if (not isinstance(envelope,dict) or set(envelope)!={"schema_version","operation","client","target","source","observed_at","data"}
        or type(envelope["schema_version"]) is not int or envelope["schema_version"]!=1
        or envelope["operation"]!=operation or envelope["client"]!=client):
        raise Blocked("INVALID_EVIDENCE_ENVELOPE")
    _timestamp(envelope["observed_at"])
    if operation in RESEARCH:
        field,source=None,"GOOGLE_SEARCH_MANUAL"
    elif operation==COMMERCE:
        field,source="public_origin","OWNER_PRODUCT_COST_AGGREGATES"
    elif operation in CONFIG_ROUTES:
        field,source=CONFIG_ROUTES[operation]
    elif operation in SEO:
        field,source="public_origin",SEO[operation]
    elif operation==MP:
        field,source="ga4_property_id","MP_DEBUG_RESPONSE"
    else:
        field,source,_=MEASUREMENT[operation]
    target=cfg["clients"][client].get(field) if field else None
    if field: valid_field(field,target)
    if envelope["target"]!=target or envelope["source"]!=source:
        raise Blocked("EVIDENCE_SCOPE_MISMATCH")
    if operation in RESEARCH:
        summary=_research(envelope["data"],operation,envelope["observed_at"],output)
    elif operation==COMMERCE:
        summary=_commerce(envelope["data"],envelope["observed_at"],output)
    elif output is not None and operation!="gsc.insights":
        raise Blocked("EVIDENCE_SUMMARY_ONLY")
    elif operation in CONFIG_ROUTES:
        summary=review_config_evidence(operation,envelope["data"],cfg["clients"][client],output)
    elif operation in SEO:
        data=envelope["data"]
        if not isinstance(data,dict):
            raise Blocked("INVALID_SEO_CAPTURE")
        if operation=="gsc.lighthouse":
            if set(data)!={"url","device","report"}:
                raise Blocked("INVALID_SEO_CAPTURE")
            url=data["url"]
        else:
            url=data.get("url")
        if safe_url(url)[:2]!=safe_url(target)[:2]:
            raise Blocked("EVIDENCE_SCOPE_MISMATCH")
        summary=review_lighthouse(data["report"],url,data["device"]) if operation=="gsc.lighthouse" else review_html(data,url)
        # Wrapper is authoritative for status; neither projection proves source authenticity.
        summary.pop("status",None)
    elif operation==MP:
        summary=_mp(envelope["data"])
    else:
        result=review_measurement(envelope["data"])
        cases=MEASUREMENT[operation][2]
        if operation=="website.conversion_qa":
            checks=[x for x in result["checks"] if x["case"] not in CONSENT_CASES]
        else:
            checks=[x for x in result["checks"] if cases is None or x["case"] in cases]
        summary={"mode":result["mode"],"checks":checks,
                 "counts":{status:sum(x["status"]==status for x in checks) for status in ("MATCH","MISMATCH","NOT_RUN")}}
    return {"status":"LOCAL_EVIDENCE_REVIEWED","operation":operation,
            "capture_file_sha256":hashlib.sha256(raw).hexdigest(),"source_binding":"OWNER_DECLARED_ONLY",
            "provider_status":"NOT_RUN","independent_qa":"NOT_RUN","evidence_completeness":"UNVERIFIED",
            "live_read_allowed":False,"live_write_allowed":False,**summary}
