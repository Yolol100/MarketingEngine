"""Fixed-file Ads inbox, daily review, and local notice integration."""
import copy
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from marketing_engine import ads_daily_job as job, ads_optimization_pipeline as pipe
from marketing_engine import provider_validation, transport
from marketing_engine.core import Blocked, canonical, sha, CANCEL
from test_ads_optimization_pipeline import bundle, NOW, CFG, CUSTOMER, response


class DailyJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "clients.json"
        self.config.write_bytes(canonical(CFG))
        (self.root / CANCEL).write_text("OFFLINE_TEST", encoding="ascii")
        self.inbox, self.reviews, self.outbox = [
            self.root / name for name in ("inbox", "reviews", "outbox")]
        for directory in (self.inbox, self.reviews, self.outbox):
            directory.mkdir(mode=0o700)
        self.args = (self.config, "example", self.inbox, self.reviews, self.outbox)
        self.clock = patch.object(pipe, "utc_now", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def prepare(self, data=None):
        data = bundle() if data is None else data
        manifest = {k: v for k, v in data.items() if k != "captures"}
        manifest.update(client="example", config_sha256=sha(CFG),
                        slot_utc=NOW.date().isoformat(), capture_sha256={})
        for name, capture in data["captures"].items():
            raw = canonical(capture)
            (self.inbox / (name + ".json")).write_bytes(raw)
            manifest["capture_sha256"][name] = hashlib.sha256(raw).hexdigest()
        (self.inbox / "manifest.json").write_bytes(canonical(manifest))
        return manifest

    def change_manifest(self, **updates):
        path = self.inbox / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest.update(updates)
        path.write_bytes(canonical(manifest))

    def test_fixed_collection_plan_matches_existing_capture_digests(self):
        data = bundle()
        result = job.collection_plan(CFG, "example", data["current_period"],
                                     data["previous_period"])
        self.assertEqual(len(result["reports"]), 4)
        self.assertEqual({r["filename"] for r in result["reports"]},
                         {name + ".json" for name in pipe.SOURCES})
        for row in result["reports"]:
            name = row["filename"].removesuffix(".json")
            self.assertEqual(row["plan_sha256"], data["captures"][name]["plan_sha256"])
        self.assertEqual(result["provider_access"], "NOT_RUN")
        self.assertFalse(result["live_read_allowed"])
        self.assertFalse(result["live_write_allowed"])
        self.assertNotIn(CUSTOMER, json.dumps(result))
        with self.assertRaisesRegex(Blocked, "PERIOD_ALIGNMENT"):
            job.collection_plan(CFG, "example", data["previous_period"],
                                data["current_period"])

    def test_real_inbox_to_review_and_notice_no_provider(self):
        self.prepare()
        with patch.object(transport, "_http_json") as network, \
             patch.object(transport, "get_credential") as creds:
            result = job.run(*self.args)
            notice = job.observe(*self.args)
            network.assert_not_called()
            creds.assert_not_called()
        self.assertEqual(result["collection"], "RECORDED_FILES_ONLY")
        self.assertEqual(result["campaigns"], 2)
        self.assertEqual(result["findings"], 8)
        self.assertEqual(result["alert_delivery"], "NOT_RUN")
        self.assertEqual(notice["issues"], ["PREVIOUS_SLOT_MISSING",
                                          "CURRENT_REVIEW_REQUIRED"])
        self.assertTrue(notice["attention_required"])
        self.assertFalse(notice["live_write_allowed"])
        self.assertEqual(notice["scheduler"], "NOT_VERIFIED")
        self.assertEqual(notice["alert_delivery"], "NOT_RUN")
        for raw in (CUSTOMER, "example", str(self.root)):
            self.assertNotIn(raw, json.dumps(notice))
        self.assertEqual(len(list(self.reviews.glob("review-*.json"))), 1)
        self.assertEqual(len(list(self.outbox.glob("notice-*.json"))), 1)
        self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
        self.assertFalse(provider_validation.VALIDATION_TRANSPORT_RELEASED)

    def test_missing_input_or_invalid_manifest_is_blocked(self):
        for edits in ({"client": "other"}, {"slot_utc": "2026-11-30"},
                      {"config_sha256": "f" * 64}, {"schema_version": True},
                      {"capture_sha256": {}}, {"unexpected": "x"}):
            with self.subTest(edits=edits):
                self.prepare()
                self.change_manifest(**edits)
                with self.assertRaises(Blocked):
                    job.run(*self.args)
        self.prepare()
        (self.inbox / "current.json").unlink()
        with self.assertRaises((Blocked, OSError)):
            job.run(*self.args)
        self.assertEqual(list(self.reviews.iterdir()), [])

    def test_capture_tamper_rejected_and_exact_decimal_preserved(self):
        self.prepare()
        p = self.inbox / "current.json"
        raw = p.read_bytes()
        p.write_bytes(raw + b" ")
        with self.assertRaisesRegex(Blocked, "CAPTURE_DIGEST"):
            job.run(*self.args)
        # A recorded JSON numeric value is preserved exactly in assembled
        # bytes rather than round-tripped through float serialization.
        decimal = raw.replace(b'"conversions":"2.5"', b'"conversions":2.5000015')
        self.assertNotEqual(raw, decimal)
        p.write_bytes(decimal)
        manifest = json.loads((self.inbox / "manifest.json").read_bytes())
        manifest["capture_sha256"]["current"] = hashlib.sha256(decimal).hexdigest()
        self.change_manifest(capture_sha256=manifest["capture_sha256"])
        combined, _ = job.assemble_inbox(CFG, "example", self.inbox, NOW.date())
        self.assertIn(b'"conversions":2.5000015', combined)
        self.assertEqual(job.run(*self.args)["campaigns"], 2)

    def test_duplicate_runs_and_notices_never_replace_files(self):
        self.prepare()
        job.run(*self.args)
        job.observe(*self.args)
        review = next(self.reviews.iterdir())
        notice = next(self.outbox.iterdir())
        original = (review.read_bytes(), notice.read_bytes())
        for action in (job.run, job.observe):
            with self.assertRaisesRegex(Blocked, "REPORT_OUTPUT_EXISTS"):
                action(*self.args)
        self.assertEqual(original, (review.read_bytes(), notice.read_bytes()))

    def test_watchdog_and_configuration_drift_block_review(self):
        self.prepare()
        (self.root / CANCEL).unlink()
        with self.assertRaisesRegex(Blocked, "WATCHDOG_ATTENTION"):
            job.run(*self.args)
        self.assertEqual(list(self.reviews.iterdir()), [])
        notice = job.observe(*self.args)
        self.assertIn("WATCHDOG_ATTENTION", notice["issues"])
        self.assertIn("CURRENT_SLOT_MISSING", notice["issues"])
        (self.root / CANCEL).write_text("OFFLINE_TEST", encoding="ascii")
        with patch.object(job, "config_snapshot", side_effect=[
                (self.config, CFG), (self.config, dict(CFG, schema_version=2))]):
            with self.assertRaisesRegex(Blocked, "CONTEXT_CHANGED"):
                job.run(*self.args)
        self.assertEqual(list(self.reviews.iterdir()), [])

    def test_corrupt_receipt_and_directory_overlap_are_attention(self):
        self.prepare()
        job.run(*self.args)
        next(self.reviews.iterdir()).write_bytes(b"{}")
        notice = job.observe(*self.args)
        self.assertIn("REVIEW_RECEIPT_UNAVAILABLE", notice["issues"])
        with self.assertRaisesRegex(Blocked, "DIRECTORY_OVERLAP"):
            job.contexts(self.inbox, self.reviews, self.reviews)
        child = self.inbox / "nested"
        child.mkdir(mode=0o700)
        with self.assertRaisesRegex(Blocked, "DIRECTORY_OVERLAP"):
            job.contexts(self.inbox, child, self.outbox)

    def test_cli_missing_review_is_nonzero_and_redacted(self):
        args = ["observe", "--config", str(self.config), "--client", "example",
                "--inbox", str(self.inbox), "--reviews", str(self.reviews),
                "--outbox", str(self.outbox)]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(job.main(args), 2)
        notice = json.loads(out.getvalue())
        self.assertEqual(notice["status"], "OFFLINE_LOCAL_NOTICE_RECORDED")
        self.assertTrue(notice["attention_required"])
        with patch.object(job, "observe", side_effect=Blocked("private path")), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(job.main(args), 2)
        self.assertNotIn("private path", out.getvalue())


if __name__ == "__main__":
    unittest.main()
