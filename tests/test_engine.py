from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from marketing_engine.core import Blocked, OPERATIONS, build_plan, load_config, private_path, ROOT
from marketing_engine.transport import execute, summarize, fetch, NoRedirect

EXAMPLE = {"schema_version": 1, "live_reads_enabled": False, "clients": {
    "example": {"ads_customer_id": "0000000000", "ga4_property_id": "0",
                "gtm_container_path": "accounts/0/containers/0", "gsc_property": "sc-domain:example.com",
                "public_origin": "https://example.com"}}}
START, END = "2026-01-01", "2026-01-31"


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "clients.json"
        self.cfg = json.loads(json.dumps(EXAMPLE))
        self.save()

    def tearDown(self):
        self.tmp.cleanup()

    def save(self):
        self.path.write_text(json.dumps(self.cfg), encoding="utf-8")

    def plan(self, op="ads.summary", **kwargs):
        return build_plan(self.cfg, "example", op, START if OPERATIONS[op][2] else None,
                          END if OPERATIONS[op][2] else None, **kwargs)

    def test_all_fixed_plans(self):
        for op in OPERATIONS:
            p = self.plan(op)
            self.assertEqual(p.operation, op)
            self.assertEqual(len(p.digest), 64)
            self.assertNotIn(p.target, json.dumps(p.preview()) if p.target != "0" else "{}")
            self.assertFalse(p.preview()["live_write_allowed"])

    def test_hash_changes_on_dates(self):
        a = self.plan()
        b = build_plan(self.cfg, "example", "ads.summary", START, "2026-02-01")
        self.assertNotEqual(a.digest, b.digest)

    def test_unsupported_operation(self):
        with self.assertRaisesRegex(Blocked, "UNSUPPORTED_OPERATION"):
            build_plan(self.cfg, "example", "ads.mutate", START, END)

    def test_unknown_client(self):
        with self.assertRaisesRegex(Blocked, "UNKNOWN_CLIENT"):
            build_plan(self.cfg, "other", "ads.summary", START, END)

    def test_bad_dates(self):
        for a,b in [("2026-02-01",START), ("' OR 1=1", END), (None,END), ("20240101", END)]:
            with self.assertRaises(Blocked):
                build_plan(self.cfg, "example", "ads.summary", a,b)

    def test_missing_target(self):
        del self.cfg["clients"]["example"]["ads_customer_id"]
        with self.assertRaisesRegex(Blocked, "TARGET_NOT_CONFIGURED"):
            self.plan()

    def test_private_config_not_repo(self):
        with self.assertRaisesRegex(Blocked, "PRIVATE_PATH_IN_CHECKOUT"):
            private_path(ROOT / "contracts" / "example-config.json")

    def test_duplicate_keys(self):
        self.path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaisesRegex(Blocked, "DUPLICATE_JSON_KEY"):
            load_config(self.path)

    def test_reject_secrets_unknown_fields(self):
        self.cfg["clients"]["example"]["token"] = "not-a-real-token"
        self.save()
        with self.assertRaisesRegex(Blocked, "INVALID_CLIENT_MAPPING"):
            load_config(self.path)

    def test_reject_string_boolean(self):
        self.cfg["live_reads_enabled"] = "true"
        self.save()
        with self.assertRaisesRegex(Blocked, "INVALID_CONFIG_SCHEMA"):
            load_config(self.path)

    def test_reject_unsafe_targets(self):
        for url in ["https://127.0.0.1", "https://example.com@evil.com", "https://example.com?x=y",
                    "https://example.com:443", "https://foo.internal", "http://example.com"]:
            self.cfg["clients"]["example"]["public_origin"] = url
            self.save()
            with self.assertRaises(Blocked):
                load_config(self.path)

    def test_disabled_no_network(self):
        creds, transport = Mock(), Mock()
        with self.assertRaisesRegex(Blocked, "LIVE_READS_DISABLED"):
            execute(self.path, "example", "ads.summary", START, END, self.plan().digest,
                    credentials=creds, transport=transport)
        creds.assert_not_called()
        transport.assert_not_called()

    def test_wrong_hash_no_network(self):
        self.cfg["live_reads_enabled"] = True
        self.save()
        creds, transport = Mock(), Mock()
        with self.assertRaisesRegex(Blocked, "PLAN_MISMATCH"):
            execute(self.path, "example", "ads.summary", START, END, "wrong", credentials=creds, transport=transport)
        creds.assert_not_called()
        transport.assert_not_called()

    def test_stop_no_network(self):
        self.cfg["live_reads_enabled"] = True
        self.save()
        (self.path.parent / "STOP_ALL_READS.flag").touch()
        creds, transport = Mock(), Mock()
        with self.assertRaisesRegex(Blocked, "READS_STOPPED"):
            execute(self.path, "example", "ads.summary", START, END, self.plan().digest,
                    credentials=creds, transport=transport)
        creds.assert_not_called()
        transport.assert_not_called()

    def test_mock_read_and_sanitized_journal(self):
        self.cfg["live_reads_enabled"] = True
        self.save()
        p = self.plan("gsc.summary")
        credentials = Mock(return_value="synthetic-not-a-token")
        response = {"rows":[{"clicks": 3,"impressions":30,"ctr":0.1,"position":4.0,"private":"ignore"}]}
        transport = Mock(return_value=response)
        result = execute(self.path, "example", p.operation, START, END, p.digest,
                         credentials=credentials, transport=transport)
        self.assertEqual(result["summary"]["clicks"], 3)
        self.assertNotIn("private", json.dumps(result))
        with closing(sqlite3.connect(self.path.parent / "audit.sqlite3")) as con:
            events = con.execute("SELECT status FROM events ORDER BY id").fetchall()
        self.assertEqual(events, [("READ_STARTED",), ("READ_RETURNED",)])

    def test_ads_target_mismatch(self):
        with self.assertRaisesRegex(Blocked, "TARGET_MISMATCH"):
            summarize(self.plan(), {"results":[{"customer":{"id":"1234567890","currencyCode":"EUR"}}]})

    def test_ads_aggregate(self):
        out = summarize(self.plan(), {"results":[{"customer":{"id":"0000000000","currencyCode":"EUR"},
                    "metrics":{"clicks":"3","costMicros":"1230000","impressions":"15","conversions":1.5}}]})
        self.assertEqual(out["cost_micros"], 1230000)
        self.assertNotIn("customer", out)

    def test_ga4_metrics(self):
        out = summarize(self.plan("ga4.summary"), {"metricHeaders":[{"name":n} for n in ("sessions","activeUsers","keyEvents")],
                        "rows":[{"metricValues":[{"value":"5"},{"value":"4"},{"value":"2"}]}],"rowCount":1})
        self.assertEqual(out["sessions"],5)

    def test_ga4_partial_stream_list(self):
        out = summarize(self.plan("ga4.streams"), {"dataStreams":[{"name":"properties/0/dataStreams/1"}],"nextPageToken":"private"})
        self.assertEqual(out, {"data_status":"PARTIAL_PAGE","count":1})

    def test_gtm_target_check(self):
        with self.assertRaisesRegex(Blocked, "TARGET_MISMATCH"):
            summarize(self.plan("gtm.workspaces"), {"workspace":[{"path":"accounts/1/containers/1/workspaces/2"}]})

    def test_gsc_empty_not_zero(self):
        self.assertEqual(summarize(self.plan("gsc.summary"), {}), {"data_status":"UNCONFIRMED_EMPTY_RESPONSE"})
        self.assertEqual(summarize(self.plan("gsc.summary"), {"rows":[]}), {"data_status":"NO_GSC_DATA"})

    def test_psi_lab_only(self):
        data={"lighthouseResult":{"requestedUrl":"https://example.com/","finalUrl":"https://example.com/","categories":{"performance":{"score":0.9}}}}
        self.assertEqual(summarize(self.plan("pagespeed.mobile"),data)["measurement"], "LAB_ONLY")

    def test_crux_missing_metrics_partial(self):
        data={"record":{"key":{"origin":"https://example.com","formFactor":"PHONE"},"metrics":{}}}
        self.assertEqual(summarize(self.plan("crux.mobile"),data)["data_status"],"PARTIAL_FIELD_DATA")

    def test_redirect_blocked(self):
        with self.assertRaisesRegex(Blocked, "REDIRECT_BLOCKED"):
            NoRedirect().redirect_request(None,None,302,None,None,"https://other.example")

    def test_no_arbitrary_host(self):
        from dataclasses import replace
        p=replace(self.plan(),url="https://evil.example/")
        with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"):
            fetch(p,"synthetic-not-a-token")


if __name__ == "__main__":
    unittest.main()
