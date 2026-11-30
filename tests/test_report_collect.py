import csv
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked, CANCEL
from marketing_engine.report_collect import COLLECTABLE, OPTIONAL_REPORTS, collect, derive_page, execute_report, export_optional_capture, fetch_report_page
from marketing_engine.report_plans import REPORTS, report_plan
from marketing_engine.preflight import auth_plan
from marketing_engine import transport
from test_report_pages import ga4, gsc
from test_ads_pages import row, response

CFG={"schema_version":1,"live_reads_enabled":True,"clients":{"example":{
    "ads_customer_id":"1234567890","ga4_property_id":"123","gsc_property":"https://example.com/",
    "public_origin":"https://example.com","gbp_location_id":"123","merchant_account_id":"456",
    "youtube_channel_id":"UCabcdefghijklmnopqrstuv"}}}
A,B="2026-10-01","2026-10-31"
DAY={"year":2026,"month":10,"day":1}
END={"year":2026,"month":10,"day":28}
PERIOD={"firstDate":DAY,"lastDate":END}
KEYWORD={"searchKeyword":"=fixture","insightsValue":{"threshold":"12"}}
PRODUCT={"name":"accounts/456/products/en~US~sample","offerId":"sample"}
HEADERS=[{"name":x} for x in ("day","views","estimatedMinutesWatched")]

def crux(factor,history):
    record={"key":{"origin":"https://example.com","formFactor":factor}}
    record["collectionPeriods" if history else "collectionPeriod"]=[PERIOD] if history else PERIOD
    record["metrics"]={"largest_contentful_paint":
        {"percentilesTimeseries":{"p75s":[1200]}} if history else {"percentiles":{"p75":1200}}}
    return {"record":record}

FIXTURES={
    "ga4.stream_inventory":(None,None,{"dataStreams":[{"name":"properties/123/dataStreams/1","type":"WEB_DATA_STREAM","displayName":"Fixture","webStreamData":{"measurementId":"G-EXAMPLE"}}]}),
    "ga4.key_event_inventory":(None,None,{"keyEvents":[{"name":"properties/123/keyEvents/1","eventName":"purchase","countingMethod":"ONCE_PER_EVENT","custom":True,"defaultValue":{"numericValue":2.5,"currencyCode":"EUR"}}]}),
    "ga4.ads_link_inventory":(None,None,{"googleAdsLinks":[{"name":"properties/123/googleAdsLinks/1","customerId":"1234567890","adsPersonalizationEnabled":False,"creatorEmailAddress":"private@example.com"}]}),
    "ga4.bigquery_export":(None,None,{"bigqueryLinks":[{"name":"properties/123/bigQueryLinks/abc567","project":"projects/123456","dailyExportEnabled":True,"includeAdvertisingId":False,"datasetLocation":"EU"}]}),
    "gbp.place_actions":(None,None,{"placeActionLinks":[{"name":"locations/123/placeActionLinks/1","placeActionType":"APPOINTMENT","providerType":"MERCHANT","isEditable":True,"uri":"https://example.com/book"}]}),
    "youtube.channel_metadata":(None,None,{"kind":"youtube#channelListResponse","items":[{"id":CFG["clients"]["example"]["youtube_channel_id"],"snippet":{"title":"Fixture"},"statistics":{"viewCount":"120","subscriberCount":"12","videoCount":"4","hiddenSubscriberCount":False}}]}),
    "merchant.shipping_settings":(None,None,{"name":"accounts/456/shippingSettings","services":[{"serviceName":"Standard","active":True,"deliveryCountries":["NL","BE"],"currencyCode":"EUR","shipmentType":"DELIVERY"}]}),
    "merchant.return_policies":(None,None,{"onlineReturnPolicies":[{"name":"accounts/456/onlineReturnPolicies/1","returnPolicyId":"1","countries":["NL"],"policy":{"type":"NUMBER_OF_DAYS_AFTER_DELIVERY","days":"30"}}]}),
    "pagespeed.mobile_report":(None,None,{"lighthouseResult":{"requestedUrl":"https://example.com/","finalUrl":"https://example.com/","configSettings":{"formFactor":"mobile"},"categories":{"performance":{"score":.8}}}}),
    "crux.mobile_report":(None,None,crux("PHONE",False)),
    "ga4.realtime":(None,None,{"kind":"analyticsData#runRealtimeReport","metricHeaders":[{"name":"activeUsers"},{"name":"eventCount"}],"rowCount":1,"rows":[{"metricValues":[{"value":"2"},{"value":"3"}]}]}),
    "ga4.custom_dimensions":(None,None,{"customDimensions":[{"name":"properties/123/customDimensions/1","parameterName":"fixture","displayName":"Fixture","scope":"EVENT"}]}),
    "ga4.custom_metrics":(None,None,{"customMetrics":[{"name":"properties/123/customMetrics/1","parameterName":"fixture","displayName":"Fixture","scope":"EVENT","measurementUnit":"STANDARD"}]}),
    "merchant.data_sources":(None,None,{"dataSources":[{"name":"accounts/456/dataSources/1","dataSourceId":"1","displayName":"Fixture","input":"API","primaryProductDataSource":{}}]}),
    "ga4.retention":(None,None,{"name":"properties/123/dataRetentionSettings","eventDataRetention":"TWO_MONTHS"}),
    "ga4.attribution":(None,None,{"name":"properties/123/attributionSettings","reportingAttributionModel":"PAID_AND_ORGANIC_CHANNELS_DATA_DRIVEN"}),
    "gsc.sitemaps":(None,None,{"sitemap":[{"path":"https://example.com/sitemap.xml","errors":"0","warnings":"1"}]}),
    "pagespeed.desktop":(None,None,{"lighthouseResult":{"requestedUrl":"https://example.com/","finalUrl":"https://example.com/","configSettings":{"formFactor":"desktop"},"categories":{"performance":{"score":.9}}}}),
    "crux.desktop":(None,None,crux("DESKTOP",False)),
    "crux.history_mobile":(None,None,crux("PHONE",True)),
    "crux.history_desktop":(None,None,crux("DESKTOP",True)),
    "gbp.profile":(None,None,{"name":"locations/123","title":"Synthetic"}),
    "gbp.performance":(A,B,{"multiDailyMetricTimeSeries":[{"dailyMetricTimeSeries":[{"dailyMetric":"WEBSITE_CLICKS","timeSeries":{"datedValues":[{"date":DAY}]}}]}]}),
    "gbp.search_keywords":(A,B,{"searchKeywordsCounts":[KEYWORD]}),
    "merchant.products":(None,None,{"products":[PRODUCT]}),
    "merchant.issues":(None,None,{"results":[{"productView":{"id":"en~US~sample","offerId":"sample","aggregatedReportingContextStatus":"DISAPPROVED","itemIssues":[{}]}}]}),
    "merchant.performance":(A,B,{"results":[{"productPerformanceView":{"marketingMethod":"ORGANIC","clicks":"1","impressions":"4"}}]}),
    "youtube.performance":(A,B,{"columnHeaders":HEADERS,"rows":[[A,12.0,3.0]]})
}

class CollectionTests(unittest.TestCase):
    def run_collect(self,op,responses,a=None,b=None):
        calls=[]
        it=iter(responses)
        def receive(base,cursor):
            calls.append(derive_page(base,cursor))
            return next(it)
        blob,result=collect(CFG,"example",op,a,b,receive)
        return calls,list(csv.reader(io.StringIO(blob.decode()))),result

    def test_registry_and_optional_projections(self):
        self.assertEqual(COLLECTABLE,REPORTS)
        self.assertEqual(set(FIXTURES),OPTIONAL_REPORTS)
        for op,(a,b,data) in FIXTURES.items():
            with self.subTest(op=op):
                calls,table,result=self.run_collect(op,[data],a,b)
                self.assertEqual(len(calls),1)
                self.assertGreaterEqual(len(table),2)
                self.assertFalse(result["live_read_allowed"])
                self.assertEqual(result["provider_status"],"NOT_RUN")
                self.assertEqual(result["provider_identity"],"UNVERIFIED")
                self.assertEqual(result["report_completeness"],"UNVERIFIED")

    def test_ga4_and_gsc_reuse_validators(self):
        calls,table,r=self.run_collect("ga4.events_report",[ga4([("a","1")])],A,B)
        self.assertEqual(table[1],["a","1","0"])
        self.assertEqual(calls[0].body["offset"],"0")
        calls,table,r=self.run_collect("gsc.queries",[{"rows":[gsc(str(i)) for i in range(1000)]},{"rows":[gsc("last")]}],A,B)
        self.assertEqual([p.body["startRow"] for p in calls],[0,1000])
        self.assertEqual(r["rows"],1001)

    def test_ads_reuse_validators(self):
        calls,table,r=self.run_collect("ads.campaign_report",[response([row()],total=1)],A,B)
        self.assertEqual(r["rows"],1)
        self.assertIn("'=fixture",table[1])

    def test_token_paging_and_no_token_leak(self):
        calls,table,r=self.run_collect("merchant.products",[{"products":[PRODUCT],"nextPageToken":"x&y"},
            {"products":[{"name":"accounts/456/products/en~US~second","offerId":"second"}]}])
        self.assertIn("pageToken=x%26y",calls[1].url)
        self.assertEqual(r["rows"],2)
        self.assertNotIn("x&y",json.dumps(r))
        with self.assertRaisesRegex(Blocked,"REPORT_PAGE_TOKEN_REPEATED"):
            self.run_collect("merchant.products",[{"products":[PRODUCT],"nextPageToken":"x"}]*2)

    def test_wrong_target_and_bad_data(self):
        for op,values,a,b in [
            ("merchant.products",[{"products":[{"name":"accounts/999/products/wrong"}]}],None,None),
            ("gbp.profile",[{"name":"locations/999","title":"wrong"}],None,None),
            ("youtube.performance",[{"columnHeaders":HEADERS,"rows":[["2026-11-01",1,1]]}],A,B),
            ("gbp.search_keywords",[{"searchKeywordsCounts":[{"searchKeyword":"a","insightsValue":{"value":"1","threshold":"2"}}]}],A,B),
            ("gsc.queries",[{"rows":[gsc("a"),gsc("a")]}],A,B)]:
            with self.subTest(op=op),self.assertRaises(Blocked):
                self.run_collect(op,values,a,b)

    def test_missing_and_threshold_values_distinct(self):
        _,table,_=self.run_collect("gbp.search_keywords",[{"searchKeywordsCounts":[KEYWORD]}],A,B)
        self.assertEqual(table[1],["'=fixture","","12"])
        _,table,_=self.run_collect("youtube.performance",[{"columnHeaders":HEADERS}],A,B)
        self.assertEqual(len(table),1)
        a,b,data=FIXTURES["gbp.performance"]
        _,table,_=self.run_collect("gbp.performance",[data],a,b)
        self.assertEqual(table[1][-1],"0")

    def test_gated_execute_and_endpoint_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"config.json"; p.write_text(json.dumps(CFG))
            base=report_plan(CFG,"example","merchant.products")
            with patch("marketing_engine.transport.get_credential") as creds,patch("marketing_engine.transport._send_verified") as send:
                with self.assertRaisesRegex(Blocked,"LIVE_RUNTIME_NOT_RELEASED"):
                    execute_report(p,"example","merchant.products",None,None,base.digest)
                (p.parent/CANCEL).touch()
                with self.assertRaisesRegex(Blocked,"READS_STOPPED"):
                    execute_report(p,"example","merchant.products",None,None,base.digest)
                with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"):
                    fetch_report_page(replace(base,url="https://example.com/"),"","fixture")
                creds.assert_not_called();send.assert_not_called()

    def test_stop_between_pages(self):
        checks=[]
        def stop():
            checks.append(1)
            if len(checks)>2:
                raise Blocked("READS_STOPPED")
        with self.assertRaisesRegex(Blocked,"READS_STOPPED"):
            collect(CFG,"example","merchant.products",None,None,
                lambda base,cursor:{"products":[PRODUCT],"nextPageToken":"next"},before_page=stop)

    def test_optional_capture_binding_and_exclusive_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); c=p/"capture.json"; out=p/"review.csv"
            base=report_plan(CFG,"example","merchant.products")
            capture={"schema_version":1,"plan_sha256":base.digest,
                     "pages":[{"request_sha256":base.digest,"response":{"products":[PRODUCT]}}]}
            c.write_text(json.dumps(capture))
            r=export_optional_capture(CFG,"example","merchant.products",None,None,c,out)
            self.assertEqual(r["capture_origin"],"OWNER_SUPPLIED_UNVERIFIED")
            prior=out.read_bytes()
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                export_optional_capture(CFG,"example","merchant.products",None,None,c,out)
            self.assertEqual(out.read_bytes(),prior)
            capture["pages"][0]["request_sha256"]="0"*64;c.write_text(json.dumps(capture))
            with self.assertRaisesRegex(Blocked,"REPORT_PAGE_REQUEST_MISMATCH"):
                export_optional_capture(CFG,"example","merchant.products",None,None,c)

    def test_optional_auth_scopes(self):
        for provider in ("gbp","merchant","youtube"):
            r=auth_plan(CFG,"example",provider)
            self.assertEqual(r["scope_is_readonly"],provider=="youtube")
            self.assertEqual(r["provider_access"],"NOT_RUN")
        self.assertEqual(auth_plan(CFG,"example","youtube")["additional_required_scopes"],
            ["https://www.googleapis.com/auth/youtube.readonly"])
