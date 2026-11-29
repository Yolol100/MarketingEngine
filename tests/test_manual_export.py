import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.manual_export import OPERATIONS, preview, review
from marketing_engine.export_coverage import google_checklist
from marketing_engine.cli import main
from test_planning_gtm import export

CFG={"schema_version":1,"live_reads_enabled":False,"clients":{"example":{
    "ads_customer_id":"1234567890","gsc_property":"https://example.com/","gtm_container_path":"accounts/1/containers/2"}}}
A,B="2026-10-01","2026-10-31"
SPEC={"header_row":2,"end_row":4,"headers":["Page","Links"],"delimiter":",","key_columns":["Page"]}
RAW=b"Report metadata\r\nPage,Links\r\n=fixture,10\r\n=fixture,12\r\nTotal,22\r\n"

def receipt(op,raw,tables,*,start=None,end=None,target="https://example.com/",selection="Synthetic test"):
    plan=preview(CFG,"example",op,start,end,selection)
    return {"schema_version":1,"operation":op,"target":target,"start":start,"end":end,"selection":selection,
            "scope_sha256":plan["scope_sha256"],"export_sha256":hashlib.sha256(raw).hexdigest(),"tables":tables}

class ManualExportTests(unittest.TestCase):
    def test_csv_bound_layout_and_review_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); f=p/"report.csv"; m=p/"manifest.json"; out=p/"review.csv"
            f.write_bytes(RAW);m.write_text(json.dumps(receipt("gsc.external_top_pages",RAW,{"":SPEC})))
            r=review(CFG,"example","gsc.external_top_pages",m,f,out)
            t=r["tables"][0]
            self.assertEqual((t["rows"],t["duplicate_declared_keys"],t["excluded_rows"],t["formula_cells_neutralized"]),(2,1,2,2))
            self.assertEqual(list(csv.reader(io.StringIO(out.read_text()))),[["Page","Links"],["'=fixture","10"],["'=fixture","12"]])
            self.assertNotIn("=fixture",json.dumps(r))
            self.assertEqual(r["report_identity"],"UNVERIFIED")
            old=out.read_bytes()
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                review(CFG,"example","gsc.external_top_pages",m,f,out)
            self.assertEqual(old,out.read_bytes())
    def test_mismatches_and_invalid_layout(self):
        op="gsc.external_top_pages"
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);f=p/"report.csv";m=p/"manifest.json";f.write_bytes(RAW)
            valid=receipt(op,RAW,{"":SPEC})
            for bad in ({**valid,"target":"https://other.example/"},
                        {**valid,"export_sha256":"0"*64},
                        {**valid,"scope_sha256":"0"*64},
                        {**valid,"tables":{"":{**SPEC,"headers":["Wrong","Links"],"key_columns":["Wrong"]}}},
                        {**valid,"tables":{"":{**SPEC,"end_row":100}}}):
                m.write_text(json.dumps(bad))
                with self.assertRaises(Blocked):
                    review(CFG,"example",op,m,f)
            raw=b"Report metadata\nPage,Links\n=fixture,10\n'=fixture,12\n"
            f.write_bytes(raw);m.write_text(json.dumps(receipt(op,raw,{"":SPEC})))
            with self.assertRaisesRegex(Blocked,"CSV_NEUTRALIZATION_COLLISION"):
                review(CFG,"example",op,m,f)
    def test_zip_scope_and_unsafe_members(self):
        op="gsc.index_pages"
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);f=p/"report.zip";m=p/"manifest.json"
            with zipfile.ZipFile(f,"w",zipfile.ZIP_DEFLATED) as z:
                z.writestr("Table.csv",RAW)
                z.writestr("Chart.csv",RAW)
            m.write_text(json.dumps(receipt(op,f.read_bytes(),{"Table.csv":SPEC,"Chart.csv":SPEC})))
            r=review(CFG,"example",op,m,f)
            self.assertEqual(len(r["tables"]),2)
            m.write_text(json.dumps(receipt(op,f.read_bytes(),{"Table.csv":SPEC})))
            with self.assertRaisesRegex(Blocked,"MANUAL_ZIP_MEMBER_SCOPE_MISMATCH"):
                review(CFG,"example",op,m,f)
            with zipfile.ZipFile(f,"w") as z:
                z.writestr("../Table.csv",RAW)
            m.write_text(json.dumps(receipt(op,f.read_bytes(),{"../Table.csv":SPEC})))
            with self.assertRaises(Blocked):
                review(CFG,"example",op,m,f)
    def test_gtm_resource_binding(self):
        op="gtm.live_export"
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);f=p/"report.json";m=p/"manifest.json"
            raw=json.dumps(export()).encode();f.write_bytes(raw)
            m.write_text(json.dumps(receipt(op,raw,{},target="accounts/1/containers/2")))
            r=review(CFG,"example",op,m,f)
            self.assertEqual(r["gtm_diagnostics"]["section_counts"]["tag"],1)
            self.assertEqual(r["target_binding"],"DECLARED_AND_GTM_RESOURCE_CHECKED")
            v=export();v["containerVersion"]["containerId"]="3"
            raw=json.dumps(v).encode();f.write_bytes(raw)
            m.write_text(json.dumps(receipt(op,raw,{},target="accounts/1/containers/2")))
            with self.assertRaisesRegex(Blocked,"GTM_CONTAINER_MISMATCH"):
                review(CFG,"example",op,m,f)
    def test_generative_ai_export_binding(self):
        for op in ("gsc.ai_search","gsc.ai_discover","gsc.crawl_stats"):
            start,end=(None,None) if op=="gsc.crawl_stats" else (A,B)
            with self.subTest(op=op), tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp); f=p/"report.csv"; m=p/"manifest.json"
                f.write_bytes(RAW)
                m.write_text(json.dumps(receipt(op,RAW,{"":SPEC},start=start,end=end)))
                result=review(CFG,"example",op,m,f)
                self.assertEqual(result["tables"][0]["rows"],2)
                self.assertEqual(result["provider_status"],"NOT_RUN")
                self.assertEqual(result["report_completeness"],"UNVERIFIED")
                self.assertTrue(preview(CFG,"example",op,start,end,"all")["interpretation_limits"])
    def test_routes_dates_and_cli_no_network(self):
        self.assertEqual(len(OPERATIONS),20)
        for op in OPERATIONS:
            dates=(A,B) if op in ("ads.auction_insights","research.trends","gsc.ai_search","gsc.ai_discover") else (None,None)
            r=preview(CFG,"example",op,*dates,"Synthetic scope")
            self.assertFalse(r["live_read_allowed"])
            self.assertNotIn("Synthetic scope",json.dumps(r))
        with self.assertRaises(Blocked):
            preview(CFG,"example","ads.auction_insights",None,None,"scope")
        with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.transport._send_verified") as send:
            stream=io.StringIO()
            with redirect_stdout(stream):
                rc=main(["manual-export-plan","--config","unused","--client","example","--operation","gsc.latest_links","--selection","all"])
            self.assertEqual(rc,0)
            self.assertEqual(json.loads(stream.getvalue())["status"],"MANUAL_EXPORT_WORKFLOW_READY")
            send.assert_not_called()
        r=google_checklist(True)["summary"]
        self.assertEqual(r["manual_export_review_requirements"],20)
        self.assertEqual(r["missing"],0)
