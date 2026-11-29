import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from marketing_engine.core import Blocked
from marketing_engine.export_check import check_export
from marketing_engine.local_exports import inventory_directory

class BatchStructureTests(unittest.TestCase):
    def test_archive_crc_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.zip"
            with zipfile.ZipFile(p,"w",compression=zipfile.ZIP_STORED) as z:
                z.writestr("report.csv",b"fixture-unique-content")
            r=check_export(p,verify_zip=True)
            self.assertEqual(r["structure"],"ZIP_MEMBER_READ_CRC_CHECKED")
            self.assertEqual(r["read_crc_checked_members"],1)
            self.assertFalse(r["member_contents_validated"])
            p.write_bytes(p.read_bytes().replace(b"fixture-unique-content",b"fixture-corrupt-bytes!",1))
            self.assertEqual(check_export(p)["structure"],"ZIP_CENTRAL_DIRECTORY_ONLY")
            with self.assertRaises(Blocked):
                check_export(p,verify_zip=True)
    def test_batch_private_aggregate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"private-client.csv").write_text("a,b\n=1,2\n")
            (root/"uneven.csv").write_text("a,b\n1\n")
            (root/"valid.json").write_text('{"a":1}')
            (root/"invalid.json").write_text('{"a":}')
            (root/"backup.aea").write_bytes(b"unknown")
            (root/"sub").mkdir()
            with zipfile.ZipFile(root/"sub"/"fixture.zip","w") as z:
                z.writestr("report.csv","a,b\n1,2")
            r=inventory_directory(root,True,True,True)
            self.assertEqual(r["scanned_files"],6)
            self.assertEqual(r["structure_counts"]["PARSED_OR_CRC_CHECKED"],4)
            self.assertEqual(r["structure_counts"]["BLOCKED_OR_CHANGED"],1)
            self.assertEqual(r["structure_counts"]["NOT_SUPPORTED"],1)
            self.assertEqual(r["structure_counts"]["CSV_FORMULA_WARNING_FILES"],1)
            self.assertEqual(r["structure_counts"]["CSV_NONUNIFORM_WIDTH"],1)
            self.assertEqual(r["structure_formats"]["ZIP_MEMBER_READ_CRC_CHECKED"],1)
            self.assertNotIn("private-client",json.dumps(r))
            self.assertEqual(r["report_completeness"],"UNVERIFIED")
    def test_crc_requires_explicit_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(Blocked,"ZIP_CHECK_REQUIRES_STRUCTURE"):
                inventory_directory(tmp,verify_zip=True)
    def test_cli_aggregate(self):
        import io
        from contextlib import redirect_stdout
        from marketing_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.csv"
            p.write_text("a;b\n1;2\n")
            out=io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["inventory-files","--directory",tmp,"--check-structure","--delimiter",";"]),0)
            r=json.loads(out.getvalue())
            self.assertEqual(r["structure_counts"],{"PARSED_OR_CRC_CHECKED":1})
            self.assertEqual(r["csv_delimiter"],";")

    def test_batch_blocked_codes_are_aggregated_and_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"invalid.json").write_text("{")
            (root/"valid.csv").write_text("a,b\n1,2\n")
            r=inventory_directory(root,check_structure=True)
            self.assertEqual(r["structure_completeness"],"PARTIAL")
            self.assertEqual(r["structure_errors"],{"INVALID_OR_UNREADABLE_EXPORT":1})
            self.assertEqual(r["structure_counts"]["PARSED_OR_CRC_CHECKED"],1)

    def test_deflate_failure_is_sanitized(self):
        import zlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.zip"
            with zipfile.ZipFile(p,"w",compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("file.csv",b"fixture")
            with patch("marketing_engine.export_check.zipfile.ZipFile.open",side_effect=zlib.error("private fixture")):
                with self.assertRaises(Blocked) as ctx:
                    check_export(p,verify_zip=True)
            self.assertEqual(str(ctx.exception),"INVALID_OR_UNREADABLE_EXPORT")
