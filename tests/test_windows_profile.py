"""Isolated Windows profile regression tests; never change real LocalAppData."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from marketing_engine.core import ROOT

NON_ELEVATED_WINDOWS = sys.platform == "win32" and not ctypes.windll.shell32.IsUserAnAdmin()

@unittest.skipUnless(NON_ELEVATED_WINDOWS, "Non-elevated Windows ACL runtime required")
class WindowsProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.profile = self.base / "LocalAppData"
        self.profile.mkdir()
        original = (ROOT / "scripts/windows-current-profile.ps1").read_text(encoding="utf-8")
        marker = "$local=[Environment]::GetFolderPath('LocalApplicationData')"
        self.assertEqual(original.count(marker), 1)
        # Only redirect the profile-root lookup in this synthetic copy.
        self.script = self.base / "fixture.ps1"
        self.script.write_text(original.replace(marker, "$local='" + str(self.profile).replace("'", "''") + "'"), encoding="utf-8")
        self.parent = self.profile / "Webactueel"
        self.root = self.parent / "MarketingEngine"

    def invoke(self, *args):
        return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(self.script), *args], capture_output=True, text=True, timeout=25)

    def result(self, *args):
        p = self.invoke(*args)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_missing_parent_audit_prepare_repeat(self):
        self.assertEqual(self.result()["Status"], "NOT_PREPARED")
        self.assertFalse(self.parent.exists())
        self.assertEqual(self.result("-Prepare")["Status"], "CURRENT_PROFILE_READY_OFFLINE")
        self.assertTrue((self.root / "STOP_ALL_READS.flag").is_file())
        before = (self.root / "clients.json").read_bytes()
        p = self.invoke("-Prepare")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("EXISTING_PROFILE_REVIEW_REQUIRED_NO_OVERWRITE", p.stderr)
        self.assertEqual((self.root / "clients.json").read_bytes(), before)
        self.assertEqual(self.result()["Status"], "CURRENT_PROFILE_READY_OFFLINE")

    def test_existing_parent_untouched(self):
        self.parent.mkdir()
        sentinel = self.parent / "keep.txt"
        sentinel.write_text("keep")
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-Acl -LiteralPath '" + str(self.parent).replace("'", "''") + "').Sddl"]
        before = subprocess.check_output(cmd, text=True)
        self.assertEqual(self.result()["Status"], "NOT_PREPARED")
        self.assertEqual(self.result("-Prepare")["Status"], "CURRENT_PROFILE_READY_OFFLINE")
        self.assertEqual(sentinel.read_text(), "keep")
        self.assertEqual(subprocess.check_output(cmd, text=True), before)

    def test_unsafe_parent_file(self):
        self.parent.write_text("do not overwrite")
        for args in ((), ("-Prepare",)):
            p = self.invoke(*args)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("EXPECTED_DIRECTORY", p.stderr)
        self.assertEqual(self.parent.read_text(), "do not overwrite")

    def test_unsafe_existing_root(self):
        self.root.mkdir(parents=True)
        p = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CURRENT_PROFILE_ACL_REVIEW_REQUIRED", p.stderr)
        p = self.invoke("-Prepare")
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.root / "clients.json").exists())

    def test_reparse_parent(self):
        target = self.base / "other"
        target.mkdir()
        p = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(self.parent), str(target)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        try:
            for args in ((), ("-Prepare",)):
                result = self.invoke(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("REPARSE_POINT_BLOCKED", result.stderr)
            self.assertEqual(list(target.iterdir()), [])
        finally:
            self.parent.rmdir()

@unittest.skipUnless(sys.platform == "win32" and not NON_ELEVATED_WINDOWS, "Elevated Windows only")
class WindowsElevationGateTests(unittest.TestCase):
    def test_elevation_rejected_before_profile_access(self):
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                            str(ROOT / "scripts/windows-current-profile.ps1")],
                           capture_output=True, text=True, timeout=25)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("RUN_AS_CURRENT_NON_ELEVATED_USER", p.stderr)


if __name__ == "__main__":
    unittest.main()
