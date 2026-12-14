import unittest
from datetime import date, timedelta
from urllib.parse import urlsplit
from google_plans.coverage import ALL_OPERATIONS, TARGET_FIELDS, is_dated, make_plan
from google_plans.planning import OPERATIONS
from google_plans.targeted_plans import TARGETED_REPORTS, STREAM_ROUTES
from google_plans.core import Blocked
from google_plans.authorization import prepare_consent, authorization_for_plan, requirements

TARGETS={"ads":"1234567890", "ga4":"123456789", "gsc":"sc-domain:example.com",
         "gbp":"123456789", "crux":"https://example.com", "pagespeed":"https://example.com",
         "merchant":"123456789", "youtube":"UC"+"a"*22}
COMMON={"geo_ids":["2528"],"language_id":"1010"}
class PlanTest(unittest.TestCase):
    def test_all_report_templates(self):
        self.assertEqual(len(ALL_OPERATIONS),95)
        for n in sorted(ALL_OPERATIONS-OPERATIONS-TARGETED_REPORTS):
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
    def test_merchant_performance_uses_implicit_segmentation(self):
        p = make_plan("merchant.performance", TARGETS["merchant"], "2026-11-01", "2026-11-30")
        query = p["request_template"]["body"]["query"]
        self.assertEqual(query, "SELECT marketing_method, clicks, impressions FROM product_performance_view WHERE date BETWEEN '2026-11-01' AND '2026-11-30'")
        self.assertNotIn("GROUP BY", query.upper())
        self.assertEqual(p["provider_access"], "NOT_RUN")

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
    def test_targeted_plans(self):
        for op in STREAM_ROUTES:
            p=make_plan(op,TARGETS["ga4"],parameters={"stream_id":"123"})
            self.assertIn("/dataStreams/123/",p["request_template"]["url"])
            self.assertEqual(p["request_template"]["method"],"GET")
        f=make_plan("ga4.funnel",TARGETS["ga4"],"2026-11-01","2026-11-30",
                    {"event_names":["view_item","purchase"],"is_open":False,"direct":[False],"within_seconds":[3600]})
        self.assertIn(":runFunnelReport",f["request_template"]["url"])
        self.assertEqual(f["request_template"]["body"]["funnel"]["steps"][1]["withinDurationFromPriorStep"],"3600s")
        reviews=make_plan("gbp.reviews",TARGETS["gbp"],parameters={"account_id":"123"})
        self.assertTrue(reviews["request_template"]["url"].endswith("/reviews?pageSize=50"))
        inspect=make_plan("gsc.url_inspection",TARGETS["gsc"],parameters={"inspection_url":"https://example.com/"})
        self.assertEqual(inspect["request_template"]["body"]["siteUrl"],TARGETS["gsc"])
        with self.assertRaises(Blocked):
            make_plan("gsc.url_inspection",TARGETS["gsc"],parameters={"inspection_url":"https://other.example.org/"})
    def test_youtube_platform_property(self):
        target="sc-creator-profile:youtube.com/channel/UC"+"a"*22
        p=make_plan("gsc.ai_search",target,"2026-11-01","2026-11-30")
        self.assertIn("sc-creator-profile%3Ayoutube.com%2Fchannel%2F",p["request_template"]["url"])
        for op,t in (("gsc.sitemaps",target),("gsc.ai_search","sc-creator-profile:tiktok.com/user/qa")):
            with self.assertRaises(Blocked):
                make_plan(op,t,"2026-11-01","2026-11-30")
    def test_catalog_is_not_live(self):
        c=make_plan("catalog")
        self.assertEqual(len(c["operations"]),95)
        self.assertFalse(c["live_read_allowed"])
        self.assertFalse(c["live_write_allowed"])

class AuthorizationPlanTest(unittest.TestCase):
    def test_all_authorization_profiles_match_fixed_plans(self):
        from sandbox.fixtures import all_arguments
        catalog = make_plan("catalog")
        profiles = {r["profile"]: r for r in catalog["authorization_profiles"]}
        ops = {r["operation"]: r["authorization_profile"] for r in catalog["operations"]}
        self.assertEqual(len(profiles), 12)
        self.assertEqual(set(ops), ALL_OPERATIONS)
        for op, args in all_arguments().items():
            with self.subTest(operation=op):
                p = make_plan(**args)
                req = p["authorization_requirements"]
                self.assertEqual(req, profiles[ops[op]])
                self.assertFalse(req["live_read_allowed"])
                self.assertFalse(req["live_write_allowed"])
                self.assertEqual(req["provider_access"], "NOT_RUN")
        self.assertEqual(set(profiles)-set(ops.values()), {"tag_manager", "indexing_status"})

    def test_readonly_scopes_and_deduplication(self):
        p = prepare_consent(["analytics_data", "analytics_admin", "search_console",
                             "tag_manager", "youtube_data", "youtube_analytics"])
        self.assertEqual({s.rsplit("/", 1)[-1] for s in p["oauth_scopes"]},
                         {"analytics.readonly", "webmasters.readonly",
                          "tagmanager.readonly", "youtube.readonly", "yt-analytics.readonly"})
        self.assertFalse(p["live_read_allowed"])
        self.assertFalse(p["live_write_allowed"])
        self.assertEqual(p["separate_credentials"], [])

    def test_broad_scope_requires_exact_approval(self):
        for profile in ("ads", "merchant", "business_profile", "indexing_status"):
            with self.subTest(profile=profile):
                with self.assertRaisesRegex(Blocked, "BROAD_SCOPE_APPROVAL_REQUIRED"):
                    prepare_consent([profile])
                p = prepare_consent([profile], [profile])
                self.assertFalse(p["live_write_allowed"])
                self.assertFalse(p["live_read_allowed"])
        with self.assertRaises(Blocked):
            prepare_consent(["analytics_data"], ["ads"])

    def test_public_keys_and_separate_indexing_credentials(self):
        p = prepare_consent(["crux", "pagespeed", "indexing_status"], ["indexing_status"])
        self.assertEqual(p["oauth_scopes"], [])
        self.assertEqual(p["separate_credentials"], ["crux", "indexing_status", "pagespeed"])
        self.assertEqual(requirements("crux")["auth_mode"], "api_key")

    def test_unknown_profiles_and_wrong_service_refused(self):
        for value in ([], ["drive"], ["analytics.edit"], [None], "ads"):
            with self.assertRaises(Blocked):
                prepare_consent(value)
        for operation, url in (
            ("ads.daily", "https://googleads.googleapis.com.evil.invalid/v26"),
            ("ads.daily", "https://analyticsdata.googleapis.com/v1beta/properties/123:runReport"),
            ("gsc.queries", "https://www.googleapis.com/youtube/v3/channels"),
            ("ga4.realtime", "http://analyticsdata.googleapis.com/v1beta"),
            ("ga4.realtime", "https://other@analyticsdata.googleapis.com/v1beta"),
        ):
            with self.assertRaises(Blocked):
                authorization_for_plan(operation, url)

if __name__=="__main__":
    unittest.main()
