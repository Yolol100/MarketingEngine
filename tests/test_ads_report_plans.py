import unittest
from marketing_engine.core import Blocked
from marketing_engine.ads_report_plans import ADS_REPORTS, ads_plan
from marketing_engine.report_plans import report_preview, REPORTS
from marketing_engine.transport import HOSTS
C={"clients":{"example":{"ads_customer_id":"1234567890","ads_login_customer_id":"0987654321"}}}
A,B="2026-10-01","2026-10-31"
class AdsReportTests(unittest.TestCase):
    def test_fixed_reads_only(self):
        self.assertEqual(len(ADS_REPORTS),32)
        self.assertFalse(set(ADS_REPORTS)&HOSTS.keys())
        for op,(_,_,_,dated) in ADS_REPORTS.items():
            p=ads_plan(C,"example",op,*((A,B) if dated else ()))
            self.assertEqual(p.url,"https://googleads.googleapis.com/v26/customers/1234567890/googleAds:search")
            self.assertTrue(p.body["query"].startswith("SELECT "))
            self.assertEqual(p.login_customer_id,"0987654321")
            self.assertNotIn("status = 'ENABLED'",p.body["query"])
            self.assertEqual("segments.date BETWEEN" in p.body["query"],dated)
            self.assertIn(op,REPORTS)
    def test_wrong_input_blocked(self):
        with self.assertRaises(Blocked):
            ads_plan(C,"example","ads.devices","2026-10-01' OR TRUE",B)
        with self.assertRaises(Blocked):
            ads_plan({"clients":{"example":{"ads_customer_id":"12/evil"}}},"example","ads.settings")
        with self.assertRaises(Blocked):
            ads_plan(C,"example","ads.settings",A,B)
    def test_sanitized_preview(self):
        p=report_preview(C,"example","ads.devices",A,B)
        self.assertFalse(p["live_read_allowed"])
        self.assertNotIn("1234567890",str(p))
        self.assertNotIn("0987654321",str(p))
        self.assertNotIn("SELECT ",str(p))
