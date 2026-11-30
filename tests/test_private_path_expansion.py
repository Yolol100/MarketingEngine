import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from marketing_engine.core import Blocked, private_path
from marketing_engine.cli import main


class PrivatePathExpansionTests(unittest.TestCase):
    def test_expansion_failure_is_blocked(self):
        with patch.object(Path, "expanduser", side_effect=RuntimeError("private detail")):
            with self.assertRaisesRegex(Blocked, "PRIVATE_PATH_UNAVAILABLE"):
                private_path("~nonexistent-user/config.json")

    def test_cli_expansion_error_is_sanitized(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(Path, "expanduser", side_effect=RuntimeError("private detail")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = main(["plan", "--config", "~nonexistent-user/config.json", "--client", "example", "--operation", "pagespeed.mobile"])
        self.assertEqual(result, 2)
        self.assertEqual(json.loads(out.getvalue())["code"], "PRIVATE_PATH_UNAVAILABLE")
        self.assertNotIn("private detail", out.getvalue() + err.getvalue())


if __name__ == "__main__":
    unittest.main()
