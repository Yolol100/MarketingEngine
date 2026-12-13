"""Verify pinned source checkout and the isolation contract without provider access."""
from pathlib import Path
import ast
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "agent": "298cdedbc7b73658a9c04f207fe098b2097e912a",
    "ads": "d4ad32ea7e575edc4110bb0d1a1e58798c15b0fb",
    "ecommerce": "0711326ae8ace9f77c54562c5f0e01d6f5fde679",
}

class SourceContract(unittest.TestCase):
    def test_sources_and_licenses(self):
        for name, pin in PINS.items():
            with self.subTest(name=name):
                actual = subprocess.check_output(
                    ["git", "-C", str(ROOT / name), "rev-parse", "HEAD"], text=True
                ).strip()
                self.assertEqual(actual, pin)
                self.assertIn("MIT License", (ROOT / name / "LICENSE").read_text(encoding="utf-8"))
                self.assertFalse(subprocess.check_output(
                    ["git", "-C", str(ROOT / name), "status", "--porcelain"], text=True
                ).strip())
        self.assertFalse((ROOT / "marketing_engine").exists())

    def test_gateway_and_runtime_contract(self):
        gateway = (ROOT / "gateway.py").read_text(encoding="utf-8")
        ast.parse(gateway)
        runtime = (ROOT / "run.sh").read_text(encoding="utf-8")
        for flag in ("--network none", "--read-only", "--cap-drop=ALL",
                     "--security-opt=no-new-privileges", "--user 65532:65532"):
            self.assertIn(flag, runtime)
        self.assertNotIn("--privileged", runtime)
        self.assertNotIn("--publish", runtime)
        self.assertIn("UNKNOWN_OR_DISABLED_TOOL", gateway)
        self.assertIn("keyring.backends.null.Keyring", gateway)
        self.assertIn("mcp==2.3.0", (ROOT / "locks/ads.txt").read_text())
        self.assertIn("mcp==1.30.0", (ROOT / "locks/ecommerce.txt").read_text())

if __name__ == "__main__":
    unittest.main(verbosity=2)
