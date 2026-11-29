import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from marketing_engine.core import Blocked
from marketing_engine.export_check import check_export

class ExportCheckTests(unittest.TestCase):
    def test_csv_structure_formula_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.csv"
            p.write_bytes(b"name;cost\nprivate-example;=1+1\nother;-2\n")
            r=check_export(p,";")
            self.assertEqual(r["rows_including_headers"],3)
            self.assertEqual(r["row_widths"],[2])
            self.assertEqual(r["possible_formula_cells"],2)
            self.assertNotIn("private-example",json.dumps(r))
            self.assertEqual(r["import_compatibility"],"NOT_RUN")
    def test_bad_csv_and_invalid_delimiter(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.csv"
            p.write_bytes(b'"unclosed')
            with self.assertRaises(Blocked):
                check_export(p)
            with self.assertRaises(Blocked):
                check_export(p,"|")
    def test_json_privacy_and_invalid_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.json"
            p.write_text('{"private-field":[1,2]}')
            self.assertEqual(check_export(p)["top_level_items"],1)
            self.assertNotIn("private-field",json.dumps(check_export(p)))
            for bad in ('{"a":NaN}','{"a":1e999}','{"a":1,"a":2}','3'):
                p.write_text(bad)
                with self.assertRaises(Blocked):
                    check_export(p)
    def test_zip_only_metadata_and_unsafe_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("folder/report.csv","not examined")
            r=check_export(p)
            self.assertEqual(r["members"],1)
            self.assertFalse(r["member_contents_validated"])
            for bad in ("../escape.csv","C:/escape.csv","/escape.csv","x\\y.csv","NUL.csv"):
                with zipfile.ZipFile(p,"w") as z:
                    z.writestr(bad.replace(chr(92),chr(47)),"synthetic")
                if chr(92) in bad:
                    p.write_bytes(p.read_bytes().replace(bad.replace(chr(92),chr(47)).encode(),bad.encode()))
                with self.subTest(bad=bad),self.assertRaises(Blocked):
                    check_export(p)
    def test_sensitive_and_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"oauth-desktop.json").write_text("{}")
            with self.assertRaises(Blocked):
                check_export(p/"oauth-desktop.json")
            a=p/"source.csv"
            a.write_text("synthetic")
            b=p/"alias.csv"
            try:
                os.link(a,b)
            except OSError:
                self.skipTest("hardlink unavailable")
            with self.assertRaises(Blocked):
                check_export(b)
    def test_cli_checks_without_provider(self):
        from contextlib import redirect_stdout
        from unittest.mock import patch
        from marketing_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.csv"
            p.write_text("col\nvalue\n")
            stream=io.StringIO()
            with patch("marketing_engine.cli.execute") as execute,redirect_stdout(stream):
                self.assertEqual(main(["check-export","--file",str(p)]),0)
                execute.assert_not_called()
            self.assertEqual(json.loads(stream.getvalue())["status"],"LOCAL_STRUCTURE_ONLY")
