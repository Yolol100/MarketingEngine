"""Regression coverage for shared offline JSON and recorded-page input."""
import hashlib
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from marketing_engine.core import Blocked, load_config, read_private_input, MAX_CONFIG
from marketing_engine.export_check import _read_json, _read_bound
from marketing_engine.local_exports import _read_snapshot, _READ_FLAGS
from marketing_engine.local_validation import _audit_bytes
from marketing_engine.preflight import read_private_bytes, read_private_json
from marketing_engine.measurement import load_trace, MAX_TRACE_BYTES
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

    def test_shared_snapshot_preserves_limits_and_error_codes(self):
        path = (self.root / "fixture.json").resolve()
        path.write_bytes(b"123")
        self.assertEqual(_read_snapshot(path, 3, unsafe_code="SIZE", changed_code="DRIFT"), b"123")
        with patch("marketing_engine.local_exports.os.open") as opened:
            with self.assertRaisesRegex(Blocked, "^SIZE$"):
                _read_snapshot(path, 2, unsafe_code="SIZE", changed_code="DRIFT")
            opened.assert_not_called()
        with patch("marketing_engine.local_exports._same_open_file", return_value=False):
            with self.assertRaisesRegex(Blocked, "^EXPORT_CHANGED$"):
                _read_bound(path)
        db = (self.root / "audit.sqlite3").resolve()
        db.write_bytes(b"SQLite format 3\x00")
        with patch("marketing_engine.local_exports._same_open_file", return_value=False):
            with self.assertRaisesRegex(Blocked, "^AUDIT_DATABASE_CHANGED$"):
                _audit_bytes(db)

    def test_shared_snapshot_rechecks_handle_and_directory(self):
        path = (self.root / "fixture.json").resolve()
        path.write_bytes(b"{}")
        with patch("marketing_engine.local_exports._bound_path",
                   side_effect=[None, Blocked("EXPORT_HANDLE_PATH_MISMATCH")]):
            with self.assertRaisesRegex(Blocked, "^EXPORT_HANDLE_PATH_MISMATCH$"):
                _read_bound(path)
        with patch("marketing_engine.local_exports._require_directory",
                   side_effect=[None, None, Blocked("EXPORT_DIRECTORY_CHANGED")]):
            with self.assertRaisesRegex(Blocked, "^EXPORT_DIRECTORY_CHANGED$"):
                _read_bound(path)

    def test_shared_snapshot_refuses_nonregular_entries(self):
        directory = self.root.resolve()
        with patch("marketing_engine.local_exports.os.open") as opened:
            with self.assertRaisesRegex(Blocked, "^UNSAFE$"):
                _read_snapshot(directory, 100, unsafe_code="UNSAFE", changed_code="DRIFT")
            opened.assert_not_called()
        if hasattr(os, "O_NONBLOCK"):
            self.assertTrue(_READ_FLAGS & os.O_NONBLOCK)
        if hasattr(os, "O_NOFOLLOW"):
            self.assertTrue(_READ_FLAGS & os.O_NOFOLLOW)

    def test_audit_snapshot_preserves_quiescence_check(self):
        db = (self.root / "audit.sqlite3").resolve()
        db.write_bytes(b"SQLite format 3\x00")
        self.assertEqual(_audit_bytes(db), b"SQLite format 3\x00")
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = db.with_name(db.name + suffix)
            sidecar.touch()
            with patch("marketing_engine.local_validation._read_snapshot") as read:
                with self.assertRaisesRegex(Blocked, "^AUDIT_DATABASE_NOT_QUIESCENT$"):
                    _audit_bytes(db)
                read.assert_not_called()
            sidecar.unlink()

    def test_private_inputs_reuse_bound_snapshot(self):
        path = self.root / "clients.json"
        raw = b'{"schema_version":1,"live_reads_enabled":false,"clients":{"test":{"ga4_property_id":"123"}}}'
        path.write_bytes(raw)
        self.assertEqual(load_config(path)[0], path.resolve())
        self.assertEqual(read_private_bytes(path), raw)
        self.assertEqual(read_private_json(path), load_config(path)[1])
        self.assertEqual(load_trace(path), load_config(path)[1])
        with patch("marketing_engine.local_exports._same_open_file", return_value=False):
            for reader, code in ((load_config, "INVALID_CONFIG_FILE"),
                                 (read_private_bytes, "PRIVATE_INPUT_INVALID"),
                                 (load_trace, "INVALID_MEASUREMENT_TRACE")):
                with self.subTest(reader=reader.__name__), self.assertRaisesRegex(Blocked, "^"+code+"$"):
                    reader(path)

    def test_private_inputs_reject_hardlinks(self):
        source = self.root / "source.json"
        source.write_bytes(b"{}")
        alias = self.root / "alias.json"
        try:
            os.link(source, alias)
        except OSError:
            self.skipTest("hardlink unavailable")
        for reader, code in ((load_config, "INVALID_CONFIG_FILE"),
                             (read_private_bytes, "PRIVATE_INPUT_INVALID"),
                             (load_trace, "INVALID_MEASUREMENT_TRACE")):
            with self.subTest(reader=reader.__name__), self.assertRaisesRegex(Blocked, "^"+code+"$"):
                reader(alias)

    def test_private_input_limits_and_empty_errors(self):
        path = self.root / "input.json"
        path.write_bytes(b"{}")
        self.assertEqual(read_private_input(path, 2, "LIMIT")[1], b"{}")
        for limit in (-1, 0, True, 1):
            with self.subTest(limit=limit), self.assertRaisesRegex(Blocked, "^LIMIT$"):
                read_private_input(path, limit, "LIMIT")
        for reader, limit, code in ((load_config, MAX_CONFIG, "INVALID_CONFIG_FILE"),
                                    (load_trace, MAX_TRACE_BYTES, "INVALID_MEASUREMENT_TRACE")):
            path.write_bytes(b" " * (limit + 1))
            with self.assertRaisesRegex(Blocked, "^"+code+"$"):
                reader(path)
        path.write_bytes(b"")
        for reader, code in ((load_config, "INVALID_CONFIG_JSON"),
                             (read_private_bytes, "PRIVATE_INPUT_INVALID"),
                             (load_trace, "INVALID_MEASUREMENT_TRACE")):
            with self.assertRaisesRegex(Blocked, "^"+code+"$"):
                reader(path)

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
