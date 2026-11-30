"""Compact CLI entry: existing commands remain available; never release providers."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import cli
from marketing_engine.core import Blocked

class CompactStartTests(unittest.TestCase):
    def call(self, args):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = cli.main(args)
        return code, json.loads(stdout.getvalue())

    def test_no_config_off_windows_is_overview_not_pass(self):
        with patch.object(cli, "doctor", return_value={"python_supported":True,"platform":"Linux",
                  "production":"BLOCKED","provider_access":"NOT_RUN","live_write_allowed":False}), \
             patch.object(cli, "watchdog_check") as watchdog, patch.object(cli, "execute") as execute:
            code, out = self.call(["start"])
        self.assertEqual(code, 0)
        self.assertEqual(out["profile_check"], "NOT_RUN")
        self.assertEqual(out["production"], "BLOCKED")
        self.assertFalse(out["live_write_allowed"])
        watchdog.assert_not_called()
        execute.assert_not_called()

    def test_windows_default_is_fixed_private_profile(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(Path("synthetic-profile").absolute())}), \
             patch.object(cli, "doctor", return_value={"python_supported":True,"platform":"Windows",
                  "production":"BLOCKED","provider_access":"NOT_RUN","live_write_allowed":False}), \
             patch.object(cli, "watchdog_check", return_value={"watchdog_pass":True,"issues":[],
                  "stop_marker":"REGULAR_FILE_OBSERVED"}) as watchdog:
            code, out = self.call(["start"])
            watchdog.assert_called_once_with(Path(os.environ["LOCALAPPDATA"])/"Webactueel"/"MarketingEngine"/"clients.json")
        self.assertEqual(code, 0)
        self.assertEqual(out["profile_check"], "NO_DRIFT_OBSERVED")
        self.assertEqual(out["provider_access"], "NOT_RUN")

    def test_real_offline_config_stop_and_missing_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root/"clients.json"
            config.write_text(json.dumps({"schema_version":1,"live_reads_enabled":False,
                "clients":{"example":{"ga4_property_id":"123456"}}}), encoding="utf-8")
            stop = root/"STOP_ALL_READS.flag"
            stop.touch()
            code, out = self.call(["start","--config",str(config)])
            self.assertEqual(code, 0)
            self.assertTrue(out["watchdog_pass"])
            self.assertEqual(out["production"], "BLOCKED")
            self.assertNotIn("123456",json.dumps(out))
            self.assertEqual(set(p.name for p in root.iterdir()),{"clients.json","STOP_ALL_READS.flag"})
            stop.unlink()
            code, out = self.call(["start","--config",str(config)])
            self.assertEqual(code, 2)
            self.assertFalse(out["watchdog_pass"])
            self.assertIn("STOP_MARKER_MISSING",out["issues"])
            self.assertFalse(stop.exists())

    def test_existing_export_dispatch_preserves_all_arguments(self):
        commands = (("export-recorded-optional", cli.OPTIONAL_REPORTS, "export_optional_capture"),
                    ("export-recorded-ads", cli.ADS_REPORTS, "export_ads_capture"),
                    ("export-recorded-report", cli.REPORTS_WITH_PAGES, "export_recorded_report"))
        for name, operations, function in commands:
            operation = sorted(operations)[0]
            with self.subTest(command=name), patch.object(cli, "load_config", return_value=(None,{"synthetic":True})), \
                 patch.object(cli, function, return_value={"status":"SYNTHETIC"}) as export:
                code, out = self.call([name,"--config","private","--client","example","--operation",operation,
                    "--start","2026-01-01","--end","2026-01-31","--capture","fixture","--output","output"])
                self.assertEqual(code, 0)
                export.assert_called_once_with({"synthetic":True},"example",operation,"2026-01-01","2026-01-31","fixture","output")

    def test_legacy_required_dates_and_invalid_argument_contract(self):
        operation = sorted(cli.REPORTS_WITH_PAGES)[0]
        code, out = self.call(["export-recorded-report","--config","private","--client","example",
                               "--operation",operation,"--capture","fixture"])
        self.assertEqual(code,2)
        self.assertEqual(out,{"status":"BLOCKED","code":"INVALID_ARGUMENTS","live_write_allowed":False})
        code, out = self.call([])
        self.assertEqual(code,2)
        self.assertEqual(out["code"],"INVALID_ARGUMENTS")
