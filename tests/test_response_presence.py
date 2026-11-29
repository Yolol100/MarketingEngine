import unittest
from marketing_engine.core import Blocked, build_plan
from marketing_engine.transport import summarize

C={"clients":{"example":{"ads_customer_id":"1234567890","ga4_property_id":"123",
    "gsc_property":"https://example.com/","gtm_container_path":"accounts/1/containers/2"}}}

def plan(op):
    return build_plan(C,"example",op,*(
        ("2026-10-01","2026-10-31") if op in ("ads.summary","ga4.summary","gsc.summary") else ()))

class ResponsePresenceTests(unittest.TestCase):
    def test_omitted_rows_are_not_verified_empty(self):
        for op in ("ads.summary","ga4.summary","gsc.summary","ads.campaigns",
                   "ads.conversion_actions","ga4.key_events","ga4.ads_links","ga4.streams","gtm.workspaces"):
            with self.subTest(op=op):
                self.assertEqual(summarize(plan(op),{})["data_status"],"UNCONFIRMED_EMPTY_RESPONSE")
    def test_partial_ads_metrics_never_invent_zero(self):
        p=plan("ads.summary")
        customer={"id":"1234567890","currencyCode":"EUR"}
        r=summarize(p,{"results":[{"customer":customer,"metrics":{"clicks":"0"}}]})
        self.assertEqual(r["data_status"],"PARTIAL_FIELD_DATA")
        self.assertEqual(r["clicks"],0)
        self.assertNotIn("impressions",r)
        self.assertIn("impressions",r["missing_metrics"])
        r=summarize(p,{"results":[{"customer":customer}]})
        self.assertEqual(len(r["missing_metrics"]),4)
        self.assertNotIn("cost_micros",r)
        r=summarize(p,{"results":[{"customer":customer,"metrics":{"clicks":"0","impressions":"0","costMicros":"0","conversions":0}}]})
        self.assertEqual(r["data_status"],"DATA")
        self.assertEqual(r["cost_micros"],0)
        self.assertEqual(r["missing_metrics"],[])
    def test_explicit_empty_is_distinct(self):
        self.assertEqual(summarize(plan("ads.summary"),{"results":[]})["data_status"],"NO_DATA")
        self.assertEqual(summarize(plan("gsc.summary"),{"rows":[]})["data_status"],"NO_GSC_DATA")
        self.assertEqual(summarize(plan("ga4.summary"),{"rows":[]})["data_status"],"NO_DATA")
    def test_ga4_missing_row_count_rejected_for_nonempty(self):
        data={"metricHeaders":[{"name":n} for n in ("sessions","activeUsers","keyEvents")],
              "rows":[{"metricValues":[{"value":"5"},{"value":"4"},{"value":"2"}]}]}
        with self.assertRaises(Blocked):
            summarize(plan("ga4.summary"),data)
    def test_gtm_omitted_collection_is_not_zero(self):
        r=summarize(plan("gtm.live_version"),{"accountId":"1","containerId":"2","containerVersionId":"1",
            "path":"accounts/1/containers/2/versions/1","tag":[]})
        self.assertEqual(r["data_status"],"PARTIAL_FIELD_DATA")
        self.assertEqual(r["tags"],0)
        self.assertIsNone(r["triggers"])

    def test_conflicting_empty_and_pagination_not_accepted(self):
        for op,data in (
            ("ads.summary",{"results":[],"nextPageToken":"synthetic"}),
            ("ads.campaigns",{"results":[],"nextPageToken":{}}),
            ("ga4.summary",{"rows":[],"rowCount":1}),
            ("ga4.summary",{"rows":[],"rowCount":False}),
        ):
            with self.subTest(op=op),self.assertRaises(Blocked):
                summarize(plan(op),data)
    def test_ga4_quality_unknown_and_typed_flags(self):
        data={"metricHeaders":[{"name":n} for n in ("sessions","activeUsers","keyEvents")],
              "rows":[{"metricValues":[{"value":"5"},{"value":"4"},{"value":"2"}]}],"rowCount":1}
        r=summarize(plan("ga4.summary"),data)
        self.assertIsNone(r["thresholded"])
        self.assertEqual(r["report_quality"],"UNCONFIRMED")
        data["metadata"]={"subjectToThresholding":False,"dataLossFromOtherRow":False,"samplingMetadatas":[]}
        r=summarize(plan("ga4.summary"),data)
        self.assertIs(r["thresholded"],False)
        self.assertEqual(r["report_quality"],"NO_LISTED_FLAGS")
        data["metadata"]["dataLossFromOtherRow"]=True
        self.assertEqual(summarize(plan("ga4.summary"),data)["report_quality"],"LIMITATION_INDICATED")
        for value in (None,"false",0,[]):
            data["metadata"]["subjectToThresholding"]=value
            with self.assertRaises(Blocked):
                summarize(plan("ga4.summary"),data)

    def test_gsc_conflicting_pagination_and_values(self):
        p=plan("gsc.summary")
        row={"clicks":1,"impressions":2,"ctr":0.5,"position":2}
        for data in ({"rows":[],"nextPageToken":"synthetic"},
                     {"rows":[row],"nextPageToken":"synthetic"},
                     {"nextPageToken":"synthetic"},
                     {"rows":[dict(row,keys=["unexpected"])]},
                     {"rows":[dict(row,ctr=2)]},
                     {"rows":[dict(row,clicks=-1)]}):
            with self.subTest(data=data),self.assertRaises(Blocked):
                summarize(p,data)

    def test_psi_unverified_redirect_does_not_report_score(self):
        cfg={"clients":{"example":{"public_origin":"https://example.com"}}}
        p=build_plan(cfg,"example","pagespeed.mobile")
        for final in ("https://example.com/other","https://example.org/"):
            r=summarize(p,{"lighthouseResult":{"requestedUrl":"https://example.com/",
                "finalUrl":final,"categories":{"performance":{"score":0.99}}}})
            self.assertEqual(r["data_status"],"UNVERIFIED_REDIRECT_TARGET")
            self.assertNotIn("performance_score",r)
            self.assertNotIn(final,str(r))


    def test_ga4_rejects_unexpected_pagination(self):
        row={"metricValues":[{"value":"5"},{"value":"4"},{"value":"2"}]}
        headers=[{"name":n} for n in ("sessions","activeUsers","keyEvents")]
        for data in ({"nextPageToken":"synthetic"},
                     {"rows":[],"rowCount":0,"nextPageToken":"synthetic"},
                     {"rows":[row],"metricHeaders":headers,"rowCount":1,
                      "nextPageToken":"synthetic"}):
            with self.subTest(data=data),self.assertRaisesRegex(Blocked,"INCOMPLETE_OR_UNEXPECTED_RESPONSE"):
                summarize(plan("ga4.summary"),data)
