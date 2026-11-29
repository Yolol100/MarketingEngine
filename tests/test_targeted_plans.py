import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked, OPERATIONS
from marketing_engine.transport import HOSTS, REAL_TRANSPORT_RELEASED
from marketing_engine.targeted_plans import targeted_plan, targeted_preview, TARGETED_REPORTS, STREAM_ROUTES
from marketing_engine.cli import main

CFG={"clients":{"example":{"ga4_property_id":"123456789","gsc_property":"https://example.com/shop/"}}}
A,B="2026-10-01","2026-10-31"
FUNNEL={"event_names":["page_view","booking_start","booking_complete"],"is_open":False,
        "direct":[False,True],"within_seconds":[3600,None]}

class TargetedTests(unittest.TestCase):
    def test_stream_paths_and_no_transport(self):
        self.assertFalse(TARGETED_REPORTS & OPERATIONS.keys())
        self.assertFalse(TARGETED_REPORTS & HOSTS.keys())
        self.assertFalse(REAL_TRANSPORT_RELEASED)
        for op,route in STREAM_ROUTES.items():
            p=targeted_plan(CFG,"example",op,{"stream_id":"456"})
            self.assertEqual(p.url,f"https://analyticsadmin.googleapis.com/v1alpha/properties/123456789/dataStreams/456/{route}"+("" if op=="ga4.enhanced_measurement" else "?pageSize=200"))
            self.assertEqual(p.method,"GET")
            self.assertIsNone(p.body)
            for bad in ("0","01","456/secret",456,None):
                with self.assertRaises(Blocked):
                    targeted_plan(CFG,"example",op,{"stream_id":bad})
            with self.assertRaises(Blocked):
                targeted_plan(CFG,"example",op,{"stream_id":"456","method":"PATCH"})
    def test_explicit_funnel_semantics(self):
        p=targeted_plan(CFG,"example","ga4.funnel",FUNNEL,A,B)
        self.assertEqual(p.url,"https://analyticsdata.googleapis.com/v1alpha/properties/123456789:runFunnelReport")
        f=p.body["funnel"]
        self.assertFalse(f["isOpenFunnel"])
        self.assertNotIn("isDirectlyFollowedBy",f["steps"][0])
        self.assertFalse(f["steps"][1]["isDirectlyFollowedBy"])
        self.assertEqual(f["steps"][1]["withinDurationFromPriorStep"],"3600s")
        self.assertTrue(f["steps"][2]["isDirectlyFollowedBy"])
        self.assertNotIn("withinDurationFromPriorStep",f["steps"][2])
        self.assertEqual(f["steps"][2]["filterExpression"]["funnelEventFilter"]["eventName"],"booking_complete")
        for change in ({"direct":[False]},{"within_seconds":[True,None]},{"is_open":"false"},
                       {"event_names":["event?foo","other"]},{"event_names":[["invalid"],"other"]},
                       {"extra":1}):
            with self.assertRaises(Blocked):
                targeted_plan(CFG,"example","ga4.funnel",{**FUNNEL,**change},A,B)
        self.assertNotEqual(p.digest,targeted_plan(CFG,"example","ga4.funnel",{**FUNNEL,"is_open":True},A,B).digest)
    def test_prefix_scope_and_path_ambiguity(self):
        p=targeted_plan(CFG,"example","gsc.url_inspection",{"inspection_url":"https://example.com/shop/item"})
        self.assertEqual(p.body["siteUrl"],"https://example.com/shop/")
        self.assertEqual(p.body["inspectionUrl"],"https://example.com/shop/item")
        for bad in ("https://example.com/shopper/a","http://example.com/shop/a",
                    "https://sub.example.com/shop/a","https://example.com/shop/../private",
                    "https://example.com/shop/%2e%2e/private","https://example.com/shop/a?x=1",
                    "https://example.com/shop/a#","https://example.com:443/shop/a",
                    "https://EXAMPLE.com/shop/a","https://example.com/shop//a",
                    "https://example.com.evil.org/shop/a"):
            with self.subTest(bad=bad),self.assertRaises(Blocked):
                targeted_plan(CFG,"example","gsc.url_inspection",{"inspection_url":bad})
    def test_domain_scope(self):
        cfg={"clients":{"example":{"gsc_property":"sc-domain:example.com"}}}
        for url in ("https://example.com/","http://sub.example.com/section"):
            self.assertEqual(targeted_plan(cfg,"example","gsc.url_inspection",{"inspection_url":url}).body["inspectionUrl"],url)
        for url in ("https://notexample.com/","https://example.com.evil.org/"):
            with self.assertRaises(Blocked):
                targeted_plan(cfg,"example","gsc.url_inspection",{"inspection_url":url})
    def test_preview_and_private_cli_no_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"plan-parameters.json"
            f.write_text(json.dumps(FUNNEL))
            out=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.cli.execute") as live,redirect_stdout(out):
                rc=main(["targeted-report-plan","--config","private","--client","example",
                         "--operation","ga4.funnel","--parameters",str(f),"--start",A,"--end",B])
                live.assert_not_called()
            self.assertEqual(rc,0)
            r=json.loads(out.getvalue())
            self.assertEqual(r["status"],"TARGETED_PLAN_ONLY")
            self.assertFalse(r["live_read_allowed"])
            self.assertNotIn("booking_complete",out.getvalue())
            self.assertNotIn("123456789",out.getvalue())
    def test_wrong_client_and_wrong_dates(self):
        with self.assertRaises(Blocked):
            targeted_plan(CFG,"missing","ga4.funnel",FUNNEL,A,B)
        with self.assertRaises(Blocked):
            targeted_plan(CFG,"example","ga4.funnel",FUNNEL,None,None)
        with self.assertRaises(Blocked):
            targeted_plan(CFG,"example","ga4.enhanced_measurement",{"stream_id":"456"},A,B)
        with self.assertRaises(Blocked):
            targeted_plan(CFG,"example","gsc.url_inspection",{"inspection_url":"https://example.com/shop/a"},A,B)
