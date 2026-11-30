import csv
import io
import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from dataclasses import replace
from contextlib import redirect_stdout
from unittest.mock import patch
from marketing_engine.core import Blocked,CANCEL
from marketing_engine.parameter_collect import OPERATIONS,build,page_plan,collect,execute,fetch_page,export_recorded_planning
from marketing_engine.planning_results import CHANGE_MASK
from marketing_engine.cli import main
from marketing_engine.export_coverage import google_checklist

CFG={"schema_version":1,"live_reads_enabled":True,"clients":{"example":{
    "ads_customer_id":"1234567890","ads_login_customer_id":"9876543210",
    "ga4_property_id":"123","gsc_property":"https://example.com/"}}}
BASE={"geo_ids":["2528"],"language_id":"1010","keywords":["fixture keyword","another keyword"],"network":"GOOGLE_SEARCH"}
TODAY=datetime.now(timezone.utc).date()
HISTORY={**BASE,"start_month":(TODAY.replace(day=1)-timedelta(days=60)).strftime("%Y-%m"),
         "end_month":(TODAY.replace(day=1)-timedelta(days=1)).strftime("%Y-%m")}
FORECAST={"geo_ids":["2528"],"language_id":"1010","ad_groups":[[{"text":"fixture","match_type":"EXACT"}]],
          "daily_budget_micros":20000000,"max_cpc_bid_micros":1000000,"currency":"EUR",
          "start_date":(TODAY+timedelta(days=3)).isoformat(),"end_date":(TODAY+timedelta(days=15)).isoformat()}
CHANGES={"window_days":14,"account_today":TODAY.isoformat()}
YESTERDAY=(TODAY-timedelta(days=1)).isoformat()
METRICS={"avgMonthlySearches":"100","competition":"HIGH","competitionIndex":"75","lowTopOfPageBidMicros":"100000",
         "highTopOfPageBidMicros":"200000","monthlySearchVolumes":[{"year":HISTORY["end_month"][:4],
         "month":datetime.strptime(HISTORY["end_month"],"%Y-%m").strftime("%B").upper(),"monthlySearches":"0"}]}
IDEA={"text":"=fixture keyword","keywordIdeaMetrics":METRICS}
RULE={"name":"properties/123/dataStreams/456/eventCreateRules/1","destinationEvent":"fixture",
      "eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":"fixture"}]}
def change(i=1,stamp=None,target="1234567890"):
    return {"changeEvent":{"resourceName":f"customers/{target}/changeEvents/100~1~{i}",
        "changeDateTime":stamp or YESTERDAY+" 10:30:00.123456","changeResourceType":"CAMPAIGN",
        "resourceChangeOperation":"UPDATE","clientType":"GOOGLE_ADS_API","userEmail":"do-not-export@example.com"}}
def change_response(rows,**extra):
    return {"fieldMask":",".join(sorted(CHANGE_MASK)),"results":rows,**extra}

class ParameterCollectionTests(unittest.TestCase):
    def run_collect(self,operation,params,responses,start=None,end=None):
        requests=[]; it=iter(responses)
        def receive(base,token):
            requests.append(page_plan(base,token)); return next(it)
        blob,result=collect(CFG,"example",operation,params,start,end,receive)
        return requests,list(csv.reader(io.StringIO(blob.decode()))) if blob else None,result
    def test_ideas_short_page_with_token_and_csv_safety(self):
        requests,table,r=self.run_collect("ads.keyword_ideas",BASE,
            [{"results":[IDEA],"nextPageToken":"x&y","totalSize":"2"},
             {"results":[{"text":"second","keywordIdeaMetrics":{}}],"totalSize":"2"}])
        self.assertEqual(requests[1].body["pageToken"],"x&y")
        self.assertEqual(r["items"],2)
        self.assertEqual(r["csv_rows"],3)
        self.assertEqual(table[1][0],"'=fixture keyword")
        self.assertEqual(table[2][3],"0")
        self.assertEqual(table[3][4],"")
        self.assertNotIn("x&y",json.dumps(r))
        self.assertEqual(r["provider_status"],"NOT_RUN")
    def test_ideas_duplicates_totals_and_limits(self):
        for responses in (
            [{"results":[IDEA],"nextPageToken":"x"},{"results":[IDEA]}],
            [{"results":[IDEA],"nextPageToken":"x"},{"results":[],"nextPageToken":"x"}],
            [{"results":[IDEA],"totalSize":"2"}],
            [{"results":[IDEA],"nextPageToken":"x","totalSize":"2"},{"results":[],"totalSize":"3"}],
            [{"results":[{**IDEA,"keywordIdeaMetrics":{"competitionIndex":"101"}}]}],
            [{"results":[{**IDEA,"keywordIdeaMetrics":{"lowTopOfPageBidMicros":"2","highTopOfPageBidMicros":"1"}}]}],
            [{}]):
            with self.subTest(responses=responses),self.assertRaises(Blocked):
                self.run_collect("ads.keyword_ideas",BASE,responses)
    def test_history_close_variants_missing_and_month_range(self):
        row={"text":"fixture keyword","closeVariants":["another keyword"],"keywordMetrics":METRICS}
        _,table,r=self.run_collect("ads.keyword_history",HISTORY,[{"results":[row]}])
        self.assertEqual(r["missing_requested_keyword_count"],0)
        self.assertIn("another keyword",table[1][-1])
        _,_,r=self.run_collect("ads.keyword_history",HISTORY,[{"results":[{**row,"closeVariants":[]}]}])
        self.assertEqual(r["missing_requested_keyword_count"],1)
        for bad in ({**row,"text":"unbound","closeVariants":[]},
                    {**row,"keywordMetrics":{"monthlySearchVolumes":[{"year":"2000","month":"JANUARY"}]}},
                    {**row,"keywordMetrics":{"monthlySearchVolumes":METRICS["monthlySearchVolumes"]*2}}):
            with self.assertRaises(Blocked):
                self.run_collect("ads.keyword_history",HISTORY,[{"results":[bad]}])
    def test_forecast_v26_no_legacy_metrics(self):
        _,table,r=self.run_collect("ads.keyword_forecast",FORECAST,[{"campaignForecastMetrics":{
            "clicks":12.5,"costMicros":"1000000","averageCpcMicros":"80000"}}])
        self.assertEqual(table[1][0],"EUR")
        self.assertEqual(table[1][-3:],[ "12.5","1000000","80000"])
        self.assertEqual(r["forecast_scope"],"MANUAL_CPC_SIMULATION_ONLY")
        for bad in ({"impressions":100},{"clicks":0,"averageCpcMicros":"1"},{"clicks":-1},{"clicks":True},{}):
            with self.assertRaises(Blocked):
                self.run_collect("ads.keyword_forecast",FORECAST,[{"campaignForecastMetrics":bad}])
    def test_change_identity_window_order_and_privacy(self):
        _,table,r=self.run_collect("ads.change_history",CHANGES,[change_response([change(1),change(2)])])
        self.assertEqual(r["items"],2)
        self.assertFalse(r["change_query_limit_reached"])
        self.assertNotIn("do-not-export",str(table)+json.dumps(r))
        for rows in ([change(target="9999999999")],[change(stamp=TODAY.isoformat()+" 10:00:00")],
                     [change(1),change(1)],[change(1,stamp=YESTERDAY+" 09:00:00"),change(2)]):
            with self.assertRaises(Blocked):
                self.run_collect("ads.change_history",CHANGES,[change_response(rows)])
    def test_targeted_collection_and_pagination(self):
        requests,blob,r=self.run_collect("ga4.event_create_rules",{"stream_id":"456"},[
            {"eventCreateRules":[RULE],"nextPageToken":"x&y"},
            {"eventCreateRules":[{**RULE,"name":RULE["name"][:-1]+"2"}]}])
        self.assertIsNone(blob)
        self.assertIn("pageToken=x%26y",requests[1].url)
        self.assertEqual(r["rule_count"],2)
        _,_,r=self.run_collect("gsc.url_inspection",{"inspection_url":"https://example.com/a"},[
            {"inspectionResult":{"indexStatusResult":{"verdict":"PASS","pageFetchState":"SUCCESSFUL"}}}])
        self.assertEqual(r["index_status"]["verdict"],"PASS")
        self.assertEqual(r["live_http_status"],"NOT_RUN")
    def test_gbp_review_collection_privacy_and_scope(self):
        cfg={**CFG,"clients":{"example":{**CFG["clients"]["example"],"gbp_location_id":"456"}}}
        params={"account_id":"123"}
        base="accounts/123/locations/456/reviews/"
        first={"name":base+"r1","reviewId":"r1","starRating":"FIVE",
               "comment":"PRIVATE_REVIEW","reviewer":{"displayName":"PRIVATE_PERSON"},
               "reviewReply":{"comment":"PRIVATE_REPLY"}}
        second={"name":base+"r2","reviewId":"r2","starRating":"THREE"}
        p1={"reviews":[first],"totalReviewCount":2,"averageRating":4.0,"nextPageToken":"x&y"}
        p2={"reviews":[second],"totalReviewCount":2,"averageRating":4.0}
        def run(pages):
            requests=[]; it=iter(pages)
            def get(plan,token):
                requests.append(page_plan(plan,token));return next(it)
            blob,result=collect(cfg,"example","gbp.reviews",params,None,None,get)
            return requests,blob,result
        requests,blob,result=run([p1,p2])
        self.assertIsNone(blob)
        self.assertIn("pageToken=x%26y",requests[1].url)
        self.assertEqual(result["review_count"],2)
        self.assertEqual(result["rating_distribution"],{"FIVE":1,"THREE":1})
        self.assertEqual(result["reviews_with_reply"],1)
        self.assertNotIn("PRIVATE_",json.dumps(result))
        self.assertNotIn("r1",json.dumps(result))
        self.assertEqual(result["provider_status"],"NOT_RUN")
        for bad in (
            {**p2,"totalReviewCount":3},
            {**p2,"averageRating":3},
            {**p2,"reviews":[first]},
            {**p2,"reviews":[{**second,"name":"accounts/123/locations/999/reviews/r2"}]},
            {**p2,"reviews":[{**second,"starRating":"STAR_RATING_UNSPECIFIED"}]},
            {**p2,"nextPageToken":"x&y"},
            {**p2,"reviews":[]},
        ):
            with self.subTest(bad=bad), self.assertRaises(Blocked):
                run([p1,bad])
        self.assertEqual(run([{"totalReviewCount":0}])[2]["review_count"],0)
        with self.assertRaises(Blocked):
            build(cfg,"example","gbp.reviews",{"account_id":"123/other"})
    def test_stop_and_real_execution_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); config=p/"config.json"; params=p/"params.json"
            config.write_text(json.dumps(CFG));params.write_text(json.dumps(BASE))
            base=build(CFG,"example","ads.keyword_ideas",BASE)
            with patch("marketing_engine.transport.get_credential") as creds,patch("marketing_engine.transport._send_verified") as send:
                with self.assertRaisesRegex(Blocked,"LIVE_RUNTIME_NOT_RELEASED"):
                    execute(config,"example","ads.keyword_ideas",params,None,None,base.digest)
                (p/CANCEL).touch()
                with self.assertRaisesRegex(Blocked,"READS_STOPPED"):
                    execute(config,"example","ads.keyword_ideas",params,None,None,base.digest)
                with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"):
                    fetch_page(CFG,"example","ads.keyword_ideas",BASE,None,None,replace(base,url="https://evil.example"),"","fixture")
                creds.assert_not_called();send.assert_not_called()
        calls=[]
        def stop():
            calls.append(1)
            if len(calls)>2:
                raise Blocked("READS_STOPPED")
        with self.assertRaisesRegex(Blocked,"READS_STOPPED"):
            collect(CFG,"example","ads.keyword_ideas",BASE,None,None,
                    lambda p,t:{"results":[IDEA],"nextPageToken":"x"},before_page=stop)
    def test_recorded_capture_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); capture=p/"capture.json"; out=p/"result.csv"
            base=build(CFG,"example","ads.keyword_ideas",BASE)
            data={"schema_version":1,"parameters":BASE,"plan_sha256":base.digest,
                  "pages":[{"request_sha256":base.digest,"response":{"results":[IDEA]}}]}
            capture.write_text(json.dumps(data))
            r=export_recorded_planning(CFG,"example","ads.keyword_ideas",capture,out)
            self.assertEqual(r["capture_origin"],"OWNER_SUPPLIED_UNVERIFIED")
            old=out.read_bytes()
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                export_recorded_planning(CFG,"example","ads.keyword_ideas",capture,out)
            self.assertEqual(out.read_bytes(),old)
            data["pages"][0]["request_sha256"]="0"*64;capture.write_text(json.dumps(data))
            with self.assertRaisesRegex(Blocked,"REPORT_PAGE_REQUEST_MISMATCH"):
                export_recorded_planning(CFG,"example","ads.keyword_ideas",capture)
            config=p/"config.json";config.write_text(json.dumps(CFG))
            params=p/"params.json";params.write_text(json.dumps(BASE))
            stream=io.StringIO()
            with redirect_stdout(stream):
                rc=main(["read-parameterized","--config",str(config),"--client","example","--operation","ads.keyword_ideas","--parameters",str(params),"--confirm-plan",base.digest])
            self.assertEqual(rc,2)
            self.assertEqual(json.loads(stream.getvalue())["code"],"LIVE_RUNTIME_NOT_RELEASED")
    def test_registry_and_cli_counts(self):
        self.assertEqual(len(OPERATIONS),10)
        r=google_checklist(True)["summary"]
        self.assertEqual(r["collection_operation_count"],91)
        self.assertEqual(r["parameterized_collection_operation_count"],10)
        self.assertEqual(r["extended_plan_only"],0)
        self.assertEqual(r["verified_exports"],0)
