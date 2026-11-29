"""Fixed additional report request plans. Deliberately not registered in live transport."""
from urllib.parse import quote, urlencode
from .core import Blocked, RequestPlan, valid_field, validate_dates
from .ads_report_plans import ADS_REPORTS, ads_plan

GA4 = {
    "ga4.ecommerce": (("itemId",), ("itemsViewed","itemsAddedToCart","itemsCheckedOut","itemsPurchased")),
    "ga4.user_acquisition": (("firstUserSourceMedium",), ("newUsers","activeUsers")),
    "ga4.traffic_acquisition": (("sessionSourceMedium",), ("sessions","engagedSessions","keyEvents")),
    "ga4.events_report": (("eventName",), ("eventCount","keyEvents")),
    "ga4.landing_pages": (("landingPagePlusQueryString",), ("sessions","engagedSessions","keyEvents")),
    "ga4.pages_screens": (("pagePath",), ("screenPageViews","activeUsers")),
    "ga4.tech": (("deviceCategory","browser"), ("sessions","activeUsers")),
    "ga4.demographics": (("country",), ("activeUsers","sessions")),
}
GSC = {
    "gsc.queries": "query", "gsc.pages": "page", "gsc.countries": "country",
    "gsc.devices": "device", "gsc.dates": "date",
    "gsc.query_page": ("query","page"), "gsc.search_appearance": "searchAppearance",
}
REPORTS = frozenset(GA4) | frozenset(GSC) | frozenset(ADS_REPORTS) | {
    "ga4.retention","ga4.attribution","gsc.sitemaps","pagespeed.desktop","crux.desktop",
}

def report_plan(cfg, client, operation, start=None, end=None):
    if operation not in REPORTS:
        raise Blocked("UNSUPPORTED_REPORT")
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    if operation in ADS_REPORTS:
        return ads_plan(cfg,client,operation,start,end)
    provider=operation.split(".")[0]
    field={"ga4":"ga4_property_id","gsc":"gsc_property",
           "pagespeed":"public_origin","crux":"public_origin"}[provider]
    mapping=cfg["clients"][client]
    if field not in mapping:
        raise Blocked("TARGET_NOT_CONFIGURED")
    target=mapping[field]
    valid_field(field,target)
    validate_dates(start,end,operation in GA4 or operation in GSC)
    method,body="GET",None
    if operation in GA4:
        dimensions,metrics=GA4[operation]
        method="POST"
        url=f"https://analyticsdata.googleapis.com/v1beta/properties/{target}:runReport"
        body={"dateRanges":[{"startDate":start,"endDate":end}],
              "dimensions":[{"name":n} for n in dimensions],
              "metrics":[{"name":n} for n in metrics],
              "orderBys":[{"dimension":{"dimensionName":n}} for n in dimensions],
              "limit":"10000","offset":"0","returnPropertyQuota":True}
    elif operation in GSC:
        method="POST"
        url="https://www.googleapis.com/webmasters/v3/sites/"+quote(target,safe="")+"/searchAnalytics/query"
        body={"startDate":start,"endDate":end,"dimensions":list(GSC[operation]) if isinstance(GSC[operation],tuple) else [GSC[operation]],
              "type":"web","dataState":"final","rowLimit":1000,"startRow":0}
    elif operation=="ga4.retention":
        url=f"https://analyticsadmin.googleapis.com/v1beta/properties/{target}/dataRetentionSettings"
    elif operation=="ga4.attribution":
        url=f"https://analyticsadmin.googleapis.com/v1alpha/properties/{target}/attributionSettings"
    elif operation=="gsc.sitemaps":
        url="https://www.googleapis.com/webmasters/v3/sites/"+quote(target,safe="")+"/sitemaps"
    elif operation=="pagespeed.desktop":
        url="https://www.googleapis.com/pagespeedonline/v5/runPagespeed?"+urlencode(
            {"url":target+"/","strategy":"desktop","category":"performance"})
    else:
        method="POST"
        url="https://chromeuxreport.googleapis.com/v1/records:queryRecord"
        body={"origin":target,"formFactor":"DESKTOP","metrics":[
            "largest_contentful_paint","interaction_to_next_paint","cumulative_layout_shift"]}
    return RequestPlan(operation,provider,client,target,method,url,body,start,end)

def report_preview(cfg,client,operation,start=None,end=None):
    p=report_plan(cfg,client,operation,start,end)
    r=p.preview()
    r["status"]="EXTENDED_PLAN_ONLY"
    r["provider_access"]="NOT_RUN"
    r["export_status"]="NOT_RUN"
    r["live_read_allowed"]=False
    r["limitations"]=[
        "Fixed first request only; no live pagination, response validation or export.",
        "Separate offline commands can assemble supported owner-supplied recorded reports; not live evidence.",
        "Provider identity and permissions must be independently verified.",
    ]
    if operation in GA4:
        r["limitations"] += ["Check dimension/metric compatibility for the actual property.",
                             "Do not sum distinct users or rates across date chunks.",
                             "This is a fixed report subset, not exact parity with a customized UI report."]
    if operation=="ga4.ecommerce":
        r["limitations"].append("Item-level quantity subset only; no revenue, refunds, or transaction reconciliation.")
    if operation in GSC:
        r["limitations"] += ["Search Analytics may omit rows; pagination is not proof of exhaustive coverage."]
    return r
