import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.report_plans import report_plan
from marketing_engine.ads_pages import assemble_ads, ads_page_digest, export_ads_capture, _fields
from marketing_engine.ads_report_plans import ADS_REPORTS

CFG={"clients":{"example":{"ads_customer_id":"1234567890"}}}
A,B="2026-10-01","2026-10-31"
OP="ads.campaign_report"
def row(i=1):
    return {"campaign":{"resourceName":f"customers/1234567890/campaigns/{i}",
                        "id":str(i),"name":"=fixture","status":"PAUSED"},
            "metrics":{"impressions":"10","clicks":"2","costMicros":"2000000","conversions":1.5}}
def response(rows,token="",total=None):
    r={"fieldMask":",".join(_fields(OP)[1]),"results":rows}
    if token:r["nextPageToken"]=token
    if total is not None:r["totalResultsCount"]=str(total)
    return r
def capture(pages,op=OP,start=A,end=B):
    plan=report_plan(CFG,"example",op,start,end)
    return {"schema_version":1,"plan_sha256":plan.digest,
            "pages":[{"request_sha256":ads_page_digest(plan,token),"response":r} for token,r in pages]}
class AdsPagesTests(unittest.TestCase):
    def test_csv_no_secrets_and_missing_not_zero(self):
        r=row(); del r["metrics"]["clicks"]
        blob,e=assemble_ads(CFG,"example",OP,A,B,capture([("",response([r],total=1))]))
        table=list(csv.reader(io.StringIO(blob.decode())))
        self.assertEqual(table[1][table[0].index("metrics.clicks")],"")
        self.assertIn("'=fixture",table[1])
        self.assertEqual(e["missing_field_cells"],1)
        self.assertNotIn("1234567890",json.dumps(e))
        self.assertEqual(e["provider_identity"],"UNVERIFIED")
    def test_full_page_token_chain(self):
        first=response([row(i) for i in range(1,10001)],"opaque-token",10001)
        last=response([row(10001)],total=10001)
        _,e=assemble_ads(CFG,"example",OP,A,B,capture([("",first),("opaque-token",last)]))
        self.assertEqual(e["rows"],10001)
        self.assertEqual(e["pagination_status"],"RECORDED_TOTAL_MATCH")
        for pages in ([("",first)],[("",first),("wrong",last)],
                      [("",first),("opaque-token",response([row(1)],total=10001))],
                      [("",first),("opaque-token",response([row(10001)],total=10002))]):
            with self.assertRaises(Blocked):
                assemble_ads(CFG,"example",OP,A,B,capture(pages))
    def test_wrong_targets_and_field_masks(self):
        bad=row();bad["campaign"]["resourceName"]="customers/9876543210/campaigns/1"
        for r in (response([bad]),{"fieldMask":"campaign.id","results":[row()]},
                  response([row()],token="short"),
                  {**response([row()]),"summaryRow":{}},
                  {**response([row()]),"totalResultsCount":"0"}):
            with self.assertRaises(Blocked):
                assemble_ads(CFG,"example",OP,A,B,capture([("",r)]))
    def test_zero_and_unconfirmed(self):
        r=response([],total=0);del r["results"]
        _,e=assemble_ads(CFG,"example",OP,A,B,capture([("",r)]))
        self.assertEqual(e["rows"],0)
        del r["totalResultsCount"]
        with self.assertRaises(Blocked):
            assemble_ads(CFG,"example",OP,A,B,capture([("",r)]))
    def test_segmentation_keeps_different_devices(self):
        op="ads.devices";r1=row();r2=row()
        r1["segments"]={"device":"MOBILE"};r2["segments"]={"device":"DESKTOP"}
        r={"fieldMask":",".join(_fields(op)[1]),"results":[r1,r2]}
        _,e=assemble_ads(CFG,"example",op,A,B,capture([("",r)],op))
        self.assertEqual(e["rows"],2)
        r["results"]=[r1,r1]
        with self.assertRaisesRegex(Blocked,"ADS_DUPLICATE_ROW"):
            assemble_ads(CFG,"example",op,A,B,capture([("",r)],op))
    def test_all_fixed_masks_and_snapshot_dates(self):
        for op,(_,_,_,dated) in ADS_REPORTS.items():
            a,b=(A,B) if dated else (None,None)
            r={"fieldMask":",".join(_fields(op)[1]),"results":[],"totalResultsCount":"0"}
            _,e=assemble_ads(CFG,"example",op,a,b,capture([("",r)],op,a,b))
            self.assertEqual(e["rows"],0)
    def test_local_public_cli(self):
        from contextlib import redirect_stdout
        from marketing_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); c=p/"fixture.json"; o=p/"review.csv"
            c.write_text(json.dumps(capture([("",response([row()]))])))
            args=["export-recorded-ads","--config","private","--client","example","--operation",OP,
                  "--start",A,"--end",B,"--capture",str(c),"--output",str(o)]
            stdout=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.cli.execute") as live,redirect_stdout(stdout):
                self.assertEqual(main(args),0)
                live.assert_not_called()
            self.assertTrue(o.is_file())
            self.assertEqual(json.loads(stdout.getvalue())["rows"],1)
            original=o.read_bytes()
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                export_ads_capture(CFG,"example",OP,A,B,c,o)
            self.assertEqual(original,o.read_bytes())

    def test_conflicting_customer_identity(self):
        r=row()
        r["customer"]={"id":"9876543210"}
        with self.assertRaises(Blocked) as ctx:
            assemble_ads(CFG,"example",OP,A,B,capture([("",response([r]))]))
        self.assertEqual(str(ctx.exception),"ADS_ROW_TARGET_MISMATCH")

    def test_resource_collection_and_matching_id(self):
        for name,id_value in (("customers/1234567890","1"),
                ("customers/1234567890/adGroups/1","1"),
                ("customers/1234567890/campaigns/1","2"),
                ("customers/1234567890/campaigns/1","abc")):
            r=row();r["campaign"]["resourceName"]=name;r["campaign"]["id"]=id_value
            with self.assertRaises(Blocked):
                assemble_ads(CFG,"example",OP,A,B,capture([("",response([r]))]))

    def test_reference_owner_and_link_identity(self):
        op="ads.campaign_assets"
        r={"campaignAsset":{"resourceName":"customers/1234567890/campaignAssets/1~2~SITELINK",
            "campaign":"customers/1234567890/campaigns/1","asset":"customers/1234567890/assets/2",
            "fieldType":"SITELINK","status":"PAUSED"}}
        def run():
            payload={"fieldMask":",".join(_fields(op)[1]),"results":[r]}
            return assemble_ads(CFG,"example",op,None,None,capture([("",payload)],op,None,None))
        self.assertEqual(run()[1]["rows"],1)
        for bad in ("customers/9876543210/assets/2","customers/1234567890/assets/3",
                    "customers/1234567890/campaigns/2"):
            r["campaignAsset"]["asset"]=bad
            with self.assertRaises(Blocked):
                run()

    def test_integer_ranges_and_share(self):
        for name,bad in (("clicks","1.5"),("impressions","-1"),("costMicros","1e3"),
                         ("clicks",True),("impressions","9223372036854775808")):
            r=row();r["metrics"][name]=bad
            with self.assertRaises(Blocked):
                assemble_ads(CFG,"example",OP,A,B,capture([("",response([r]))]))
        op="ads.impression_share"
        r=row();r["metrics"]["searchImpressionShare"]=1.2
        payload={"fieldMask":",".join(_fields(op)[1]),"results":[r]}
        with self.assertRaisesRegex(Blocked,"ADS_INVALID_METRIC_RANGE"):
            assemble_ads(CFG,"example",op,A,B,capture([("",payload)],op))

    def test_capture_decimal_precision_and_mask_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);c=p/"fixture.json";o=p/"review.csv"
            text=json.dumps(capture([("",response([row()]))]))
            text=text.replace('"conversions": 1.5','"conversions": 1.1234567890123456789')
            c.write_text(text)
            export_ads_capture(CFG,"example",OP,A,B,c,o)
            self.assertIn(b"1.1234567890123456789",o.read_bytes())
        r=response([row()]);r["fieldMask"]="x"*8193
        with self.assertRaisesRegex(Blocked,"ADS_FIELD_MASK_MISMATCH"):
            assemble_ads(CFG,"example",OP,A,B,capture([("",r)]))

    def test_asset_type_and_geographic_type_binding(self):
        for op,kind,collection,tail,field in (
            ("ads.customer_assets","customerAsset","customerAssets","2~SITELINK","fieldType"),
            ("ads.campaign_assets","campaignAsset","campaignAssets","1~2~SITELINK","fieldType"),
            ("ads.ad_group_assets","adGroupAsset","adGroupAssets","1~2~SITELINK","fieldType"),
            ("ads.locations","geographicView","geographicViews","42~LOCATION_OF_PRESENCE","locationType")):
            expected=tail.split("~")[-1]
            a,b=(A,B) if op=="ads.locations" else (None,None)
            r={kind:{"resourceName":f"customers/1234567890/{collection}/{tail}",field:expected}}
            if kind=="geographicView":
                r[kind]["countryCriterionId"]="42"
            payload={"fieldMask":",".join(_fields(op)[1]),"results":[r]}
            def run():
                return assemble_ads(CFG,"example",op,a,b,capture([("",payload)],op,a,b))
            self.assertEqual(run()[1]["rows"],1)
            r[kind][field]="CALLOUT" if field=="fieldType" else "AREA_OF_INTEREST"
            with self.assertRaises(Blocked) as ctx:
                run()
            self.assertEqual(str(ctx.exception),"ADS_RESOURCE_ENUM_MISMATCH")

    def test_keyword_view_related_resource_without_scalar_ids(self):
        op="ads.keywords"
        r={"keywordView":{"resourceName":"customers/1234567890/keywordViews/1~2"},
           "adGroupCriterion":{"resourceName":"customers/1234567890/adGroupCriteria/1~2"}}
        payload={"fieldMask":",".join(_fields(op)[1]),"results":[r]}
        def run():
            return assemble_ads(CFG,"example",op,A,B,capture([("",payload)],op))
        self.assertEqual(run()[1]["rows"],1)
        r["adGroupCriterion"]["resourceName"]="customers/1234567890/adGroupCriteria/1~3"
        with self.assertRaises(Blocked) as ctx:
            run()
        self.assertEqual(str(ctx.exception),"ADS_RESOURCE_ID_MISMATCH")
