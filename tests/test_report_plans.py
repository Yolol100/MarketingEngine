import unittest
from marketing_engine.core import Blocked, OPERATIONS
from marketing_engine.transport import HOSTS, REAL_TRANSPORT_RELEASED
from marketing_engine.report_plans import REPORTS, GA4, GSC, EXTRA_DATED, report_plan, report_preview
from marketing_engine.ads_report_plans import ADS_REPORTS

CFG={"clients":{"example":{"ga4_property_id":"123456789","ads_customer_id":"1234567890",
    "gsc_property":"https://example.com/","public_origin":"https://example.com","gbp_location_id":"123","merchant_account_id":"456","youtube_channel_id":"UCabcdefghijklmnopqrstuv"}}}
A,B="2026-10-01","2026-10-31"

class ReportPlansTests(unittest.TestCase):
    def test_all_plans_outside_transport(self):
        self.assertEqual(len(REPORTS),81)
        self.assertFalse(REPORTS & OPERATIONS.keys())
        self.assertFalse(REPORTS & HOSTS.keys())
        self.assertFalse(REAL_TRANSPORT_RELEASED)
        for op in REPORTS:
            p=report_plan(CFG,"example",op,*((A,B) if op in GA4 or op in GSC or op in EXTRA_DATED or (op in ADS_REPORTS and ADS_REPORTS[op][3]) else ()))
            self.assertTrue(p.url.startswith("https://"))
            self.assertEqual(p.operation,op)
            self.assertEqual(len(p.digest),64)
    def test_ga4_report(self):
        p=report_plan(CFG,"example","ga4.traffic_acquisition",A,B)
        self.assertEqual(p.url,"https://analyticsdata.googleapis.com/v1beta/properties/123456789:runReport")
        self.assertEqual(p.body["dimensions"],[{"name":"sessionSourceMedium"}])
        self.assertEqual(p.body["offset"],"0")
        self.assertTrue(p.body["returnPropertyQuota"])
    def test_gsc_url_exactly_encoded(self):
        p=report_plan(CFG,"example","gsc.pages",A,B)
        self.assertEqual(p.url,"https://www.googleapis.com/webmasters/v3/sites/https%3A%2F%2Fexample.com%2F/searchAnalytics/query")
        self.assertEqual(p.body["dimensions"],["page"])
        self.assertEqual(p.body["dataState"],"final")
    def test_sitemap_and_retention_get(self):
        for op in ("gsc.sitemaps","ga4.retention","ga4.attribution"):
            p=report_plan(CFG,"example",op)
            self.assertEqual(p.method,"GET")
            self.assertIsNone(p.body)
    def test_desktop_not_mobile(self):
        self.assertIn("strategy=desktop",report_plan(CFG,"example","pagespeed.desktop").url)
        self.assertEqual(report_plan(CFG,"example","crux.desktop").body["formFactor"],"DESKTOP")
    def test_bad_input_blocked(self):
        for args in [("example","unknown",A,B),("missing","ga4.events_report",A,B),
                     ("example","ga4.events_report",None,None),
                     ("example","ga4.events_report","2025-01-01",B),
                     ("example","gsc.sitemaps",A,B)]:
            with self.subTest(args=args), self.assertRaises(Blocked):
                report_plan(CFG,*args)
        with self.assertRaises(Blocked):
            report_plan({"clients":{"example":{"ga4_property_id":"123/evil"}}},"example","ga4.events_report",A,B)
        with self.assertRaises(Blocked):
            report_plan({"clients":{"example":{}}},"example","ga4.events_report",A,B)
    def test_preview_no_target_or_payload(self):
        r=report_preview(CFG,"example","ga4.user_acquisition",A,B)
        self.assertEqual(r["status"],"FIXED_COLLECTION_ROUTE_RUNTIME_BLOCKED")
        self.assertEqual(r["export_status"],"NOT_RUN")
        self.assertFalse(r["live_read_allowed"])
        self.assertNotIn("123456789",str(r))
        self.assertNotIn("body",r)
    def test_digest_binds_target_and_dates(self):
        p=report_plan(CFG,"example","ga4.events_report",A,B)
        q=report_plan(CFG,"example","ga4.events_report","2026-10-02",B)
        self.assertNotEqual(p.digest,q.digest)


    def test_exact_boundaries_and_target(self):
        p=report_plan(CFG,"example","ga4.events_report","2025-01-01","2026-01-01")
        with self.assertRaises(Blocked):
            report_plan(CFG,"example","ga4.events_report","2025-01-01","2026-01-02")
        q=report_plan({"clients":{"example":{"ga4_property_id":"223456789"}}},"example","ga4.events_report","2025-01-01","2026-01-01")
        self.assertNotEqual(p.digest,q.digest)
        self.assertEqual(report_plan(CFG,"example","gsc.query_page",A,B).body["dimensions"],["query","page"])
        self.assertEqual(report_plan(CFG,"example","ga4.landing_pages",A,B).body["dimensions"],[{"name":"landingPagePlusQueryString"}])
