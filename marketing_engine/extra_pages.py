"""Fixed optional report response projection; private review CSV, not UI parity."""
import csv
import hashlib
import io
import re
from datetime import date
from urllib.parse import parse_qs, urlsplit
from .core import Blocked
from .report_pages import MAX_ROWS, _append_csv, _dimension, _safe_cell, _number, _headers, _values
from .transport import summarize
from .report_plans import ADMIN_COLLECTIONS

TOKEN_LISTS = {"gbp.search_keywords": ("searchKeywordsCounts", 100),
               "merchant.products": ("products", 100),
               "merchant.issues": ("results", 1000),
               "merchant.performance": ("results", 1000),
               "ga4.custom_dimensions": ("customDimensions", 200),
               "ga4.custom_metrics": ("customMetrics", 200),
               "merchant.data_sources": ("dataSources", 100),
               "gbp.place_actions": ("placeActionLinks",10),
               "merchant.return_policies": ("onlineReturnPolicies",100),
               **{op:("bigqueryLinks" if op=="ga4.bigquery_export" else collection,limit)
                  for op,(_,collection,limit) in ADMIN_COLLECTIONS.items()}}
SNAPSHOTS = {"ga4.retention", "ga4.attribution", "ga4.realtime", "gsc.sitemaps", "pagespeed.desktop",
             "crux.desktop", "gbp.profile", "gbp.performance",
             "crux.history_mobile", "crux.history_desktop", "pagespeed.mobile_report",
             "crux.mobile_report","youtube.channel_metadata","merchant.shipping_settings"}
OPTIONAL_REPORTS = frozenset(TOKEN_LISTS) | SNAPSHOTS | {"youtube.performance"}

def obj(value):
    if not isinstance(value, dict):
        raise Blocked("INVALID_OPTIONAL_REPORT_OBJECT")
    return value

def rows(value, limit=MAX_ROWS):
    if not isinstance(value, list) or len(value) > limit:
        raise Blocked("INVALID_OPTIONAL_REPORT_ROWS")
    return value

def text(value):
    return _dimension(value)

def count(value):
    if type(value) not in (int, str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}", str(value)) or int(value)>2**63-1:
        raise Blocked("INVALID_OPTIONAL_COUNT")
    return str(value)

def flag(item,field):
    if field not in item:
        return ""
    if type(item[field]) is not bool:
        raise Blocked("INVALID_OPTIONAL_BOOLEAN")
    return "true" if item[field] else "false"

def resource_name(item,prefix,pattern=r"[0-9]{1,20}"):
    name=text(item.get("name"))
    if not re.fullmatch(re.escape(prefix)+pattern,name):
        raise Blocked("TARGET_MISMATCH")
    return name

def codes(values):
    values=rows(values,250)
    if not values or any(not isinstance(v,str) or not re.fullmatch(r"[A-Z]{2}",v) for v in values) or len(values)!=len(set(values)):
        raise Blocked("INVALID_COUNTRY_CODES")
    return ",".join(values)

def enum(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}",value):
        raise Blocked("INVALID_OPTIONAL_ENUM")
    return value

def day(value):
    try:
        if isinstance(value, dict):
            if any(type(value.get(k)) is not int for k in ("year","month","day")):
                raise ValueError()
            return date(value["year"],value["month"],value["day"]).isoformat()
        result=date.fromisoformat(value).isoformat()
        if result!=value:
            raise ValueError()
        return result
    except (TypeError, ValueError, KeyError, OverflowError):
        raise Blocked("INVALID_OPTIONAL_DATE") from None

def in_window(value, plan):
    result=day(value)
    if not plan.start<=result<=plan.end:
        raise Blocked("REPORT_DATE_OUTSIDE_WINDOW")
    return result

def project(plan, data):
    """Return fixed columns and rows; missing values are not invented."""
    op=plan.operation
    obj(data)
    if "error" in data:
        raise Blocked("INVALID_REPORT_RESPONSE")
    if op in TOKEN_LISTS:
        items=rows(data.get(TOKEN_LISTS[op][0]),TOKEN_LISTS[op][1])
        if op in ADMIN_COLLECTIONS:
            collection=ADMIN_COLLECTIONS[op][1]
            result=[]
            for item in items:
                item=obj(item)
                name=resource_name(item,f"properties/{plan.target}/{collection}/",
                              r"[A-Za-z0-9_-]{1,100}" if op=="ga4.bigquery_export" else r"[0-9]{1,20}")
                if op=="ga4.stream_inventory":
                    kind=enum(item.get("type"))
                    expected={"WEB_DATA_STREAM":"webStreamData","ANDROID_APP_DATA_STREAM":"androidAppStreamData",
                              "IOS_APP_DATA_STREAM":"iosAppStreamData"}.get(kind)
                    if expected is None or any(k in item for k in ("webStreamData","androidAppStreamData","iosAppStreamData") if k!=expected):
                        raise Blocked("INVALID_GA4_STREAM_TYPE")
                    detail=obj(item.get(expected))
                    measurement=text(detail.get("measurementId","")) if kind=="WEB_DATA_STREAM" else ""
                    if measurement and not re.fullmatch(r"G-[A-Z0-9]{1,40}",measurement):
                        raise Blocked("INVALID_MEASUREMENT_ID")
                    result.append((name,kind,text(item.get("displayName","")),measurement))
                elif op=="ga4.key_event_inventory":
                    event=text(item.get("eventName"))
                    method=enum(item.get("countingMethod"))
                    if not event or method not in {"ONCE_PER_EVENT","ONCE_PER_SESSION","COUNTING_METHOD_UNSPECIFIED"}:
                        raise Blocked("INVALID_KEY_EVENT")
                    default=obj(item["defaultValue"]) if "defaultValue" in item else {}
                    currency=text(default.get("currencyCode",""))
                    if default and not re.fullmatch(r"[A-Z]{3}",currency):
                        raise Blocked("INVALID_CURRENCY")
                    value=_number(default["numericValue"],signed=True)[0] if "numericValue" in default else ""
                    result.append((name,event,method,flag(item,"custom"),flag(item,"deletable"),value,currency))
                elif op=="ga4.ads_link_inventory":
                    customer=text(item.get("customerId"))
                    if not re.fullmatch(r"[0-9]{10}",customer):
                        raise Blocked("INVALID_LINKED_CUSTOMER")
                    result.append((name,customer,flag(item,"canManageClients"),flag(item,"adsPersonalizationEnabled")))
                else:
                    project_id=text(item.get("project"))
                    if not re.fullmatch(r"projects/[0-9]{1,20}",project_id):
                        raise Blocked("INVALID_LINKED_PROJECT")
                    result.append((name,project_id,flag(item,"dailyExportEnabled"),flag(item,"streamingExportEnabled"),
                                   flag(item,"freshDailyExportEnabled"),flag(item,"includeAdvertisingId"),text(item.get("datasetLocation",""))))
            headers={
                "ga4.stream_inventory":("resource","type","display_name","measurement_id"),
                "ga4.key_event_inventory":("resource","event","counting_method","custom","deletable","default_value","currency"),
                "ga4.ads_link_inventory":("resource","linked_customer","manager","ads_personalization"),
                "ga4.bigquery_export":("resource","linked_project","daily","streaming","fresh_daily","advertising_id","dataset_location")}
            return headers[op],result
        if op=="gbp.place_actions":
            result=[]
            for item in items:
                item=obj(item); name=resource_name(item,f"locations/{plan.target}/placeActionLinks/",r"[A-Za-z0-9_-]{1,200}")
                result.append((name,enum(item.get("placeActionType")),enum(item.get("providerType","PROVIDER_TYPE_UNSPECIFIED")),
                               flag(item,"isPreferred"),flag(item,"isEditable")))
            return ("resource","action_type","provider_type","preferred","editable"),result
        if op=="merchant.return_policies":
            result=[]
            for item in items:
                item=obj(item); ident=text(item.get("returnPolicyId"))
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",ident) or item.get("name")!=f"accounts/{plan.target}/onlineReturnPolicies/{ident}":
                    raise Blocked("TARGET_MISMATCH")
                policy=obj(item["policy"]) if "policy" in item else {}
                kind=enum(policy["type"]) if "type" in policy else ""
                days=count(policy["days"]) if "days" in policy else ""
                if kind=="NUMBER_OF_DAYS_AFTER_DELIVERY" and (not days or days=="0"):
                    raise Blocked("INVALID_RETURN_PERIOD")
                result.append((item["name"],text(item.get("label","")),codes(item.get("countries")),kind,days,
                               flag(item,"acceptDefectiveOnly"),flag(item,"acceptExchange")))
            return ("resource","label","countries","policy_type","days","defective_only","exchange"),result
        if op in ("ga4.custom_dimensions","ga4.custom_metrics"):
            collection=TOKEN_LISTS[op][0]
            prefix=f"properties/{plan.target}/{collection}/"
            result=[]
            for item in items:
                item=obj(item); name=text(item.get("name"))
                if not re.fullmatch(re.escape(prefix)+r"[0-9]{1,20}",name):
                    raise Blocked("TARGET_MISMATCH")
                result.append((name,text(item.get("parameterName")),text(item.get("displayName")),
                               text(item.get("scope","")),text(item.get("measurementUnit",""))))
            return ("resource","parameter","display_name","scope","measurement_unit"),result
        if op=="merchant.data_sources":
            result=[]
            types=("primaryProductDataSource","supplementalProductDataSource","localInventoryDataSource",
                   "regionalInventoryDataSource","promotionDataSource","productReviewDataSource","merchantReviewDataSource")
            for item in items:
                item=obj(item); name=text(item.get("name")); ident=count(item.get("dataSourceId"))
                if ident=="0" or name!=f"accounts/{plan.target}/dataSources/{ident}":
                    raise Blocked("TARGET_MISMATCH")
                found=[k for k in types if k in item]
                if len(found)!=1:
                    raise Blocked("INVALID_MERCHANT_DATA_SOURCE_TYPE")
                obj(item[found[0]])
                result.append((name,text(item.get("displayName")),text(item.get("input","")),found[0]))
            return ("resource","display_name","input","source_type"),result
        if op=="gbp.search_keywords":
            result=[]
            for item in items:
                item=obj(item); insight=obj(item.get("insightsValue"))
                if set(insight) not in ({"value"},{"threshold"}):
                    raise Blocked("INVALID_GBP_INSIGHT")
                result.append((text(item.get("searchKeyword")),
                               count(insight["value"]) if "value" in insight else "",
                               count(insight["threshold"]) if "threshold" in insight else ""))
            return ("keyword","impressions","privacy_threshold"),result
        if op=="merchant.products":
            result=[]
            for item in items:
                item=obj(item); name=text(item.get("name"))
                if not name.startswith("accounts/"+plan.target+"/products/"):
                    raise Blocked("TARGET_MISMATCH")
                result.append((name,text(item.get("offerId",""))))
            return ("name","offer_id"),result
        if op=="merchant.issues":
            result=[]
            for item in items:
                v=obj(obj(item).get("productView"))
                issues=rows(v.get("itemIssues",[]),1000)
                for issue in issues:
                    obj(issue)
                result.append((text(v.get("id")),text(v.get("offerId","")),
                    text(v.get("aggregatedReportingContextStatus","")),str(len(issues))))
            return ("id","offer_id","reporting_context_status","issue_count"),result
        result=[]
        for item in items:
            v=obj(obj(item).get("productPerformanceView"))
            result.append((text(v.get("marketingMethod")),count(v["clicks"]) if "clicks" in v else "",
                           count(v["impressions"]) if "impressions" in v else ""))
        return ("marketing_method","clicks","impressions"),result
    if op=="youtube.channel_metadata":
        if data.get("kind")!="youtube#channelListResponse" or data.get("nextPageToken"):
            raise Blocked("INVALID_CHANNEL_RESPONSE")
        items=rows(data.get("items"),1)
        if len(items)!=1:
            raise Blocked("UNCONFIRMED_CHANNEL")
        item=obj(items[0])
        if item.get("id")!=plan.target:
            raise Blocked("TARGET_MISMATCH")
        snippet=obj(item.get("snippet")); stats=obj(item.get("statistics"))
        hidden=flag(stats,"hiddenSubscriberCount")
        subscriber=count(stats["subscriberCount"]) if hidden=="false" and "subscriberCount" in stats else ""
        return ("channel","title","views","subscribers_rounded","videos","subscribers_hidden"),[
            (plan.target,text(snippet.get("title")),count(stats["viewCount"]) if "viewCount" in stats else "",
             subscriber,count(stats["videoCount"]) if "videoCount" in stats else "",hidden)]
    if op=="merchant.shipping_settings":
        if data.get("name")!=f"accounts/{plan.target}/shippingSettings":
            raise Blocked("TARGET_MISMATCH")
        result=[]
        for service in rows(data.get("services"),500):
            service=obj(service); name=text(service.get("serviceName"))
            if not name:
                raise Blocked("INVALID_SHIPPING_SERVICE")
            currency=text(service.get("currencyCode",""))
            if currency and not re.fullmatch(r"[A-Z]{3}",currency):
                raise Blocked("INVALID_CURRENCY")
            result.append((name,codes(service["deliveryCountries"]) if "deliveryCountries" in service else "",currency,
                           flag(service,"active"),enum(service["shipmentType"]) if "shipmentType" in service else ""))
        return ("service","countries","currency","active","shipment_type"),result
    if op=="ga4.realtime":
        if data.get("kind")!="analyticsData#runRealtimeReport" or data.get("dimensionHeaders",[])!=[]:
            raise Blocked("INVALID_REALTIME_RESPONSE")
        _headers(data,"metricHeaders",("activeUsers","eventCount"))
        total=data.get("rowCount")
        if type(total) is not int or total not in (0,1):
            raise Blocked("INVALID_REPORT_ROW_COUNT")
        reported=rows(data.get("rows",[]) if total==0 else data.get("rows"),1)
        if len(reported)!=total:
            raise Blocked("INCOMPLETE_REPORT_PAGE")
        result=[]
        for item in reported:
            item=obj(item)
            if item.get("dimensionValues",[])!=[]:
                raise Blocked("INVALID_REALTIME_RESPONSE")
            result.append(tuple(count(v) for v in _values(item,"metricValues",2)))
        return ("active_users_last_30_minutes","event_count_last_30_minutes"),result
    if op=="youtube.performance":
        headers=rows(data.get("columnHeaders"),3)
        if [obj(h).get("name") for h in headers]!=["day","views","estimatedMinutesWatched"]:
            raise Blocked("REPORT_HEADER_MISMATCH")
        result=[]
        # YouTube explicitly omits rows when no data is available.
        for row in rows(data.get("rows",[]),100):
            if not isinstance(row,list) or len(row)!=3:
                raise Blocked("INVALID_REPORT_ROW")
            # The JSON API can encode integer metrics as integral JSON numbers.
            numeric=[]
            for value in row[1:]:
                if type(value) is float and value.is_integer() and 0<=value<=2**53-1:
                    value=int(value)
                numeric.append(count(value))
            result.append((in_window(row[0],plan),*numeric))
        return ("day","views","estimated_minutes_watched"),result
    if op=="gbp.profile":
        if data.get("name")!="locations/"+plan.target:
            raise Blocked("TARGET_MISMATCH")
        return ("location","title","website"),[(data["name"],text(data.get("title")),text(data.get("websiteUri","")))]
    if op=="gbp.performance":
        allowed=set(parse_qs(urlsplit(plan.url).query)["dailyMetrics"])
        result=[]
        for group in rows(data.get("multiDailyMetricTimeSeries"),100):
            for series in rows(obj(group).get("dailyMetricTimeSeries"),100):
                series=obj(series); metric=text(series.get("dailyMetric"))
                if metric not in allowed or series.get("dailySubEntityType"):
                    raise Blocked("UNEXPECTED_GBP_METRIC")
                for point in rows(obj(series.get("timeSeries")).get("datedValues"),366):
                    point=obj(point)
                    result.append((metric,in_window(point.get("date"),plan),count(point.get("value",0))))
        return ("metric","date","value"),result
    if op in ("ga4.retention","ga4.attribution"):
        resource="dataRetentionSettings" if op=="ga4.retention" else "attributionSettings"
        if data.get("name")!=f"properties/{plan.target}/{resource}":
            raise Blocked("TARGET_MISMATCH")
        fields=("eventDataRetention","userDataRetention","resetUserDataOnNewActivity") if op=="ga4.retention" else (
            "reportingAttributionModel","acquisitionConversionEventLookbackWindow",
            "otherConversionEventLookbackWindow","adsWebConversionDataExportScope")
        result=[]
        for key in fields:
            if key in data:
                val=data[key]
                if key=="resetUserDataOnNewActivity":
                    if type(val) is not bool:
                        raise Blocked("INVALID_REPORT_RESPONSE")
                    val=str(val).lower()
                result.append((key,text(val)))
        if not result:
            raise Blocked("UNCONFIRMED_REPORT_ROWS")
        return ("setting","value"),result
    if op=="gsc.sitemaps":
        result=[]
        for item in rows(data.get("sitemap")):
            item=obj(item)
            result.append((text(item.get("path")),text(item.get("lastSubmitted","")),
                           count(item["errors"]) if "errors" in item else "",
                           count(item["warnings"]) if "warnings" in item else ""))
        return ("path","last_submitted","errors","warnings"),result
    if op in ("pagespeed.desktop","pagespeed.mobile_report"):
        from dataclasses import replace
        r=summarize(replace(plan,operation="pagespeed.mobile"),data)
        # Request strategy is fixed; check Lighthouse's returned form factor.
        if obj(obj(data.get("lighthouseResult")).get("configSettings")).get("formFactor")!=("desktop" if op=="pagespeed.desktop" else "mobile"):
            raise Blocked("TARGET_MISMATCH")
        return ("metric","value"),[(key,str(value)) for key,value in r.items()]
    if op in ("crux.desktop","crux.mobile_report") or op.startswith("crux.history_"):
        record=obj(data.get("record")); key=obj(record.get("key"))
        if key.get("origin")!=plan.target or key.get("formFactor")!=plan.body["formFactor"]:
            raise Blocked("TARGET_MISMATCH")
        metrics=obj(record.get("metrics")); result=[]
        history=op.startswith("crux.history_")
        if history:
            periods=rows(record.get("collectionPeriods"),40)
            bounds=[]
            for period in periods:
                period=obj(period); a,b=day(period.get("firstDate")),day(period.get("lastDate"))
                if a>b or (bounds and b<=bounds[-1][1]):
                    raise Blocked("INVALID_CRUX_PERIOD")
                bounds.append((a,b))
        else:
            period=obj(record.get("collectionPeriod"))
            bounds=[(day(period.get("firstDate")),day(period.get("lastDate")))]
            if bounds[0][0]>bounds[0][1]:
                raise Blocked("INVALID_CRUX_PERIOD")
        for metric in plan.body["metrics"]:
            if metric not in metrics:
                continue
            value=obj(metrics[metric])
            values=rows(obj(value.get("percentilesTimeseries")).get("p75s"),40) if history else [obj(value.get("percentiles")).get("p75")]
            if len(values)!=len(bounds):
                raise Blocked("INVALID_CRUX_SERIES")
            for (a,b),v in zip(bounds,values):
                if v is None and not history:
                    raise Blocked("INVALID_CRUX_SERIES")
                result.append((metric,a,b,"" if v is None else _number(v)[0]))
        if not result:
            raise Blocked("UNCONFIRMED_REPORT_ROWS")
        return ("metric","first_date","last_date","p75"),result
    raise Blocked("UNSUPPORTED_OPTIONAL_REPORT")

def assemble_optional(plan, responses):
    output=bytearray(); buf=io.StringIO(newline=""); writer=csv.writer(buf,lineterminator="\r\n")
    header=None; seen=set(); safe_seen=set(); total=neutralized=0
    key_columns={"gbp.performance":2,"crux.desktop":3,"crux.mobile_report":3,"crux.history_mobile":3,"crux.history_desktop":3}
    for response in responses:
        columns, values=project(plan,response)
        if header is None:
            header=columns; _append_csv(output,buf,writer,header)
        elif header!=columns:
            raise Blocked("REPORT_HEADER_MISMATCH")
        for row in values:
            key=row[:key_columns.get(plan.operation,1)]
            if key in seen or total>=MAX_ROWS:
                raise Blocked("DUPLICATE_OR_EXCESS_REPORT_ROW")
            seen.add(key)
            safe=[]
            for cell in row:
                cell,changed=_safe_cell(text(cell)); safe.append(cell); neutralized+=int(changed)
            display=tuple(safe[:len(key)])
            if display in safe_seen:
                raise Blocked("CSV_NEUTRALIZATION_COLLISION")
            safe_seen.add(display)
            _append_csv(output,buf,writer,safe); total+=1
    if header is None:
        raise Blocked("UNCONFIRMED_REPORT_ROWS")
    blob=bytes(output)
    return blob,{"operation":plan.operation,"plan_sha256":plan.digest,"rows":total,
                 "pages":len(responses),"csv_sha256":hashlib.sha256(blob).hexdigest(),
                 "formula_cells_neutralized":neutralized,"report_completeness":"UNVERIFIED",
                 "provider_identity":"UNVERIFIED","report_quality":"FIXED_SUBSET_ONLY"}
