import unittest
from worker_api import EXPECTED, CLIENT, LIVE_STATUS, snapshot


class WorkerApiContract(unittest.TestCase):
    def test_fixed_request_scope(self):
        self.assertEqual(EXPECTED, {"mode":"OFFLINE_ONLY","client":"qa_tenant"})
        self.assertEqual(CLIENT, "qa_tenant")

    def test_provider_states_are_not_live_pass(self):
        self.assertEqual(LIVE_STATUS["ads"], "BLOCKED_AUTH")
        self.assertEqual(LIVE_STATUS["ga4"], "EMPTY_UNCONFIRMED")
        self.assertEqual(LIVE_STATUS["gtm"], "BLOCKED_PERMISSION")
        self.assertEqual(LIVE_STATUS["gsc"], "NOT_RUN")

    def test_report_snapshot_is_offline_and_complete(self):
        metrics, proof = snapshot()
        self.assertEqual(metrics, {
            "offline_pass_plans":73,"ads_report_plans":35,"ga4_report_plans":22,
            "gsc_report_plans":14,"gtm_report_plans":2
        })
        self.assertEqual(len(proof),64)


if __name__ == "__main__":
    unittest.main()
