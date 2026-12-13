import unittest
from datetime import date, timedelta
from urllib.parse import urlsplit
from google_plans.coverage import ALL_OPERATIONS, TARGET_FIELDS, is_dated, make_plan
from google_plans.planning import OPERATIONS
from google_plans.core import Blocked

TARGETS={"ads":"1234567890", "ga4":"123456789", "gsc":"sc-domain:example.com",
         "gbp":"123456789", "crux":"https://example.com", "pagespeed":"https://example.com",
         "merchant":"123456789", "youtube":"UC"+"a"*22}
COMMON={"geo_ids":["2528"],"language_id":"1010"}
class PlanTest(unittest.TestCase):
    def test_all_report_templates(self):
        self.assertEqual(len(ALL_OPERATIONS),89)
        for n in sorted(ALL_OPERATIONS-OPERATIONS):
            with self.subTest(operation=n):
                dates={"start":"2026-11-01","end":"2026-11-30"} if is_dated(n) else {}
                out=make_plan(n,TARGETS[n.split(".")[0]],**dates)
                self.assertEqual(out["status"],"PLAN_ONLY")
                self.assertEqual(out["provider_access"],"NOT_RUN")
                self.assertFalse(out["live_read_allowed"])
                self.assertFalse(out["live_write_allowed"])
                request=out["request_template"]
                self.assertIn(request["method"],("GET","POST"))
                self.assertTrue(urlsplit(request["url"]).hostname.endswith((".googleapis.com",)))
    def test_keyword_planning(self):
        common={**COMMON,"keywords":["taxi airport"],"network":"GOOGLE_SEARCH"}
        ideas=make_plan("ads.keyword_ideas",TARGETS["ads"],parameters=common)
        self.assertIn(":generateKeywordIdeas",ideas["request_template"]["url"])
        history=make_plan("ads.keyword_history",TARGETS["ads"],parameters={**common,"start_month":"2026-01","end_month":"2026-10"})
        self.assertIn("historicalMetricsOptions",history["request_template"]["body"])
        today=date.today()
        forecast=make_plan("ads.keyword_forecast",TARGETS["ads"],parameters={**COMMON,
          "ad_groups":[[{"text":"taxi airport","match_type":"EXACT"}]],"daily_budget_micros":5000000,
          "max_cpc_bid_micros":1000000,"start_date":(today+timedelta(days=3)).isoformat(),
          "end_date":(today+timedelta(days=30)).isoformat(),"currency":"EUR"})
        campaign=forecast["request_template"]["body"]["campaign"]
        self.assertIn("geoTargetConstants",campaign)
        self.assertIn("keywords",campaign["adGroups"][0])
        self.assertIn("dailyBudgetMicros",campaign["biddingStrategy"]["manualCpcBiddingStrategy"])
        change=make_plan("ads.change_history",TARGETS["ads"],parameters={"window_days":7,"account_today":today.isoformat()})
        self.assertIn("change_event",change["request_template"]["body"]["query"])
    def test_ai_scope_and_limits(self):
        for op,typ in (("gsc.ai_search","web"),("gsc.ai_multimodal","webMultimodal"),("gsc.ai_discover","discover")):
            p=make_plan(op,TARGETS["gsc"],"2026-11-01","2026-11-30")["request_template"]["body"]
            self.assertEqual((p["type"],p["scope"]),(typ,"generativeAi"))
            self.assertEqual(p["dimensions"],["page"])
        for bad in (["query"],["position"],["page","page"],["unknown"],[]):
            with self.assertRaises(Blocked):
                make_plan("gsc.ai_search",TARGETS["gsc"],"2026-11-01","2026-11-30",{"dimensions":bad})
        with self.assertRaises(Blocked):
            make_plan("gsc.ai_search",TARGETS["gsc"],"2026-01-01","2026-01-30")
    def test_reject_unbounded_or_write_requests(self):
        for args in (("ads.create_campaign",TARGETS["ads"]),("gbp.profile","../../1"),
                     ("crux.desktop","http://127.0.0.1"),("gsc.sitemaps","https://user:pass@example.com/")):
            with self.assertRaises(Blocked):
                make_plan(*args)
        with self.assertRaises(Blocked):
            make_plan("catalog",target="ignored")
        with self.assertRaises(Blocked):
            make_plan("gbp.profile",TARGETS["gbp"],login_customer_id=TARGETS["ads"])
    def test_catalog_is_not_live(self):
        c=make_plan("catalog")
        self.assertEqual(len(c["operations"]),89)
        self.assertFalse(c["live_read_allowed"])
        self.assertFalse(c["live_write_allowed"])

if __name__=="__main__":
    unittest.main()
