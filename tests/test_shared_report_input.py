"""Regression coverage for shared offline JSON and recorded-page input."""
import hashlib
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from marketing_engine.core import Blocked
from marketing_engine.export_check import _read_json
from marketing_engine.final_routes import load_json as load_final_json
from marketing_engine.gtm_compare import _read as read_gtm
from marketing_engine.evidence_review import review as review_evidence
from marketing_engine.parameter_collect import load_json
from marketing_engine.report_pages import _replay_recorded_pages


class SharedReportInputTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def read(self, name, raw, **kwargs):
        path=self.root/name
        path.write_bytes(raw)
        return _read_json(path,required_code="REQUIRED",invalid_code="INVALID",**kwargs)

    def test_exact_bytes_and_decimal_precision(self):
        raw=b'{"metric":0.1234567890123456789012345}\n'
        value,original=self.read("fixture.json",raw,parse_float=Decimal)
        self.assertEqual(value["metric"],Decimal("0.1234567890123456789012345"))
        self.assertEqual(original,raw)
        parsed,digest=load_json(self.root/"fixture.json",1024,parse_float=Decimal)
        self.assertEqual(parsed,value)
        self.assertEqual(digest,hashlib.sha256(raw).hexdigest())

    def test_format_size_and_parse_errors_remain_distinct(self):
        for name,raw,limit,code in (
            ("fixture.csv",b"{}",10,"REQUIRED"),
            ("fixture.json",b"{}",1,"REQUIRED"),
            ("fixture.json",b"{",10,"INVALID"),
            ("fixture.json",b"\xff",10,"INVALID"),
        ):
            with self.subTest(name=name,raw=raw,limit=limit):
                with self.assertRaisesRegex(Blocked,code):
                    self.read(name,raw,max_bytes=limit)

    def test_core_json_rejections_are_not_relabelled(self):
        for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":1e999}'):
            with self.subTest(raw=raw):
                with self.assertRaises(Blocked) as exc:
                    self.read("fixture.json",raw)
                self.assertNotEqual(str(exc.exception),"INVALID")

    def test_recorded_page_binding_and_count(self):
        pages=[{"request_sha256":"0","response":{"rows":[1]}},
               {"request_sha256":"next","response":{"rows":[2]}}]
        derive=lambda plan,cursor:SimpleNamespace(digest=str(cursor))
        collect=lambda replay:(replay(None,0),replay(None,"next"))
        self.assertEqual(_replay_recorded_pages(pages,derive,collect),
                         ({"rows":[1]},{"rows":[2]}))
        with self.assertRaisesRegex(Blocked,"REPORT_PAGES_INCOMPLETE"):
            _replay_recorded_pages(pages[:1],derive,collect)
        with self.assertRaisesRegex(Blocked,"REPORT_PAGE_AFTER_END"):
            _replay_recorded_pages(pages,derive,lambda replay:replay(None,0))
        for bad in (None,{"request_sha256":"wrong","response":{}},
                    {"request_sha256":"0","response":{},"extra":True}):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(Blocked,"REPORT_PAGE_REQUEST_MISMATCH"):
                    _replay_recorded_pages([bad],derive,lambda replay:replay(None,0))

    def test_final_and_gtm_shared_input_contracts(self):
        raw=b'{"exportFormatVersion":2,"containerVersion":{}}' + b"\n"
        p=self.root/"fixture.json"
        p.write_bytes(raw)
        digest=hashlib.sha256(raw).hexdigest()
        self.assertEqual(load_final_json(p),({"exportFormatVersion":2,"containerVersion":{}},digest))
        self.assertEqual(read_gtm(p),({},digest))
        for name,raw,final_code,gtm_code in (
            ("fixture.csv",b"{}","FINAL_JSON_REQUIRED","GTM_EXPORT_JSON_REQUIRED"),
            ("fixture.json",b"{","FINAL_INVALID_JSON","INVALID_GTM_EXPORT"),
            ("fixture.json",b'{"x":1,"x":2}',"DUPLICATE_JSON_KEY","DUPLICATE_JSON_KEY"),
        ):
            p=self.root/name
            p.write_bytes(raw)
            with self.subTest(name=name,raw=raw):
                with self.assertRaisesRegex(Blocked,"^"+final_code+"$"):
                    load_final_json(p)
                with self.assertRaisesRegex(Blocked,"^"+gtm_code+"$"):
                    read_gtm(p)

    def test_evidence_shared_input_preserves_limit_and_validation_order(self):
        cfg={"clients":{"example":{}}}
        p=self.root/"fixture.json"
        p.write_bytes(b"{}"+b" "*(1024*1024-2))
        with self.assertRaisesRegex(Blocked,"^INVALID_EVIDENCE_ENVELOPE$"):
            review_evidence(cfg,"example","research.autocomplete",p)
        p.write_bytes(b"{}"+b" "*(1024*1024-1))
        with self.assertRaisesRegex(Blocked,"^INVALID_EVIDENCE_FILE$"):
            review_evidence(cfg,"example","research.autocomplete",p)
        with self.assertRaisesRegex(Blocked,"^INVALID_EVIDENCE_ROUTE$"):
            review_evidence(cfg,"unknown","research.autocomplete",p)

