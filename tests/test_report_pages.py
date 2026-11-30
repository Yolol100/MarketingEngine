import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.report_plans import report_plan
from marketing_engine.report_pages import assemble, export_recorded_report, page_request_digest

CFG={"clients":{"example":{"ga4_property_id":"123","gsc_property":"https://example.com/"}}}
A,B="2026-10-01","2026-10-31"
def capture(op,pages):
    plan=report_plan(CFG,"example",op,A,B)
    return {"schema_version":2,"plan_sha256":plan.digest,
            "pages":[{"offset":offset,"request_sha256":page_request_digest(plan,offset),"response":response} for offset,response in pages]}
def ga4(rows,total=None,metadata=None):
    out={"dimensionHeaders":[{"name":"eventName"}],
        "metricHeaders":[{"name":"eventCount"},{"name":"keyEvents"}],
        "rows":[{"dimensionValues":[{"value":name}],"metricValues":[{"value":count},{"value":"0"}]}
                for name,count in rows],"rowCount":len(rows) if total is None else total}
    if metadata is not None:
        out["metadata"]=metadata
    return out
def gsc(key,clicks=1,impressions=2,ctr=.5,position=2):
    return {"keys":[key],"clicks":clicks,"impressions":impressions,"ctr":ctr,"position":position}

class RecordedReportTests(unittest.TestCase):
    def run_report(self,op,pages):
        return assemble(CFG,"example",op,A,B,capture(op,pages))
    def test_ga4_csv_and_unknown_quality(self):
        blob,r=self.run_report("ga4.events_report",[(0,ga4([("private-event","0"),("=1+1","2")]))])
        table=list(csv.reader(io.StringIO(blob.decode())))
        self.assertEqual(table,[["eventName","eventCount","keyEvents"],["private-event","0","0"],["'=1+1","2","0"]])
        self.assertEqual(r["formula_cells_neutralized"],1)
        self.assertEqual(r["report_quality"],"UNCONFIRMED")
        self.assertNotIn("private-event",json.dumps(r))
        self.assertEqual(r["report_completeness"],"UNVERIFIED")
    def test_ga4_pagination_with_real_fixed_limit(self):
        first=ga4([(str(i),"1") for i in range(10000)],10001)
        second=ga4([("last","1")],10001)
        _,r=self.run_report("ga4.events_report",[(0,first),(10000,second)])
        self.assertEqual(r["rows"],10001)
        for pages in ([(0,first)],[(0,first),(9999,second)],
                      [(0,first),(10000,ga4([("0","1")],10001))],
                      [(0,first),(10000,ga4([("last","1")],10002))]):
            with self.assertRaises(Blocked):
                self.run_report("ga4.events_report",pages)
    def test_ga4_headers_metadata_and_errors(self):
        for change in ({"rowCount":True},{"rowCount":2},{"nextPageToken":"secret"},
                       {"metricHeaders":[]},{"metadata":{"subjectToThresholding":"false"}},{"rows":None}):
            response=ga4([("a","1")]); response.update(change)
            with self.assertRaises(Blocked):
                self.run_report("ga4.events_report",[(0,response)])
        _,r=self.run_report("ga4.events_report",[(0,ga4([],0,{"subjectToThresholding":True}))])
        self.assertEqual(r["report_quality"],"LIMITATION_INDICATED")
    def test_gsc_terminal_page_not_exhaustiveness(self):
        rows=[gsc(str(i)) for i in range(1000)]
        _,r=self.run_report("gsc.queries",[(0,{"rows":rows}),(1000,{"rows":[]})])
        self.assertEqual(r["rows"],1000)
        self.assertEqual(r["report_quality"],"TOP_ROWS_ONLY")
        self.assertEqual(r["report_completeness"],"UNVERIFIED")
        for pages in ([(0,{"rows":rows})],[(0,{"rows":[gsc("a"),gsc("a")]})],
                      [(0,{"rows":[gsc("a",ctr=2)]})],[(0,{"rows":[gsc("a",clicks=3)]})],
                      [(0,{"rows":[]}),(0,{"rows":[]})],[(0,{})]):
            with self.assertRaises(Blocked):
                self.run_report("gsc.queries",pages)
    def test_gsc_dates_and_plan_binding(self):
        with self.assertRaises(Blocked):
            self.run_report("gsc.dates",[(0,{"rows":[gsc("2026-11-01")]})])
        cap=capture("gsc.queries",[(0,{"rows":[gsc("a")]})])
        cap["plan_sha256"]="0"*64
        with self.assertRaisesRegex(Blocked,"REPORT_CAPTURE_PLAN_MISMATCH"):
            assemble(CFG,"example","gsc.queries",A,B,cap)
    def test_no_provider_or_overwrite_and_actual_local_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            c=p/"fixture.json"; o=p/"review.csv"
            c.write_text(json.dumps(capture("gsc.queries",[(0,{"rows":[gsc("private")]})])))
            r=export_recorded_report(CFG,"example","gsc.queries",A,B,c,o)
            self.assertEqual(r["artifact_status"],"NEW_LOCAL_REVIEW_CSV_WRITTEN")
            self.assertIn(b"private",o.read_bytes())
            prior=o.read_bytes()
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                export_recorded_report(CFG,"example","gsc.queries",A,B,c,o)
            self.assertEqual(o.read_bytes(),prior)
            self.assertFalse(r["live_read_allowed"])
    def test_invalid_numbers_and_dimension(self):
        for value in ("NaN","-1","1e999","1e-999"):
            with self.assertRaises(Blocked):
                self.run_report("ga4.events_report",[(0,ga4([("a",value)]))])
        with self.assertRaises(Blocked):
            self.run_report("ga4.events_report",[(0,ga4([("a\x00b","1")]))])
    def test_cli_never_calls_live(self):
        from contextlib import redirect_stdout
        from marketing_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.json"
            p.write_text(json.dumps(capture("gsc.queries",[(0,{"rows":[gsc("private")]})])))
            stdout=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.cli.execute") as live,redirect_stdout(stdout):
                rc=main(["export-recorded-report","--config","private","--client","example",
                         "--operation","gsc.queries","--start",A,"--end",B,"--capture",str(p)])
            self.assertEqual(rc,0)
            live.assert_not_called()
            self.assertEqual(json.loads(stdout.getvalue())["artifact_status"],"PREVIEW_ONLY")

    def test_page_digest_and_neutralized_collision(self):
        c=capture("gsc.queries",[(0,{"rows":[gsc("a")]})])
        c["pages"][0]["request_sha256"]=report_plan(CFG,"example","gsc.pages",A,B).digest
        with self.assertRaisesRegex(Blocked,"REPORT_PAGE_REQUEST_MISMATCH"):
            assemble(CFG,"example","gsc.queries",A,B,c)
        self.assertNotEqual(page_request_digest(report_plan(CFG,"example","gsc.queries",A,B),0),
                            page_request_digest(report_plan(CFG,"example","gsc.queries",A,B),1000))
        with self.assertRaisesRegex(Blocked,"CSV_NEUTRALIZATION_COLLISION"):
            self.run_report("ga4.events_report",[(0,ga4([("=1+1","1"),("'=1+1","2")]))])

    def test_explicit_empty_ga4_and_exact_gsc_page_boundary(self):
        response=ga4([],0)
        del response["rows"]
        _,r=self.run_report("ga4.events_report",[(0,response)])
        self.assertEqual(r["rows"],0)
        pages=[(offset,{"rows":[gsc(str(i)) for i in range(offset,offset+1000)]})
               for offset in range(0,100000,1000)]
        pages.append((100000,{"rows":[]}))
        _,r=self.run_report("gsc.queries",pages)
        self.assertEqual(r["rows"],100000)
        self.assertEqual(r["pages"],101)
        self.assertEqual(r["report_completeness"],"UNVERIFIED")

    def test_output_failure_never_publishes_partial_final_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            c=p/"fixture.json"; o=p/"review.csv"
            c.write_text(json.dumps(capture("gsc.queries",[(0,{"rows":[gsc("private")]})])))
            with patch("marketing_engine.report_pages.os.fsync",side_effect=OSError("fixture")):
                with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_WRITE_FAILED"):
                    export_recorded_report(CFG,"example","gsc.queries",A,B,c,o)
            self.assertFalse(o.exists())
            self.assertEqual(list(p.glob("*.part")),[])
            with patch("marketing_engine.report_pages.MAX_OUTPUT",40):
                with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_LIMIT"):
                    export_recorded_report(CFG,"example","gsc.queries",A,B,c,o)
            self.assertFalse(o.exists())

    def test_published_but_unconfirmed_is_reported_distinctly(self):
        import os
        from marketing_engine.report_pages import _write_new_csv
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp).resolve()/"review.csv"
            original_open=os.open
            def fail_reopen(path,*args,**kwargs):
                if Path(path)==target:
                    raise PermissionError("fixture")
                return original_open(path,*args,**kwargs)
            with patch("marketing_engine.report_pages.os.open",side_effect=fail_reopen):
                with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_PUBLISHED_UNCONFIRMED"):
                    _write_new_csv(target,b"column\r\nvalue\r\n")
            self.assertEqual(target.read_bytes(),b"column\r\nvalue\r\n")
            with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                _write_new_csv(target,b"replacement")
            self.assertEqual(target.read_bytes(),b"column\r\nvalue\r\n")


    def test_public_cli_published_unconfirmed_exact_code(self):
        import os
        from contextlib import redirect_stdout
        from marketing_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp).resolve()
            c=p/"fixture.json"; target=p/"review.csv"
            c.write_text(json.dumps(capture("gsc.queries",[(0,{"rows":[gsc("fixture")]})])))
            original_open=os.open
            def fail_reopen(path,*args,**kwargs):
                if Path(path)==target:
                    raise PermissionError("fixture")
                return original_open(path,*args,**kwargs)
            stdout=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.report_pages.os.open",side_effect=fail_reopen),redirect_stdout(stdout):
                rc=main(["export-recorded-report","--config","private","--client","example",
                         "--operation","gsc.queries","--start",A,"--end",B,"--capture",str(c),"--output",str(target)])
            self.assertEqual(rc,2)
            self.assertEqual(json.loads(stdout.getvalue())["code"],"REPORT_OUTPUT_PUBLISHED_UNCONFIRMED")
            self.assertTrue(target.is_file())
            self.assertIn(b"fixture",target.read_bytes())

    def test_ecommerce_recorded_quantities(self):
        op="ga4.ecommerce"
        response={"dimensionHeaders":[{"name":"itemId"}],
                  "metricHeaders":[{"name":n} for n in ("itemsViewed","itemsAddedToCart","itemsCheckedOut","itemsPurchased")],
                  "rows":[{"dimensionValues":[{"value":"fixture-item"}],
                           "metricValues":[{"value":v} for v in ("12","3","2","1")]}],"rowCount":1}
        _,r=self.run_report(op,[(0,response)])
        self.assertEqual(r["rows"],1)
        response["rows"][0]["metricValues"][0]["value"]="9223372036854775807"
        blob,_=self.run_report(op,[(0,response)])
        self.assertIn(b"9223372036854775807",blob)
        for bad in ("1.5","1e2","9223372036854775808"):
            response["rows"][0]["metricValues"][0]["value"]=bad
            with self.assertRaisesRegex(Blocked,"INVALID_ECOMMERCE_QUANTITY"):
                self.run_report(op,[(0,response)])
