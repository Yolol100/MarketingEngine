"""Bounded Keyword Planner / Change Event response validation and review CSV."""
import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from .core import Blocked
from .planning import MONTHS
from .report_pages import _append_csv, _dimension, _safe_cell, MAX_ROWS

HIST_FIELDS=("avgMonthlySearches","competition","competitionIndex",
             "lowTopOfPageBidMicros","highTopOfPageBidMicros","averageCpcMicros")
COMPETITION={"UNSPECIFIED","UNKNOWN","LOW","MEDIUM","HIGH"}
FORECAST_FIELDS=("clicks","costMicros","averageCpcMicros")
CHANGE_FIELDS=("resourceName","changeDateTime","changeResourceType","resourceChangeOperation","clientType")
CHANGE_MASK={"changeEvent."+field for field in CHANGE_FIELDS}
KEYWORD_HEADER=("keyword","record_type","month","monthly_searches",*HIST_FIELDS,"close_variants_json")

def mapping(value):
    if not isinstance(value,dict) or "error" in value:
        raise Blocked("PLANNING_INVALID_RESPONSE")
    return value

def count(value, maximum=2**63-1):
    if type(value) not in (int,str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}",str(value)) or int(value)>maximum:
        raise Blocked("PLANNING_INVALID_INTEGER")
    return str(value)

def optional_count(data,key,maximum=2**63-1):
    return "" if data.get(key) is None else count(data[key],maximum)

def finite_number(value):
    if type(value) not in (int,float,Decimal,str) or len(str(value))>80 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?",str(value)):
        raise Blocked("PLANNING_INVALID_NUMBER")
    n=Decimal(str(value))
    if not n.is_finite() or n<0 or (n and abs(n.adjusted())>100):
        raise Blocked("PLANNING_INVALID_NUMBER")
    return str(value)

def label(value):
    value=_dimension(value)
    if not 1<=len(value)<=1024 or not value.strip() or any(ord(c)<32 for c in value):
        raise Blocked("PLANNING_INVALID_LABEL")
    return value

def key(value):
    return unicodedata.normalize("NFKC",value).casefold()

def keyword_rows(plan, item, requested, seen, matched):
    item=mapping(item)
    name=label(item.get("text"))
    variants=item.get("closeVariants",[])
    if not isinstance(variants,list) or len(variants)>1000:
        raise Blocked("PLANNING_INVALID_VARIANTS")
    variants=[label(v) for v in variants]
    identities={key(v) for v in [name,*variants]}
    if key(name) in seen or len({key(v) for v in variants})!=len(variants):
        raise Blocked("PLANNING_DUPLICATE_KEYWORD")
    seen.add(key(name))
    if requested is not None:
        hit=identities & requested
        if not hit or matched & hit:
            raise Blocked("PLANNING_UNBOUND_OR_DUPLICATE_HISTORY")
        matched.update(hit)
    field="keywordIdeaMetrics" if plan.operation=="ads.keyword_ideas" else "keywordMetrics"
    metrics=mapping(item[field]) if field in item and item[field] is not None else {}
    competition=metrics.get("competition")
    if competition is not None and (not isinstance(competition,str) or competition not in COMPETITION):
        raise Blocked("PLANNING_INVALID_COMPETITION")
    values=(optional_count(metrics,"avgMonthlySearches"),competition or "",
        optional_count(metrics,"competitionIndex",100),optional_count(metrics,"lowTopOfPageBidMicros"),
        optional_count(metrics,"highTopOfPageBidMicros"),optional_count(metrics,"averageCpcMicros"))
    if values[3] and values[4] and int(values[3])>int(values[4]):
        raise Blocked("PLANNING_INVALID_BID_RANGE")
    result=[(name,"SUMMARY","","",*values,json.dumps(variants,ensure_ascii=True,separators=(",",":")))]
    months=metrics.get("monthlySearchVolumes",[])
    if not isinstance(months,list) or len(months)>48:
        raise Blocked("PLANNING_INVALID_MONTHS")
    month_keys=set()
    bounds=None
    if requested is not None:
        r=plan.body["historicalMetricsOptions"]["yearMonthRange"]
        bounds=tuple(int(r[k]["year"])*12+MONTHS.index(r[k]["month"]) for k in ("start","end"))
    for m in months:
        m=mapping(m)
        year=int(count(m.get("year"),9999))
        month=m.get("month")
        if not 1<=year or not isinstance(month,str) or month not in MONTHS:
            raise Blocked("PLANNING_INVALID_MONTH")
        index=year*12+MONTHS.index(month)
        if index in month_keys or (bounds is not None and not bounds[0]<=index<=bounds[1]):
            raise Blocked("PLANNING_DUPLICATE_OR_OUTSIDE_MONTH")
        month_keys.add(index)
        result.append((name,"MONTH",f"{year:04d}-{MONTHS.index(month)+1:02d}",
                       optional_count(m,"monthlySearches"),*("" for _ in HIST_FIELDS),""))
    return result

def change_row(plan,item,seen):
    row=mapping(mapping(item).get("changeEvent"))
    name=label(row.get("resourceName"))
    if not re.fullmatch(re.escape("customers/"+plan.target+"/changeEvents/")+r"[0-9]+~[0-9]+~[0-9]+",name):
        raise Blocked("PLANNING_TARGET_MISMATCH")
    if name in seen:
        raise Blocked("PLANNING_DUPLICATE_CHANGE")
    seen.add(name)
    stamp=label(row.get("changeDateTime"))
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?",stamp):
        raise Blocked("PLANNING_INVALID_CHANGE_TIME")
    try:
        when=datetime.fromisoformat(stamp)
    except ValueError:
        raise Blocked("PLANNING_INVALID_CHANGE_TIME") from None
    if not plan.start<=when.date().isoformat()<=plan.end:
        raise Blocked("PLANNING_CHANGE_OUTSIDE_WINDOW")
    enums=[]
    for k in CHANGE_FIELDS[2:]:
        value=row.get(k,"")
        if not isinstance(value,str) or (value and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}",value)):
            raise Blocked("PLANNING_INVALID_CHANGE_ENUM")
        enums.append(value)
    return (name,stamp,*enums),when

def assemble_planning(plan,responses):
    op=plan.operation
    if op not in ("ads.keyword_ideas","ads.keyword_history","ads.keyword_forecast","ads.change_history"):
        raise Blocked("PLANNING_UNSUPPORTED")
    if not isinstance(responses,list) or not responses:
        raise Blocked("PLANNING_EMPTY_CAPTURE")
    output=bytearray(); buf=io.StringIO(newline=""); writer=csv.writer(buf,lineterminator="\r\n")
    neutralized=0; rows=0; seen=set(); matched=set(); expected_total=None; count_items=0
    safe_keys=set(); previous_time=None
    def emit(row,identity=None):
        nonlocal neutralized,rows
        if rows>=MAX_ROWS:
            raise Blocked("REPORT_ROW_LIMIT")
        cells=[]
        for v in row:
            v,changed=_safe_cell(_dimension(v)); cells.append(v); neutralized+=int(changed)
        if identity is not None:
            safe=tuple(cells[i] for i in identity)
            if safe in safe_keys:
                raise Blocked("CSV_NEUTRALIZATION_COLLISION")
            safe_keys.add(safe)
        _append_csv(output,buf,writer,cells); rows+=1
    requested={key(x) for x in plan.body["keywords"]} if op=="ads.keyword_history" else None
    if op=="ads.keyword_forecast":
        if len(responses)!=1:
            raise Blocked("PLANNING_UNEXPECTED_PAGINATION")
        data=mapping(responses[0])
        if data.get("nextPageToken"):
            raise Blocked("PLANNING_UNEXPECTED_PAGINATION")
        metrics=mapping(data.get("campaignForecastMetrics"))
        if any(k in metrics for k in ("impressions","clickThroughRate","conversionRate","conversions","averageCpaMicros")):
            raise Blocked("PLANNING_UNEXPECTED_FORECAST_FIELDS")
        values=tuple("" if metrics.get(k) is None else finite_number(metrics[k]) if k=="clicks" else count(metrics[k]) for k in FORECAST_FIELDS)
        if not any(values):
            raise Blocked("PLANNING_UNCONFIRMED_FORECAST")
        if values[2] and (not values[0] or Decimal(values[0])==0):
            raise Blocked("PLANNING_INVALID_FORECAST_CPC")
        _append_csv(output,buf,writer,("requested_currency","start","end",*FORECAST_FIELDS))
        emit((plan.body["currencyCode"],plan.start,plan.end,*values)); count_items=1
    else:
        _append_csv(output,buf,writer,CHANGE_FIELDS if op=="ads.change_history" else KEYWORD_HEADER)
        for response in responses:
            response=mapping(response)
            total_key="totalSize" if op=="ads.keyword_ideas" else "totalResultsCount" if op=="ads.change_history" else None
            if total_key and total_key in response:
                total=int(count(response[total_key],MAX_ROWS))
                if expected_total is not None and total!=expected_total:
                    raise Blocked("PLANNING_TOTAL_CHANGED")
                expected_total=total
            data=response.get("results")
            if "results" not in response and expected_total==0 and count_items==0 and not response.get("nextPageToken"):
                data=[]
            limit=10000 if op=="ads.change_history" else 1000
            if not isinstance(data,list) or len(data)>limit or count_items+len(data)>MAX_ROWS:
                raise Blocked("PLANNING_UNCONFIRMED_RESULTS")
            if op=="ads.change_history":
                mask=response.get("fieldMask")
                if not isinstance(mask,str) or set(mask.split(","))!=CHANGE_MASK or len(mask.split(","))!=len(CHANGE_MASK):
                    raise Blocked("PLANNING_CHANGE_FIELD_MASK_MISMATCH")
                if count_items+len(data)>10000:
                    raise Blocked("PLANNING_CHANGE_LIMIT")
            for item in data:
                if op=="ads.change_history":
                    record,when=change_row(plan,item,seen)
                    if previous_time is not None and when>previous_time:
                        raise Blocked("PLANNING_CHANGE_ORDER_MISMATCH")
                    previous_time=when
                    emit(record,(0,))
                else:
                    for record in keyword_rows(plan,item,requested,seen,matched):
                        emit(record,(0,1,2))
                count_items+=1
        if expected_total is not None and count_items!=expected_total:
            raise Blocked("PLANNING_TOTAL_MISMATCH")
        if requested is not None and count_items>len(requested):
            raise Blocked("PLANNING_HISTORY_LIMIT")
    blob=bytes(output)
    return blob,{"operation":op,"plan_sha256":plan.digest,"pages":len(responses),
                 "items":count_items,"csv_rows":rows,"csv_sha256":hashlib.sha256(blob).hexdigest(),
                 "formula_cells_neutralized":neutralized,"provider_identity":"UNVERIFIED",
                 "report_completeness":"UNVERIFIED","missing_requested_keyword_count":len(requested-matched) if requested is not None else None,
                 "change_query_limit_reached":op=="ads.change_history" and count_items==10000,
                 "forecast_scope":"MANUAL_CPC_SIMULATION_ONLY" if op=="ads.keyword_forecast" else None,
                 "live_write_allowed":False}
