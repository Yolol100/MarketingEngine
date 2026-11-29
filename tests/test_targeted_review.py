import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.targeted_plans import targeted_plan
from marketing_engine.targeted_review import review_capture, page_digest
from marketing_engine.cli import main

CFG={"clients":{"example":{"ga4_property_id":"123456789","gsc_property":"https://example.com/"}}}
A,B="2026-10-01","2026-10-31"
FUNNEL={"event_names":["start","done"],"is_open":False,"direct":[False],"within_seconds":[3600]}
def capture(op,params,pages,a=None,b=None):
    p=targeted_plan(CFG,"example",op,params,a,b)
    return {"schema_version":1,"parameters":params,"plan_sha256":p.digest,
            "pages":[{"request_sha256":page_digest(p,t),"response":r} for t,r in pages]}
def run(op,params,pages,a=None,b=None):
    return review_capture(CFG,"example",op,capture(op,params,pages,a,b),a,b)

class TargetedReviewTests(unittest.TestCase):
    def test_measurement_master_and_unknown(self):
        op="ga4.enhanced_measurement"; params={"stream_id":"456"}
        data={"name":"properties/123456789/dataStreams/456/enhancedMeasurementSettings",
              "streamEnabled":False,"formInteractionsEnabled":True,"searchQueryParameter":"private"}
        r=run(op,params,[("",data)])
        self.assertFalse(r["effective_flags_if_capture_accurate"]["formInteractionsEnabled"])
        self.assertIsNone(r["configured_flags"]["fileDownloadsEnabled"])
        self.assertNotIn("private",json.dumps(r))
        data["streamEnabled"]=True
        self.assertIsNone(run(op,params,[("",data)])["effective_flags_if_capture_accurate"]["fileDownloadsEnabled"])
        data["name"]="properties/123456789/dataStreams/999/enhancedMeasurementSettings"
        with self.assertRaises(Blocked):
            run(op,params,[("",data)])
    def test_rules_pagination_and_mismatch(self):
        op="ga4.event_create_rules"; params={"stream_id":"456"}
        first={"name":"properties/123456789/dataStreams/456/eventCreateRules/1","destinationEvent":"private_event",
               "eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":"fixture"}]}
        second={**first,"name":"properties/123456789/dataStreams/456/eventCreateRules/2"}
        a={"eventCreateRules":[first],"nextPageToken":"opaque"}
        b={"eventCreateRules":[second]}
        r=run(op,params,[("",a),("opaque",b)])
        self.assertEqual(r["rule_count"],2)
        self.assertNotIn("private_event",json.dumps(r))
        for pages in ([("",a)], [("",a),("wrong",b)], [("",a),("opaque",{"eventCreateRules":[first]})],
                      [("",{})],[("",{"eventCreateRules":[],"nextPageToken":"same"}),("same",{"eventCreateRules":[],"nextPageToken":"same"})]):
            with self.assertRaises(Blocked):
                run(op,params,pages)
    def test_edit_orders(self):
        op="ga4.event_edit_rules"; params={"stream_id":"456"}
        r={"name":"properties/123456789/dataStreams/456/eventEditRules/1","displayName":"private",
           "eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":"fixture"}],"parameterMutations":[{"parameter":"name","parameterValue":"fixture"}],"processingOrder":"0"}
        self.assertEqual(run(op,params,[("",{"eventEditRules":[r]})])["rule_count"],1)
        with self.assertRaises(Blocked):
            run(op,params,[("",{"eventEditRules":[r,{**r,"name":r["name"][:-1]+"2"}]})])
    def test_inspection_never_live(self):
        op="gsc.url_inspection"; params={"inspection_url":"https://example.com/private"}
        data={"inspectionResult":{"indexStatusResult":{"verdict":"NEUTRAL","pageFetchState":"NOT_FOUND",
            "googleCanonical":"https://elsewhere.org/private"}}}
        r=run(op,params,[("",data)])
        self.assertEqual(r["index_status"]["pageFetchState"],"NOT_FOUND")
        self.assertEqual(r["canonical_comparison"]["googleCanonical"],"DIFFERENT")
        self.assertEqual(r["live_http_status"],"NOT_RUN")
        self.assertNotIn("/private",json.dumps(r))
        data["inspectionResult"]["indexStatusResult"]["verdict"]="private-string"
        with self.assertRaises(Blocked):
            run(op,params,[("",data)])
    def test_funnel_cross_checks_and_no_zero_imputation(self):
        op="ga4.funnel"
        def part(metrics,values):
            return {"dimensionHeaders":[{"name":"funnelStepName"}],"metricHeaders":[{"name":k} for k in metrics],
                "rows":[{"dimensionValues":[{"value":name}],"metricValues":[{"value":v} for v in numbers]}
                        for name,numbers in values]}
        table=part(("activeUsers","funnelStepCompletionRate","funnelStepAbandonments","funnelStepAbandonmentRate"),
                   [("1. Step 1",["10","0.4","6","0.6"])])
        vis=part(("activeUsers",),[("1. Step 1",["10"])])
        data={"kind":"analyticsData#runFunnelReport","funnelTable":table,"funnelVisualization":vis}
        r=run(op,FUNNEL,[("",data)],A,B)
        self.assertEqual(r["steps"][0]["metrics"]["activeUsers"],10)
        self.assertEqual(r["steps"][1]["data_status"],"UNREPORTED")
        self.assertIsNone(r["steps"][1]["metrics"])
        vis["rows"][0]["metricValues"][0]["value"]="11"
        with self.assertRaises(Blocked):
            run(op,FUNNEL,[("",data)],A,B)
    def test_cli_never_network_and_tampered_digest(self):
        op="gsc.url_inspection";params={"inspection_url":"https://example.com/private"}
        cap=capture(op,params,[("",{"inspectionResult":{"indexStatusResult":{"verdict":"PASS"}}})])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"fixture.json";path.write_text(json.dumps(cap))
            args=["review-targeted-capture","--config","private","--client","example","--operation",op,"--capture",str(path)]
            for good in (True,False):
                if not good:
                    cap["pages"][0]["request_sha256"]="0"*64
                    path.write_text(json.dumps(cap))
                out=io.StringIO()
                with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.cli.execute") as live,redirect_stdout(out):
                    rc=main(args)
                    live.assert_not_called()
                self.assertEqual(rc,0 if good else 2)
                self.assertNotIn("/private",out.getvalue())

    def test_rule_required_fields_and_duplicate_mutations(self):
        op="ga4.event_create_rules"; params={"stream_id":"456"}
        base={"name":"properties/123456789/dataStreams/456/eventCreateRules/1",
              "destinationEvent":"fixture","eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":"test"}]}
        for delta in ({"eventConditions":[{"field":"eventName"}]},
                      {"eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":False}]},
                      {"eventConditions":[{"field":"eventName","comparisonType":"COMPARISON_TYPE_UNSPECIFIED","value":"test"}]},
                      {"parameterMutations":[{"parameter":"foo"}]},
                      {"parameterMutations":[{"parameter":"foo","parameterValue":"x"},{"parameter":"foo","parameterValue":"y"}]}):
            with self.subTest(delta=delta),self.assertRaises(Blocked):
                run(op,params,[("",{"eventCreateRules":[{**base,**delta}]})])
        self.assertEqual(run(op,params,[("",{"eventCreateRules":[base]})])["rule_count"],1)

    def test_measurement_name_only_and_inspection_context(self):
        op="ga4.enhanced_measurement"; params={"stream_id":"456"}
        r=run(op,params,[("",{"name":"properties/123456789/dataStreams/456/enhancedMeasurementSettings"})])
        self.assertEqual(r["explicit_flag_evidence"],"NONE")
        self.assertEqual(r["query_parameter_presence"]["searchQueryParameter"],"UNREPORTED")
        op="gsc.url_inspection"; params={"inspection_url":"https://example.com/page"}
        index={"lastCrawlTime":"2026-10-01T12:34:56.123456789Z","coverageState":"private",
               "sitemap":["https://example.com/private-sitemap"],"referringUrls":[]}
        r=run(op,params,[("",{"inspectionResult":{"indexStatusResult":index}})])
        self.assertEqual(r["reported_sitemap_count"],1)
        self.assertEqual(r["reported_referring_url_count"],0)
        self.assertTrue(r["coverage_state_present"])
        self.assertNotIn("private",json.dumps(r))
        index["lastCrawlTime"]="2026-02-30T12:34:56Z"
        with self.assertRaises(Blocked):
            run(op,params,[("",{"inspectionResult":{"indexStatusResult":index}})])

    def test_funnel_consistency_and_sampling_counts(self):
        op="ga4.funnel"
        metrics=("activeUsers","funnelStepCompletionRate","funnelStepAbandonments","funnelStepAbandonmentRate")
        def part(names,values):
            return {"dimensionHeaders":[{"name":"funnelStepName"}],"metricHeaders":[{"name":k} for k in names],
                    "rows":[{"dimensionValues":[{"value":"1. Step 1"}],"metricValues":[{"value":v} for v in values]}]}
        table=part(metrics,["10","0.4","6","0.6"])
        table["metadata"]={"samplingMetadatas":[{"samplesReadCount":"50","samplingSpaceSize":"100"}]}
        vis=part(("activeUsers",),["10"])
        data={"kind":"analyticsData#runFunnelReport","funnelTable":table,"funnelVisualization":vis}
        r=run(op,FUNNEL,[("",data)],A,B)
        self.assertEqual(r["table_sampling"]["recorded_counts"],{"samplesReadCount":50,"samplingSpaceSize":100})
        for values in (["10","0.4","11","0.6"],["10","0.9","6","0.6"],["10","0.5","6","0.5"]):
            table["rows"][0]["metricValues"]=[{"value":v} for v in values]
            with self.assertRaisesRegex(Blocked,"TARGETED_FUNNEL_INCONSISTENT_METRICS"):
                run(op,FUNNEL,[("",data)],A,B)

    def test_empty_and_missing_coverage_distinct(self):
        op="gsc.url_inspection"; params={"inspection_url":"https://example.com/page"}
        for index,present,nonempty in (({},False,None),({"coverageState":""},True,False),
                                       ({"coverageState":"recorded"},True,True)):
            r=run(op,params,[("",{"inspectionResult":{"indexStatusResult":index}})])
            self.assertIs(r["coverage_state_present"],present)
            self.assertIs(r["coverage_state_nonempty"],nonempty)
            self.assertEqual(r["context_count_scope"],"REPORTED_LIST_ENTRIES_NOT_UNIQUE_OR_URL_VALIDATED")

    def test_edit_mutations_required_and_master_switch(self):
        op="ga4.event_edit_rules"; params={"stream_id":"456"}
        base={"name":"properties/123456789/dataStreams/456/eventEditRules/1","displayName":"fixture",
              "eventConditions":[{"field":"eventName","comparisonType":"EQUALS","value":"test"}]}
        for delta in ({},{"parameterMutations":[]}):
            with self.assertRaises(Blocked):
                run(op,params,[("",{"eventEditRules":[{**base,**delta}]})])
        op="ga4.enhanced_measurement"
        data={"name":"properties/123456789/dataStreams/456/enhancedMeasurementSettings","streamEnabled":False}
        r=run(op,params,[("",data)])
        self.assertEqual(r["explicit_flag_evidence"],"PARTIAL")
        self.assertIsNone(r["configured_flags"]["scrollsEnabled"])
        self.assertIs(r["effective_flags_if_capture_accurate"]["scrollsEnabled"],False)

    def test_funnel_boundary_and_invalid_sampling(self):
        op="ga4.funnel"
        metrics=("activeUsers","funnelStepCompletionRate","funnelStepAbandonments","funnelStepAbandonmentRate")
        def part(names,rows):
            return {"dimensionHeaders":[{"name":"funnelStepName"}],"metricHeaders":[{"name":k} for k in names],
                    "rows":[{"dimensionValues":[{"value":label}],"metricValues":[{"value":v} for v in vals]}
                            for label,vals in rows]}
        table=part(metrics,[("1. Step 1",["10","0.400001","6","0.6"]),("2. Step 2",["4","0","0","0"])])
        vis=part(("activeUsers",),[("1. Step 1",["10"]),("2. Step 2",["4"])])
        data={"kind":"analyticsData#runFunnelReport","funnelTable":table,"funnelVisualization":vis}
        r=run(op,FUNNEL,[("",data)],A,B)
        self.assertEqual(r["final_step_rate_relationship"],"NOT_ASSERTED")
        self.assertEqual(r["table_sampling"],{"status":"NO_SAMPLING_METADATA_REPORTED","recorded_counts":None})
        table["rows"][0]["metricValues"]=[{"value":v} for v in ("10","0.400002","6","0.599999")]
        with self.assertRaisesRegex(Blocked,"TARGETED_FUNNEL_INCONSISTENT_METRICS"):
            run(op,FUNNEL,[("",data)],A,B)
        table["rows"][0]["metricValues"]=[{"value":v} for v in ("0","0","0","0")]
        vis["rows"][0]["metricValues"][0]["value"]="0"
        self.assertEqual(run(op,FUNNEL,[("",data)],A,B)["steps"][0]["metrics"]["activeUsers"],0)
        table["rows"][0]["metricValues"][1]["value"]="0.1"
        with self.assertRaisesRegex(Blocked,"TARGETED_FUNNEL_INCONSISTENT_METRICS"):
            run(op,FUNNEL,[("",data)],A,B)
        table["rows"][0]["metricValues"][1]["value"]="0"
        for bad in ({"samplesReadCount":"101","samplingSpaceSize":"100"},{"samplesReadCount":"1","samplingSpaceSize":"0"},
                    {"samplesReadCount":1,"samplingSpaceSize":"100"}):
            table["metadata"]={"samplingMetadatas":[bad]}
            with self.assertRaises(Blocked):
                run(op,FUNNEL,[("",data)],A,B)

    def test_cli_capture_hash_exact_bytes(self):
        import hashlib
        op="gsc.url_inspection"; params={"inspection_url":"https://example.com/page"}
        cap=capture(op,params,[("",{"inspectionResult":{"indexStatusResult":{"verdict":"PASS"}}})])
        raw=(json.dumps(cap,indent=2)+"\n  \n").encode()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.json";p.write_bytes(raw)
            out=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),redirect_stdout(out):
                rc=main(["review-targeted-capture","--config","private","--client","example","--operation",op,"--capture",str(p)])
            self.assertEqual(rc,0)
            result=json.loads(out.getvalue())
            self.assertEqual(result["capture_file_sha256"],hashlib.sha256(raw).hexdigest())
            self.assertEqual(result["capture_integrity_scope"],"LOCAL_BYTES_ONLY")
