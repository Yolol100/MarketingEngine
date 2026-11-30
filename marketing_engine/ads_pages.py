"""Offline Google Ads v26 recorded Search report assembly, no API calls."""
import csv
import hashlib
import io
import re
from datetime import date
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from .ads_report_plans import ADS_REPORTS, CHANNEL_REPORTS
from .core import Blocked, bounded_json_loads
from .export_check import _read_bound
from .report_plans import report_plan
from .report_pages import MAX_ROWS, MAX_OUTPUT, _append_csv, _dimension, _safe_cell, _write_new_csv

PAGE_SIZE=10000
MAX_PAGES=11
TOKEN_LIMIT=8192
NUMBER=re.compile(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?")
ABSENT=object()

# Fixed v26 resource path layouts; conservative same-customer-only subset.
ID_PATTERN=r"(?:[1-9][0-9]{0,18})"
ENUM_PATTERN=r"(?:[A-Z][A-Z0-9_]{0,79}|[0-9]{1,10})"
OPAQUE_PATTERN=r"(?:[A-Za-z0-9_=-]{1,8192})"
LAYOUTS={
    "customer":("",()),
    "conversionAction":("conversionActions",("id",)),
    "customerConversionGoal":("customerConversionGoals",("enum","enum")),
    "campaignConversionGoal":("campaignConversionGoals",("id","enum","enum")),
    "audience":("audiences",("id",)),
    "experiment":("experiments",("id",)),
    "campaign":("campaigns",("id",)),
    "adGroup":("adGroups",("id",)),
    "adGroupAd":("adGroupAds",("id","id")),
    "adGroupCriterion":("adGroupCriteria",("id","id")),
    "campaignCriterion":("campaignCriteria",("id","id")),
    "keywordView":("keywordViews",("id","id")),
    "searchTermView":("searchTermViews",("id","id","opaque")),
    "geographicView":("geographicViews",("id","enum")),
    "customerAsset":("customerAssets",("id","enum")),
    "campaignAsset":("campaignAssets",("id","id","enum")),
    "adGroupAsset":("adGroupAssets",("id","id","enum")),
    "sharedSet":("sharedSets",("id",)),
    "sharedCriterion":("sharedCriteria",("id","id")),
    "campaignSharedSet":("campaignSharedSets",("id","id")),
    "campaignBudget":("campaignBudgets",("id",)),
    "recommendation":("recommendations",("opaque",)),
    "asset":("assets",("id",)),
}
ID_FIELDS={"audience.id","customer.id","campaign.id","adGroup.id","adGroupAd.ad.id",
           "adGroupCriterion.criterionId","campaignCriterion.criterionId",
           "sharedCriterion.criterionId","geographicView.countryCriterionId"}
NONNEGATIVE_INTS={"metrics.controlImpressions","metrics.controlClicks","metrics.impressions","metrics.clicks","campaignBudget.amountMicros",
                  "campaignBudget.totalAmountMicros","campaignBudget.referenceCount","sharedSet.memberCount"}
BOOL_FIELDS={"customer.manager","customer.testAccount","campaignBudget.explicitlyShared","conversionAction.primaryForGoal","customerConversionGoal.biddable","campaignConversionGoal.biddable"}
REFERENCE_FIELDS={
    "campaign.campaignBudget":"campaignBudget",
    "campaignConversionGoal.campaign":"campaign",
    "customerAsset.asset":"asset","campaignAsset.asset":"asset",
    "campaignAsset.campaign":"campaign","adGroupAsset.asset":"asset",
    "adGroupAsset.adGroup":"adGroup","sharedCriterion.sharedSet":"sharedSet",
    "campaignSharedSet.campaign":"campaign","campaignSharedSet.sharedSet":"sharedSet",
}
# Field/tuple-index relationships known from the fixed resource layouts.
BINDINGS={
    "customer":(("customer.id",-1),),
    "audience":(("audience.id",0),),
    "campaign":(("campaign.id",0),),
    "adGroup":(("adGroup.id",0),),
    "adGroupAd":(("adGroup.id",0),("adGroupAd.ad.id",1)),
    "adGroupCriterion":(("adGroup.id",0),("adGroupCriterion.criterionId",1)),
    "campaignCriterion":(("campaign.id",0),("campaignCriterion.criterionId",1)),
    "keywordView":(("adGroup.id",0),("adGroupCriterion.criterionId",1)),
    "searchTermView":(("campaign.id",0),("adGroup.id",1)),
    "geographicView":(("geographicView.countryCriterionId",0),),
    "sharedCriterion":(("sharedCriterion.criterionId",1),),
}
REF_BINDINGS={
    "customerAsset":(("customerAsset.asset",0),),
    "campaignConversionGoal":(("campaignConversionGoal.campaign",0),),
    "campaignAsset":(("campaignAsset.campaign",0),("campaignAsset.asset",1)),
    "adGroupAsset":(("adGroupAsset.adGroup",0),("adGroupAsset.asset",1)),
    "sharedCriterion":(("sharedCriterion.sharedSet",0),),
    "campaignSharedSet":(("campaignSharedSet.campaign",0),("campaignSharedSet.sharedSet",1)),
}
def _integer(value,minimum=0,maximum=2**63-1):
    if type(value) not in (str,int):
        raise Blocked("ADS_INVALID_INTEGER")
    text=str(value)
    if len(text)>20 or not re.fullmatch(r"0|-?[1-9][0-9]{0,18}",text):
        raise Blocked("ADS_INVALID_INTEGER")
    number=int(text)
    if not minimum<=number<=maximum:
        raise Blocked("ADS_INVALID_INTEGER")
    return text

def _resource(value,kind,target):
    if not isinstance(value,str) or len(value)>16384 or kind not in LAYOUTS:
        raise Blocked("ADS_ROW_TARGET_MISMATCH")
    collection,shape=LAYOUTS[kind]
    prefix=f"customers/{target}"
    if kind=="customer":
        if value!=prefix:
            raise Blocked("ADS_ROW_TARGET_MISMATCH")
        return (target,)
    lead=prefix+"/"+collection+"/"
    if not value.startswith(lead):
        raise Blocked("ADS_ROW_TARGET_MISMATCH")
    parts=tuple(value[len(lead):].split("~"))
    patterns={"id":ID_PATTERN,"enum":ENUM_PATTERN,"opaque":OPAQUE_PATTERN}
    if len(parts)!=len(shape) or any(not re.fullmatch(patterns[k],v) for k,v in zip(shape,parts)):
        raise Blocked("ADS_ROW_TARGET_MISMATCH")
    for k,v in zip(shape,parts):
        if k=="id":
            _integer(v,1)
    return parts

def _check_identity(row,main,resource_fields,selected,target):
    kind=main.split(".")[0]
    identity=_get(row,main)
    parts=_resource(identity,kind,target)
    known={kind:parts}
    for field in resource_fields:
        value=_get(row,field)
        if value is not ABSENT:
            name=field.split(".")[0]
            known[name]=_resource(value,name,target)
    customer_id=_get(row,"customer.id")
    if customer_id is not ABSENT and _integer(customer_id,1)!=target:
        raise Blocked("ADS_ROW_TARGET_MISMATCH")
    for name,components in known.items():
        for field,index in BINDINGS.get(name,()):
            value=_get(row,field)
            if value is not ABSENT and _integer(value,1)!=components[index]:
                raise Blocked("ADS_RESOURCE_ID_MISMATCH")
    # Cross-check same-resource component IDs even when an ID field is omitted.
    related={
        "adGroupAd":(("adGroup",0),),"adGroupCriterion":(("adGroup",0),),
        "campaignCriterion":(("campaign",0),),"keywordView":(("adGroup",0),),
        "searchTermView":(("campaign",0),("adGroup",1)),
        "campaignAsset":(("campaign",0),),"adGroupAsset":(("adGroup",0),),
        "campaignSharedSet":(("campaign",0),("sharedSet",1)),
        "sharedCriterion":(("sharedSet",0),),
    }
    for other,index in related.get(kind,()):
        if other in known and known[other][0]!=parts[index]:
            raise Blocked("ADS_RESOURCE_ID_MISMATCH")
    references={}
    for field,other in REFERENCE_FIELDS.items():
        if field not in selected:
            continue
        value=_get(row,field)
        if value is not ABSENT:
            references[field]=_resource(value,other,target)
    for field,index in REF_BINDINGS.get(kind,()):
        if field in references and references[field][0]!=parts[index]:
            raise Blocked("ADS_RESOURCE_ID_MISMATCH")
    if kind=="keywordView" and "adGroupCriterion" in known and known["adGroupCriterion"]!=parts:
        raise Blocked("ADS_RESOURCE_ID_MISMATCH")
    enum_field=(kind+".fieldType" if kind in {"customerAsset","campaignAsset","adGroupAsset"}
                else "geographicView.locationType" if kind=="geographicView" else None)
    if enum_field is not None:
        value=_get(row,enum_field)
        # Numeric suffixes need an independently verified enum mapping. Refuse
        # an unmatched symbolic value rather than guessing the numeric enum.
        if value is not ABSENT and (not isinstance(value,str) or value!=parts[-1]):
            raise Blocked("ADS_RESOURCE_ENUM_MISMATCH")
    if kind in ("customerConversionGoal","campaignConversionGoal"):
        for field,index in (("category",-2),("origin",-1)):
            value=_get(row,kind+"."+field)
            if value is not ABSENT and (not isinstance(value,str) or value!=parts[index]):
                raise Blocked("ADS_RESOURCE_ENUM_MISMATCH")
    if kind=="experiment":
        start,end=(_get(row,"experiment."+f) for f in ("startDate","endDate"))
        if start is not ABSENT and end is not ABSENT and isinstance(start,str) and isinstance(end,str) and start>end:
            raise Blocked("ADS_INVALID_DATE_RANGE")
    return identity

def _field_value(field,value):
    if field in ("experiment.startDate","experiment.endDate"):
        try:
            if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
                raise ValueError()
        except (TypeError,ValueError):
            raise Blocked("ADS_INVALID_DATE") from None
        return value,False
    if field=="segments.hour":
        return _integer(value,0,23),False
    if field in ID_FIELDS:
        return _integer(value,1),False
    if field in NONNEGATIVE_INTS:
        return _integer(value),False
    if field in ("metrics.costMicros","metrics.controlCostMicros"):
        return _integer(value,-2**63),False
    if field.endswith((".startHour",".endHour")):
        return _integer(value,0,23 if field.endswith(".startHour") else 24),False
    if field.startswith("metrics."):
        result=_metric(value)
        if "ImpressionShare" in field and not Decimal(0)<=Decimal(result)<=Decimal(1):
            raise Blocked("ADS_INVALID_METRIC_RANGE")
        return result,False
    if field in BOOL_FIELDS:
        if type(value) is not bool:
            raise Blocked("ADS_INVALID_FIELD_VALUE")
        return ("true" if value else "false"),False
    if not isinstance(value,str):
        raise Blocked("ADS_INVALID_FIELD_VALUE")
    if field.endswith((".status",".type",".fieldType",".primaryStatus",".matchType",
                       ".advertisingChannelType",".biddingStrategyType",".locationType",
                       ".period",".dayOfWeek",".startMinute",".endMinute",".device",".category",".origin",
                       ".countingType",".scope",".approvalStatus",".reviewStatus")):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}",value):
            raise Blocked("ADS_INVALID_FIELD_VALUE")
    return _safe_cell(_dimension(value))


def _camel(field):
    return ".".join("".join([p[0],*(x.title() for x in p[1:])])
                    for p in (segment.split("_") for segment in field.split(".")))

def _fields(operation):
    resource,fields,_,_=ADS_REPORTS[operation]
    main=_camel(resource)+".resourceName"
    selected=tuple(_camel(f.strip()) for f in fields.split(","))
    return main,selected,tuple(dict.fromkeys((main,)+selected))

def _get(row,field):
    value=row
    for part in field.split("."):
        if not isinstance(value,dict):
            raise Blocked("ADS_INVALID_ROW")
        if part not in value:
            return ABSENT
        value=value[part]
    return value

def _metric(value):
    if type(value) not in (str,int,float,Decimal):
        raise Blocked("ADS_INVALID_METRIC")
    text=str(value)
    if len(text)>80 or not NUMBER.fullmatch(text):
        raise Blocked("ADS_INVALID_METRIC")
    try:
        n=Decimal(text)
        if not n.is_finite() or (n and abs(n.adjusted())>100):
            raise Blocked("ADS_INVALID_METRIC")
    except InvalidOperation:
        raise Blocked("ADS_INVALID_METRIC") from None
    return text

def _token(value):
    if not isinstance(value,str) or len(value)>TOKEN_LIMIT or any(ord(c)<33 or ord(c)>126 for c in value):
        raise Blocked("ADS_INVALID_PAGE_TOKEN")
    return value

def ads_page_digest(plan,token=""):
    if plan.operation not in ADS_REPORTS:
        raise Blocked("UNSUPPORTED_ADS_CAPTURE")
    token=_token(token)
    body=dict(plan.body)
    if token:
        body["pageToken"]=token
    return replace(plan,body=body).digest

def _total(response):
    if "totalResultsCount" not in response:
        return None
    value=response["totalResultsCount"]
    if not isinstance(value,str) or not re.fullmatch(r"0|[1-9][0-9]{0,8}",value):
        raise Blocked("ADS_INVALID_TOTAL")
    total=int(value)
    if total>MAX_ROWS:
        raise Blocked("ADS_ROW_LIMIT")
    return total

def assemble_ads(cfg,client,operation,start,end,capture):
    if operation not in ADS_REPORTS:
        raise Blocked("UNSUPPORTED_ADS_CAPTURE")
    plan=report_plan(cfg,client,operation,start,end)
    if (not isinstance(capture,dict) or set(capture)!={"schema_version","plan_sha256","pages"}
        or type(capture["schema_version"]) is not int or capture["schema_version"]!=1
        or capture["plan_sha256"]!=plan.digest):
        raise Blocked("ADS_CAPTURE_PLAN_MISMATCH")
    pages=capture["pages"]
    if not isinstance(pages,list) or not 1<=len(pages)<=MAX_PAGES:
        raise Blocked("ADS_PAGE_LIMIT")
    main,selected,headers=_fields(operation)
    allowed=set(selected)|{f.split(".")[0]+".resourceName" for f in selected
                          if not f.startswith(("metrics.","segments."))}|{main}
    resource_fields={x for x in allowed if x.endswith(".resourceName")}
    segments=tuple(x for x in selected if x.startswith("segments."))
    output=bytearray()
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\r\n")
    _append_csv(output,buf,writer,headers)
    count=missing=neutralized=0
    token=""
    seen_tokens=set()
    seen_keys=set()
    safe_keys=set()
    total=None
    mask=None
    terminal=False
    for page in pages:
        if terminal:
            raise Blocked("ADS_PAGE_AFTER_END")
        if (not isinstance(page,dict) or set(page)!={"request_sha256","response"}
            or page["request_sha256"]!=ads_page_digest(plan,token)):
            raise Blocked("ADS_PAGE_REQUEST_MISMATCH")
        response=page["response"]
        if not isinstance(response,dict) or "error" in response or "summaryRow" in response:
            raise Blocked("ADS_INVALID_RESPONSE")
        m=response.get("fieldMask")
        if not isinstance(m,str) or len(m)>8192:
            raise Blocked("ADS_FIELD_MASK_MISMATCH")
        fields=m.split(",")
        if (len(set(fields))!=len(fields) or not set(selected)<=set(fields)<=allowed
            or (mask is not None and set(fields)!=mask)):
            raise Blocked("ADS_FIELD_MASK_MISMATCH")
        mask=set(fields)
        declared=_total(response)
        if declared is not None:
            if total is not None and total!=declared:
                raise Blocked("ADS_TOTAL_CHANGED")
            total=declared
        next_token=_token(response.get("nextPageToken",""))
        rows=response.get("results")
        if "results" not in response and declared==0 and count==0 and not next_token:
            rows=[]
        if not isinstance(rows,list) or len(rows)>PAGE_SIZE:
            raise Blocked("ADS_UNCONFIRMED_RESULTS")
        if next_token and len(rows)!=PAGE_SIZE:
            raise Blocked("ADS_INCOMPLETE_PAGE")
        if count+len(rows)>MAX_ROWS or (total is not None and count+len(rows)>total):
            raise Blocked("ADS_ROW_LIMIT")
        for row in rows:
            if not isinstance(row,dict):
                raise Blocked("ADS_INVALID_ROW")
            identity=_check_identity(row,main,resource_fields,selected,plan.target)
            if operation in CHANNEL_REPORTS:
                channel=_get(row,"campaign.advertisingChannelType")
                if not isinstance(channel,str) or channel not in CHANNEL_REPORTS[operation]:
                    raise Blocked("ADS_CHANNEL_MISMATCH")
            key=(identity,)+tuple(_field_value(f,_get(row,f))[0] if f=="segments.hour" else _dimension(_get(row,f)) for f in segments)
            if key in seen_keys:
                raise Blocked("ADS_DUPLICATE_ROW")
            seen_keys.add(key)
            cells=[]
            for field in headers:
                value=_get(row,field)
                if value is ABSENT:
                    # Protobuf omissions can be defaults; do not invent a zero.
                    missing+=1
                    cells.append("")
                else:
                    cell,changed=_field_value(field,value)
                    neutralized+=int(changed)
                    cells.append(cell)
            # Any visible key collision after CSV transformation is unsafe.
            display_key=tuple(cells[headers.index(f)] for f in (main,)+segments)
            if display_key in safe_keys:
                raise Blocked("CSV_NEUTRALIZATION_COLLISION")
            safe_keys.add(display_key)
            _append_csv(output,buf,writer,tuple(cells))
            count+=1
        if next_token:
            if next_token in seen_tokens:
                raise Blocked("ADS_PAGE_TOKEN_REPEATED")
            seen_tokens.add(next_token)
        token=next_token
        terminal=not bool(token)
    if not terminal or (total is not None and count!=total):
        raise Blocked("ADS_CAPTURE_INCOMPLETE")
    blob=bytes(output)
    return blob,{"status":"RECORDED_ADS_REPORT_ASSEMBLED","operation":operation,
                 "plan_sha256":plan.digest,"pages":len(pages),"rows":count,
                 "pagination_status":"RECORDED_TOTAL_MATCH" if total is not None else "RECORDED_TERMINAL_TOKEN",
                 "missing_field_cells":missing,"formula_cells_neutralized":neutralized,
                 "csv_sha256":hashlib.sha256(blob).hexdigest(),
                 "provider_identity":"UNVERIFIED","capture_origin":"OWNER_SUPPLIED_UNVERIFIED",
                 "request_binding":"DECLARED_PAGE_DIGESTS_ONLY","report_completeness":"UNVERIFIED",
                 "import_compatibility":"NOT_RUN","live_read_allowed":False,"live_write_allowed":False}

def export_ads_capture(cfg,client,operation,start,end,capture_path,output_path=None):
    suffix,raw=_read_bound(capture_path)
    if suffix!=".json":
        raise Blocked("REPORT_CAPTURE_JSON_REQUIRED")
    try:
        capture=bounded_json_loads(raw,parse_float=Decimal)
    except (ValueError,UnicodeError,RecursionError,InvalidOperation):
        raise Blocked("INVALID_REPORT_CAPTURE") from None
    blob,result=assemble_ads(cfg,client,operation,start,end,capture)
    if output_path is not None:
        _write_new_csv(output_path,blob)
    return {**result,"artifact_status":"NEW_LOCAL_REVIEW_CSV_WRITTEN" if output_path else "PREVIEW_ONLY"}
