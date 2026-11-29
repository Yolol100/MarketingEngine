import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.local_exports import inventory_directory

class LocalExportsTests(unittest.TestCase):
    def test_duplicates_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/"private-client.csv").write_bytes(b"synthetic,1")
            (d/"copy.csv").write_bytes(b"synthetic,1")
            (d/"report.json").write_bytes(b"{}")
            (d/"oauth-desktop.json").write_bytes(b"NEVER_READ")
            (d/"unrelated.exe").write_bytes(b"x")
            (d/"nested").mkdir()
            (d/"nested"/"child.csv").write_bytes(b"x")
            r=inventory_directory(d)
            self.assertEqual(r["scanned_files"],3)
            self.assertEqual(r["duplicate_files"],1)
            self.assertEqual(r["unique_byte_sequences"],2)
            self.assertEqual(r["formats"],{"csv":2,"json":1})
            self.assertEqual(r["skipped"]["OUT_OF_SCOPE"],3)
            self.assertFalse(r["content_validated"])
            self.assertEqual(r["report_completeness"],"UNVERIFIED")
            self.assertNotIn("private-client",json.dumps(r))
            self.assertNotIn("synthetic",json.dumps(r))
    def test_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"a.csv").write_bytes(b"12345")
            with patch("marketing_engine.local_exports.MAX_FILE",4):
                self.assertEqual(inventory_directory(p)["skipped"],{"SIZE_LIMIT":1})
            (p/"b.csv").write_bytes(b"1")
            with patch("marketing_engine.local_exports.MAX_FILES",1),self.assertRaises(Blocked):
                inventory_directory(p)
    def test_read_failure_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"a.csv").write_bytes(b"1")
            with patch("marketing_engine.local_exports._digest",side_effect=Blocked("EXPORT_CHANGED")):
                r=inventory_directory(p)
            self.assertEqual(r["scanned_files"],0)
            self.assertEqual(r["skipped"],{"CHANGED_DURING_SCAN":1})
            self.assertEqual(r["scan_completeness"],"PARTIAL")
    def test_checkout_and_regular_file_rejected(self):
        from marketing_engine.core import ROOT
        with self.assertRaises(Blocked):
            inventory_directory(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"a.csv"
            p.write_bytes(b"1")
            with self.assertRaises(Blocked):
                inventory_directory(p)
    def test_symlink_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"original.csv").write_bytes(b"1")
            try:
                (p/"link.csv").symlink_to(p/"original.csv")
            except OSError:
                self.skipTest("symlink not permitted")
            r=inventory_directory(p)
            self.assertEqual(r["scanned_files"],1)
            self.assertEqual(r["skipped"],{"UNSAFE_OR_NONREGULAR":1})


    def test_explicit_recursive_inventory_and_depth_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"nested").mkdir()
            (p/"nested"/"a.csv").write_bytes(b"1")
            (p/"nested"/"deep").mkdir()
            (p/"nested"/"deep"/"b.csv").write_bytes(b"1")
            self.assertEqual(inventory_directory(p)["scanned_files"],0)
            r=inventory_directory(p,True)
            self.assertEqual(r["scanned_files"],2)
            self.assertEqual(r["duplicate_files"],1)
            with patch("marketing_engine.local_exports.MAX_DEPTH",1):
                r=inventory_directory(p,True)
                self.assertEqual(r["scanned_files"],1)
                self.assertEqual(r["skipped"],{"DEPTH_LIMIT":1})

    def test_handle_mismatch_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"a.csv").write_bytes(b"synthetic")
            with patch("marketing_engine.local_exports._bound_path",side_effect=Blocked("EXPORT_HANDLE_PATH_MISMATCH")):
                r=inventory_directory(p)
            self.assertEqual(r["scanned_files"],0)
            self.assertEqual(r["skipped"],{"SECURITY_REJECTED":1})
            self.assertEqual(r["scan_completeness"],"PARTIAL")
    def test_directory_change_blocks_whole_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"a.csv").write_bytes(b"1")
            with patch("marketing_engine.local_exports._require_directory",side_effect=Blocked("EXPORT_DIRECTORY_CHANGED")):
                with self.assertRaisesRegex(Blocked,"EXPORT_DIRECTORY_CHANGED"):
                    inventory_directory(p)
    def test_hardlinks_rejected_without_digest(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"allowed").mkdir()
            (p/"outside.csv").write_bytes(b"synthetic")
            try:
                os.link(p/"outside.csv",p/"allowed"/"alias.csv")
            except OSError:
                self.skipTest("hardlink unavailable")
            with patch("marketing_engine.local_exports._digest") as digest:
                r=inventory_directory(p/"allowed")
            digest.assert_not_called()
            self.assertEqual(r["scanned_files"],0)
            self.assertEqual(r["scan_completeness"],"PARTIAL")
            self.assertEqual(r["skipped"],{"UNSAFE_OR_NONREGULAR":1})

    def test_permission_and_missing_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"a.csv").write_bytes(b"1")
            for exc,code in ((PermissionError(),"UNREADABLE"),(FileNotFoundError(),"CHANGED_DURING_SCAN")):
                with patch("marketing_engine.local_exports._digest",side_effect=exc):
                    r=inventory_directory(p)
                self.assertEqual(r["skipped"],{code:1})
                self.assertEqual(r["scan_completeness"],"PARTIAL")

    def test_real_windows_junction_not_traversed(self):
        import os
        import subprocess
        if os.name!="nt":
            self.skipTest("Windows junction fixture")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            allowed=p/"allowed"
            outside=p/"outside"
            allowed.mkdir()
            outside.mkdir()
            (outside/"fixture.csv").write_bytes(b"synthetic")
            junction=allowed/"junction"
            result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(junction),str(outside)],
                                  capture_output=True,timeout=10)
            if result.returncode:
                self.skipTest("junction not permitted")
            try:
                with patch("marketing_engine.local_exports._digest") as digest:
                    r=inventory_directory(allowed,True)
                digest.assert_not_called()
                self.assertEqual(r["scanned_files"],0)
                self.assertEqual(r["skipped"],{"UNSAFE_OR_NONREGULAR":1})
                self.assertEqual(r["scan_completeness"],"PARTIAL")
            finally:
                os.rmdir(junction)
