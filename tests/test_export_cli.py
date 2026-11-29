import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
from marketing_engine.cli import main
from marketing_engine.report_plans import REPORTS, GA4, GSC, EXTRA_DATED
from marketing_engine.ads_report_plans import ADS_REPORTS
CFG={"clients":{"example":{"ads_customer_id":"1234567890","ga4_property_id":"123456789",
    "gsc_property":"https://example.com/","public_origin":"https://example.com",
    "gbp_location_id":"123456789","merchant_account_id":"123456789",
    "youtube_channel_id":"UC"+"x"*22}}}
class ExportCliTests(unittest.TestCase):
    def invoke(self,args):
        stream=io.StringIO()
        with redirect_stdout(stream),redirect_stderr(io.StringIO()):
            rc=main(args)
        return rc,json.loads(stream.getvalue())
    def test_offline_never_executes_and_read_rejects_all_new_ops(self):
        with patch("marketing_engine.cli.execute",side_effect=AssertionError("network")) as execute,patch("marketing_engine.cli.load_config",return_value=(None,CFG)):
            rc,data=self.invoke(["export-coverage","--start","2025-07-28","--end","2026-11-27"])
            self.assertEqual(rc,0)
            self.assertFalse(data["live_read_allowed"])
            for op in REPORTS:
                dated=op in GA4 or op in GSC or op in EXTRA_DATED or (op in ADS_REPORTS and ADS_REPORTS[op][3])
                args=["--config","private","--client","example","--operation",op]
                rc,data=self.invoke(["export-report-plan"]+args+(["--start","2026-10-01","--end","2026-10-31"] if dated else []))
                self.assertEqual(rc,0,op)
                self.assertFalse(data["live_read_allowed"])
                for key in ("target","url","body","login_customer_id"):
                    self.assertNotIn(key,data)
                rc,data=self.invoke(["read"]+args+["--confirm-plan","x"])
                self.assertEqual(rc,2)
                self.assertEqual(data["code"],"INVALID_ARGUMENTS")
            execute.assert_not_called()
