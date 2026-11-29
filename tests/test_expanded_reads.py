import copy
import csv
import io
import unittest
from marketing_engine.core import Blocked
from marketing_engine.ads_pages import _fields
from marketing_engine.report_collect import collect, derive_page
from test_report_collect import CFG, FIXTURES, A, B

C="customers/1234567890/"
ADS={
    "ads.conversion_inventory":(None,None,{"conversionAction":{"resourceName":C+"conversionActions/1","name":"Fixture","type":"WEBPAGE","status":"ENABLED","category":"PURCHASE","primaryForGoal":False,"countingType":"ONE_PER_CLICK"}}),
    "ads.hourly_performance":(A,B,{"campaign":{"resourceName":C+"campaigns/1","id":"1"},"segments":{"hour":0,"dayOfWeek":"MONDAY"},"metrics":{"clicks":"2","impressions":"10"}}),
    "ads.customer_goals":(None,None,{"customerConversionGoal":{"resourceName":C+"customerConversionGoals/PURCHASE~WEBSITE","category":"PURCHASE","origin":"WEBSITE","biddable":False}}),
    "ads.campaign_goals":(None,None,{"campaignConversionGoal":{"resourceName":C+"campaignConversionGoals/1~PURCHASE~WEBSITE","campaign":C+"campaigns/1","category":"PURCHASE","origin":"WEBSITE","biddable":True}}),
    "ads.audiences":(None,None,{"audience":{"resourceName":C+"audiences/1","id":"1","name":"Fixture","scope":"CUSTOMER","status":"ENABLED"}}),
    "ads.policy_diagnostics":(None,None,{"adGroupAd":{"resourceName":C+"adGroupAds/1~2","ad":{"id":"2"},"status":"PAUSED","primaryStatus":"NOT_ELIGIBLE","policySummary":{"approvalStatus":"DISAPPROVED","reviewStatus":"REVIEWED"}}}),
    "ads.experiments":(A,B,{"experiment":{"resourceName":C+"experiments/1","name":"Fixture","status":"ENABLED","type":"SEARCH_CUSTOM","startDate":A,"endDate":B},"metrics":{"impressions":"10","clicks":"2","costMicros":"2000000","conversions":1.5,"controlImpressions":"8","controlClicks":"1","controlCostMicros":"1500000","controlConversions":0.5}})
}
NEW_OPTIONAL=("ga4.stream_inventory","ga4.key_event_inventory","ga4.ads_link_inventory","ga4.bigquery_export",
    "gbp.place_actions","youtube.channel_metadata","merchant.shipping_settings","merchant.return_policies",
    "pagespeed.mobile_report","crux.mobile_report")

def run(op,data,start=None,end=None):
    blob,result=collect(CFG,"example",op,start,end,lambda p,c:data)
    return list(csv.reader(io.StringIO(blob.decode()))),result

def ads(op,row):
    a,b,_=ADS[op]
    return run(op,{"fieldMask":",".join(_fields(op)[1]),"results":[row],"totalResultsCount":"1"},a,b)

class ExpandedReadTests(unittest.TestCase):
    def test_nonempty_ads_and_target_mismatch(self):
        for op,(_,_,row) in ADS.items():
            with self.subTest(op=op):
                table,result=ads(op,copy.deepcopy(row))
                self.assertEqual(result["rows"],1)
                self.assertEqual(len(table),2)
                bad=copy.deepcopy(row)
                main=next(iter(bad))
                bad[main]["resourceName"]=bad[main]["resourceName"].replace("1234567890","9876543210")
                with self.assertRaises(Blocked): ads(op,bad)
    def test_ads_field_validation(self):
        changes=[
            ("ads.conversion_inventory",lambda r:r["conversionAction"].update(primaryForGoal="false")),
            ("ads.hourly_performance",lambda r:r["segments"].update(hour=24)),
            ("ads.hourly_performance",lambda r:r["segments"].update(hour=True)),
            ("ads.customer_goals",lambda r:r["customerConversionGoal"].update(origin="APP")),
            ("ads.campaign_goals",lambda r:r["campaignConversionGoal"].update(campaign=C+"campaigns/2")),
            ("ads.audiences",lambda r:r["audience"].update(id="2")),
            ("ads.policy_diagnostics",lambda r:r["adGroupAd"]["policySummary"].update(approvalStatus="bad")),
            ("ads.experiments",lambda r:r["experiment"].update(endDate="2026-09-01")),
            ("ads.experiments",lambda r:r["metrics"].update(controlClicks="1.5")),
        ]
        for op,change in changes:
            with self.subTest(op=op):
                row=copy.deepcopy(ADS[op][2]); change(row)
                with self.assertRaises(Blocked): ads(op,row)
    def test_optional_id_and_privacy(self):
        for op in NEW_OPTIONAL:
            a,b,data=FIXTURES[op]
            table,result=run(op,data,a,b)
            self.assertGreaterEqual(len(table),2)
            self.assertEqual(result["provider_identity"],"UNVERIFIED")
            self.assertNotIn("private@example.com",str(table))
            self.assertNotIn("https://example.com/book",str(table))
    def test_optional_target_errors(self):
        for op,key in [("ga4.stream_inventory","dataStreams"),("ga4.key_event_inventory","keyEvents"),
                       ("ga4.ads_link_inventory","googleAdsLinks"),("ga4.bigquery_export","bigqueryLinks"),
                       ("gbp.place_actions","placeActionLinks"),("merchant.return_policies","onlineReturnPolicies")]:
            with self.subTest(op=op):
                data=copy.deepcopy(FIXTURES[op][2])
                name=data[key][0]["name"].split("/")
                name[1]="999"
                data[key][0]["name"]="/".join(name)
                with self.assertRaises(Blocked): run(op,data)
        data=copy.deepcopy(FIXTURES["youtube.channel_metadata"][2]);data["items"][0]["id"]="UC"+"a"*22
        with self.assertRaises(Blocked): run("youtube.channel_metadata",data)
        data=copy.deepcopy(FIXTURES["merchant.shipping_settings"][2]);data["name"]="accounts/999/shippingSettings"
        with self.assertRaises(Blocked): run("merchant.shipping_settings",data)
    def test_optional_paging(self):
        op="ga4.stream_inventory"
        p=copy.deepcopy(FIXTURES[op][2]);p["nextPageToken"]="x&y"
        q=copy.deepcopy(p);del q["nextPageToken"];q["dataStreams"][0]["name"]="properties/123/dataStreams/2"
        pages=iter([p,q]);requests=[]
        def fetch(base,cursor):
            requests.append(derive_page(base,cursor).url)
            return next(pages)
        _,r=collect(CFG,"example",op,None,None,fetch)
        self.assertEqual(r["rows"],2)
        self.assertIn("pageToken=x%26y",requests[1])
    def test_hidden_subscribers(self):
        data=copy.deepcopy(FIXTURES["youtube.channel_metadata"][2]);data["items"][0]["statistics"]["hiddenSubscriberCount"]=True
        table,_=run("youtube.channel_metadata",data)
        self.assertEqual(table[1][table[0].index("subscribers_rounded")],"")
    def test_mobile_form_factor(self):
        for op in ("crux.mobile_report","pagespeed.mobile_report"):
            data=copy.deepcopy(FIXTURES[op][2])
            if op.startswith("crux"): data["record"]["key"]["formFactor"]="DESKTOP"
            else: data["lighthouseResult"]["configSettings"]["formFactor"]="desktop"
            with self.assertRaises(Blocked):run(op,data)
