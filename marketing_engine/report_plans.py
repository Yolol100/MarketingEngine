"""Fixed additional report request plans; collection remains runtime-gated."""
from urllib.parse import quote, urlencode
from datetime import date
from calendar import monthrange
from .core import Blocked, RequestPlan, valid_field, validate_dates
ADMIN_COLLECTIONS={
    "ga4.stream_inventory":("v1beta","dataStreams",50),
    "ga4.key_event_inventory":("v1beta","keyEvents",50),
    "ga4.ads_link_inventory":("v1beta","googleAdsLinks",50),
    "ga4.bigquery_export":("v1alpha","bigQueryLinks",50),
}
from .ads_report_plans import ADS_REPORTS, ads_plan

GA4 = {
    "ga4.ecommerce": (("itemId",), ("itemsViewed","itemsAddedToCart","itemsCheckedOut","itemsPurchased")),
    "ga4.revenue_daily": (("date",), ("ecommercePurchases","transactions","purchaseRevenue","refundAmount","totalRevenue")),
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
GSC_WEB = frozenset(GSC)
GSC_CHANNELS = {"gsc.image":"image","gsc.video":"video","gsc.news":"news",
                "gsc.discover":"discover","gsc.google_news":"googleNews"}
GSC.update({name:"page" for name in GSC_CHANNELS})
EXTRA_DATED = frozenset({"gbp.performance","gbp.search_keywords","merchant.performance","youtube.performance"})
EXTRA_REPORTS = EXTRA_DATED | {"gbp.profile","merchant.products","merchant.issues",
                              "crux.history_mobile","crux.history_desktop"}
REPORTS = EXTRA_REPORTS | frozenset(GA4) | frozenset(GSC) | frozenset(ADS_REPORTS) | {
    "ga4.retention","ga4.attribution","gsc.sitemaps","pagespeed.desktop","crux.desktop",
    "ga4.realtime","ga4.custom_dimensions","ga4.custom_metrics","merchant.data_sources",
    "pagespeed.mobile_report","crux.mobile_report","gbp.place_actions","youtube.channel_metadata",
    "merchant.shipping_settings","merchant.return_policies", *ADMIN_COLLECTIONS,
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
           "pagespeed":"public_origin","crux":"public_origin",
           "gbp":"gbp_location_id","merchant":"merchant_account_id","youtube":"youtube_channel_id"}[provider]
    mapping=cfg["clients"][client]
    if field not in mapping:
        raise Blocked("TARGET_NOT_CONFIGURED")
    target=mapping[field]
    valid_field(field,target)
    validate_dates(start,end,operation in GA4 or operation in GSC or operation in EXTRA_DATED)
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
              "type":GSC_CHANNELS.get(operation,"web"),"dataState":"final","rowLimit":1000,"startRow":0}
    elif operation in ADMIN_COLLECTIONS:
        version,collection,size=ADMIN_COLLECTIONS[operation]
        url=f"https://analyticsadmin.googleapis.com/{version}/properties/{target}/{collection}?pageSize={size}"
    elif operation=="gbp.place_actions":
        url=f"https://mybusinessplaceactions.googleapis.com/v1/locations/{target}/placeActionLinks?pageSize=10"
    elif operation=="youtube.channel_metadata":
        url="https://www.googleapis.com/youtube/v3/channels?"+urlencode({"id":target,"part":"snippet,statistics","maxResults":1})
    elif operation in ("merchant.shipping_settings","merchant.return_policies"):
        url=f"https://merchantapi.googleapis.com/accounts/v1/accounts/{target}/"
        url+="shippingSettings" if operation=="merchant.shipping_settings" else "onlineReturnPolicies?pageSize=100"
    elif operation=="ga4.realtime":
        method="POST"
        url=f"https://analyticsdata.googleapis.com/v1beta/properties/{target}:runRealtimeReport"
        body={"metrics":[{"name":"activeUsers"},{"name":"eventCount"}],"limit":"1",
              "minuteRanges":[{"startMinutesAgo":29,"endMinutesAgo":0}],"returnPropertyQuota":True}
    elif operation in ("ga4.custom_dimensions","ga4.custom_metrics"):
        collection="customDimensions" if operation=="ga4.custom_dimensions" else "customMetrics"
        url=f"https://analyticsadmin.googleapis.com/v1beta/properties/{target}/{collection}?pageSize=200"
    elif operation=="merchant.data_sources":
        url=f"https://merchantapi.googleapis.com/datasources/v1/accounts/{target}/dataSources?pageSize=100"
    elif operation=="ga4.retention":
        url=f"https://analyticsadmin.googleapis.com/v1beta/properties/{target}/dataRetentionSettings"
    elif operation=="ga4.attribution":
        url=f"https://analyticsadmin.googleapis.com/v1alpha/properties/{target}/attributionSettings"
    elif operation=="gsc.sitemaps":
        url="https://www.googleapis.com/webmasters/v3/sites/"+quote(target,safe="")+"/sitemaps"
    elif operation in ("pagespeed.desktop","pagespeed.mobile_report"):
        url="https://www.googleapis.com/pagespeedonline/v5/runPagespeed?"+urlencode(
            {"url":target+"/","strategy":"desktop" if operation=="pagespeed.desktop" else "mobile","category":"performance"})
    elif operation=="gbp.profile":
        url=f"https://mybusinessbusinessinformation.googleapis.com/v1/locations/{target}?"+urlencode(
            {"readMask":"name,title,categories,websiteUri,regularHours,metadata"})
    elif operation=="gbp.performance":
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        metrics=("WEBSITE_CLICKS","CALL_CLICKS","BUSINESS_DIRECTION_REQUESTS",
                 "BUSINESS_IMPRESSIONS_DESKTOP_MAPS","BUSINESS_IMPRESSIONS_MOBILE_MAPS",
                 "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH","BUSINESS_IMPRESSIONS_MOBILE_SEARCH")
        query=[("dailyMetrics",m) for m in metrics]
        for edge,day in (("start_date",a),("end_date",b)):
            query.extend((f"dailyRange.{edge}.{part}",getattr(day,part)) for part in ("year","month","day"))
        url=f"https://businessprofileperformance.googleapis.com/v1/locations/{target}:fetchMultiDailyMetricsTimeSeries?"+urlencode(query)
    elif operation=="gbp.search_keywords":
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        if a.day!=1 or b.day!=monthrange(b.year,b.month)[1]:
            raise Blocked("FULL_MONTHS_REQUIRED")
        query={"monthlyRange.start_month.year":a.year,"monthlyRange.start_month.month":a.month,
               "monthlyRange.end_month.year":b.year,"monthlyRange.end_month.month":b.month,"pageSize":100}
        url=f"https://businessprofileperformance.googleapis.com/v1/locations/{target}/searchkeywords/impressions/monthly?"+urlencode(query)
    elif operation=="merchant.products":
        url=f"https://merchantapi.googleapis.com/products/v1/accounts/{target}/products?pageSize=100"
    elif operation in ("merchant.issues","merchant.performance"):
        method="POST"
        url=f"https://merchantapi.googleapis.com/reports/v1/accounts/{target}/reports:search"
        query=("SELECT id, offer_id, aggregated_reporting_context_status, item_issues FROM product_view"
               if operation=="merchant.issues" else
               f"SELECT marketing_method, clicks, impressions FROM product_performance_view WHERE date BETWEEN '{start}' AND '{end}' GROUP BY marketing_method")
        body={"query":query,"pageSize":1000}
    elif operation=="youtube.performance":
        url="https://youtubeanalytics.googleapis.com/v2/reports?"+urlencode(
            {"ids":"channel=="+target,"startDate":start,"endDate":end,
             "metrics":"views,estimatedMinutesWatched","dimensions":"day"})
    elif operation in ("crux.desktop","crux.mobile_report","crux.history_mobile","crux.history_desktop"):
        method="POST"
        history=operation.startswith("crux.history_")
        url="https://chromeuxreport.googleapis.com/v1/records:"+("queryHistoryRecord" if history else "queryRecord")
        body={"origin":target,"formFactor":"PHONE" if operation in ("crux.history_mobile","crux.mobile_report") else "DESKTOP","metrics":[
            "largest_contentful_paint","interaction_to_next_paint","cumulative_layout_shift"]}
        if history:
            body["collectionPeriodCount"]=12
    else:
        raise Blocked("UNSUPPORTED_REPORT")
    return RequestPlan(operation,provider,client,target,method,url,body,start,end)

def report_preview(cfg,client,operation,start=None,end=None):
    p=report_plan(cfg,client,operation,start,end)
    r=p.preview()
    r["status"]="FIXED_COLLECTION_ROUTE_RUNTIME_BLOCKED"
    r["provider_access"]="NOT_RUN"
    r["export_status"]="NOT_RUN"
    r["live_read_allowed"]=False
    r["limitations"]=[
        "The read-report route derives bounded pages and validates/exports responses; real transport remains gated.",
        "Separate offline commands assemble owner-supplied recorded reports; not live evidence.",
        "Provider identity and permissions must be independently verified.",
    ]
    if operation in GA4:
        r["limitations"] += ["Check dimension/metric compatibility for the actual property.",
                             "Do not sum distinct users or rates across date chunks.",
                             "This is a fixed report subset, not exact parity with a customized UI report."]
    if operation=="ga4.ecommerce":
        r["limitations"].append("Item-level quantities only; use ga4.revenue_daily for daily monetary metrics, not order-level reconciliation.")
    if operation=="ga4.revenue_daily":
        r["limitations"].append("Daily property-currency metrics, not reconciled order records; transactions can include refund events.")
    if operation.startswith("ads.") and operation in ("ads.performance_max","ads.shopping","ads.video_display_demand_gen"):
        r["limitations"].append("Campaign-level totals by selected channel, not asset-group, product or placement detail.")
    if operation in GSC:
        r["limitations"] += ["Search Analytics may omit rows; pagination is not proof of exhaustive coverage."]
    if operation in EXTRA_REPORTS:
        r["limitations"].append("Optional Google product; fixed response projection only. Check eligibility, scope, quotas and costs.")
    if operation=="gbp.search_keywords":
        r["limitations"].append("Monthly privacy thresholds are not zero counts.")
    if operation.startswith("crux.history_"):
        r["limitations"].append("Overlapping 28-day field-data periods; do not sum them.")
    return r
