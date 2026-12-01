"""Offline collection-to-inbox and notification handoff regression tests."""
import copy
import json
import unittest
from decimal import Decimal

from marketing_engine import ads_daily_handoff as handoff, ads_daily_job as daily
from marketing_engine import transport, provider_validation
from marketing_engine.core import Blocked, canonical, sha
import test_ads_daily_job as daily_tests
from test_ads_optimization_pipeline import bundle, NOW, CFG, CUSTOMER, response
from unittest.mock import patch


class HandoffTests(unittest.TestCase):
    def test_reconstruct_four_fixed_captures_and_preserve_decimal(self):
        data = bundle()
        response(data, "current")["results"][0]["metrics"]["conversions"] = Decimal("2.5000015")
        metadata = {k: v for k, v in data.items() if k != "captures"}
        with patch.object(transport, "_http_json") as net, \
             patch.object(transport, "get_credential") as creds:
            blobs, manifest, overview = handoff.collect_bundle(
                CFG, "example", metadata, data["captures"], now=NOW)
            net.assert_not_called()
            creds.assert_not_called()
        self.assertEqual(set(blobs), set(daily.pipe.SOURCES))
        self.assertIn(b'"conversions":"2.5000015"', blobs["current"])
        self.assertEqual(overview["campaign_count"], 2)
        self.assertEqual(overview["campaigns"][0]["rounded_conversion_cells"], 1)
        self.assertEqual(json.loads(manifest)["slot_utc"], NOW.date().isoformat())
        self.assertFalse(overview["live_write_allowed"])
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)

    def test_invalid_and_extra_recorded_pages_block(self):
        for case in ("bad_request", "wrong_plan", "extra_page", "missing_report", "live"):
            with self.subTest(case=case):
                data = bundle()
                cfg = CFG
                if case == "bad_request":
                    data["captures"]["current"]["pages"][0]["request_sha256"] = "0" * 64
                elif case == "wrong_plan":
                    data["captures"]["settings"]["plan_sha256"] = "0" * 64
                elif case == "extra_page":
                    pages = data["captures"]["account"]["pages"]
                    pages.append(copy.deepcopy(pages[0]))
                elif case == "missing_report":
                    del data["captures"]["previous"]
                else:
                    cfg = dict(CFG, live_reads_enabled=True)
                metadata = {k: v for k, v in data.items() if k != "captures"}
                with self.assertRaises(Blocked):
                    handoff.collect_bundle(cfg, "example", metadata, data["captures"], now=NOW)

    def test_notice_is_fixed_redacted_and_never_authorizes_send(self):
        n = notice(["CURRENT_SLOT_MISSING", "WATCHDOG_ATTENTION"])
        result = handoff.prepare_notice(n, expected_slot=NOW.date())
        msg = result["notification"]
        self.assertIsNone(msg["recipient"])
        self.assertFalse(msg["send_allowed"])
        self.assertIn("veiligheidscontrole", msg["body"])
        self.assertNotIn(CUSTOMER, json.dumps(result))
        self.assertFalse(result["live_read_allowed"])
        self.assertEqual(result["alert_delivery"], "NOT_RUN")
        self.assertIsNone(handoff.prepare_notice(notice([]), expected_slot=NOW.date())["notification"])

    def test_notice_tampering_and_arbitrary_content_rejected(self):
        for changes in ({"issues": ["private customer name"]},
                        {"issues": ["CURRENT_SLOT_MISSING", "CURRENT_SLOT_MISSING"]},
                        {"attention_required": False},
                        {"slot_utc": "2026-11-01"},
                        {"alert_delivery": "SENT"},
                        {"recipient": "other@example.com"}):
            with self.subTest(changes=changes):
                n = notice(["CURRENT_SLOT_MISSING"])
                n.update(changes)
                n["notice_sha256"] = sha({k: v for k, v in n.items() if k != "notice_sha256"})
                with self.assertRaises(Blocked):
                    handoff.prepare_notice(n, expected_slot=NOW.date())
        n = notice(["CURRENT_SLOT_MISSING"])
        n["notice_sha256"] = "0" * 64
        with self.assertRaises(Blocked):
            handoff.prepare_notice(n, expected_slot=NOW.date())


def notice(issues):
    result = {"schema_version": 1, "slot_utc": NOW.date().isoformat(),
              "issues": issues, "attention_required": bool(issues),
              "receipt_authority": "LOCAL_UNAUTHENTICATED",
              "provider_access": "NOT_RUN", "scheduler": "NOT_VERIFIED",
              "alert_delivery": "NOT_RUN", "live_read_allowed": False,
              "live_write_allowed": False, "production_release": "BLOCKED"}
    return {**result, "notice_sha256": sha(result)}


class InboxHandoffTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing synthetic profile and private directory fixture.
        self.fixture = daily_tests.DailyJobTests("test_real_inbox_to_review_and_notice_no_provider")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.source = self.fixture.root / "source.json"
        self.source.write_bytes(canonical(bundle()))

    def test_prepare_then_daily_review_and_notice(self):
        fx = self.fixture
        result = handoff.prepare_inbox(fx.config, "example", self.source, fx.inbox)
        self.assertEqual(result["reports"], 4)
        self.assertEqual(result["collection"], "RECORDED_FILES_ONLY")
        self.assertEqual(len(list(fx.inbox.iterdir())), 5)
        self.assertEqual(daily.run(*fx.args)["campaigns"], 2)
        observed = daily.observe(*fx.args)
        prepared = handoff.prepare_notice({k: v for k, v in observed.items() if k != "status"},
                                          expected_slot=NOW.date())
        self.assertFalse(prepared["notification"]["send_allowed"])
        with self.assertRaisesRegex(Blocked, "EMPTY_INBOX"):
            handoff.prepare_inbox(fx.config, "example", self.source, fx.inbox)

    def test_bad_input_writes_nothing(self):
        data = bundle()
        data["captures"]["settings"]["pages"][0]["request_sha256"] = "0" * 64
        self.source.write_bytes(canonical(data))
        with self.assertRaises(Blocked):
            handoff.prepare_inbox(self.fixture.config, "example", self.source, self.fixture.inbox)
        self.assertEqual(list(self.fixture.inbox.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
