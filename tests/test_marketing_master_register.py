"""Offline consistency tests for the versioned master requirements register.

These tests do not verify API availability, permissions, cost, or live acceptance.
"""
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from marketing_engine.export_coverage import CATALOG


REGISTER = Path(__file__).resolve().parents[1] / "contracts" / "marketing-master-register.v1.json"
GATES = {
    "read": "AUTHORIZED_READ_AND_PROVIDER_RECONCILIATION",
    "draft": "OFFLINE_ONLY_NO_PROVIDER_MUTATION",
    "validate": "EXACT_AUTHORIZED_VALIDATION_ONLY",
    "write": "EXACT_OWNER_APPROVAL_TEST_READBACK",
    "publish": "SEPARATE_PUBLICATION_APPROVAL_QA",
    "delete": "EXACT_DESTRUCTIVE_APPROVAL_IMPACT_CHECK",
    "admin": "SEPARATE_ADMIN_APPROVAL_NO_SELF_ESCALATION",
    "manual": "OWNER_UI_OR_OFFICIAL_EXPORT_ONLY",
    "optional": "DISABLED_UNTIL_COST_AND_POLICY_APPROVED",
    "control": "CONTROL_EVIDENCE_REQUIRED",
}
DOMAINS = {
    "platform", "execution", "ads", "ga4", "gtm", "gsc", "gbp",
    "merchant", "datamanager", "youtube", "workspace", "research", "cloud",
}
OWNERS = {"webactueel-workflow", "google-ads-operator", "seo"}


class MasterRegisterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.register = json.loads(REGISTER.read_text(encoding="utf-8"))

    def test_preserve_exact_legacy_catalog(self):
        r = self.register
        actual = {row["id"]: (row["route"], row["builder"], row["data_kind"])
                  for row in r["legacy_requirements"]}
        expected = {identifier: (route, builder or None, data_kind)
                    for identifier, route, builder, data_kind in CATALOG}
        self.assertEqual(len(CATALOG), 129)
        self.assertEqual(len(r["legacy_requirements"]), 129)
        self.assertEqual(len(expected), len(CATALOG))
        self.assertEqual(actual, expected)
        self.assertEqual(r["baseline"]["legacy_count"], 129)

    def test_unique_complete_candidate_requirements(self):
        r = self.register
        rows = r["new_requirements"]
        ids = [row["id"] for row in r["legacy_requirements"] + rows]
        self.assertEqual(len(rows), 140)
        self.assertEqual(len(ids), 269)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual({row["domain"] for row in rows}, DOMAINS)
        for row in rows:
            with self.subTest(requirement=row["id"]):
                self.assertRegex(row["id"], r"^master\.[a-z0-9_]+\.[a-z0-9_]+$")
                self.assertEqual(row["id"].split(".")[1], row["domain"])
                self.assertIn(row["owner"], OWNERS)
                self.assertIn(row["phase"], range(1, 7))
                for key in ("title", "acceptance", "cost_policy"):
                    self.assertTrue(isinstance(row[key], str) and row[key].strip())
                url = urlsplit(row["reference_url"])
                self.assertEqual(url.scheme, "https")
                self.assertEqual(url.hostname, "developers.google.com")
                self.assertEqual(row["gate"], GATES[row["kind"]])
                self.assertEqual(row["method_mapping"], "REQUIRED_BEFORE_IMPLEMENTATION")
                self.assertEqual(row["implementation"], "NOT_ASSESSED")
                self.assertEqual(row["live_acceptance"], "NOT_RUN")

    def test_cost_and_release_are_fail_closed_declarations(self):
        r = self.register
        p = r["policy"]
        self.assertEqual(r["schema_version"], 1)
        self.assertEqual(p["controller"], "webactueel-workflow")
        self.assertEqual(p["additional_recurring_cost_target_eur"], 0)
        self.assertEqual(p["paid_unknown_cost_default"], "BLOCK")
        self.assertIs(p["live_reads_allowed"], False)
        self.assertIs(p["live_writes_allowed"], False)
        self.assertEqual(p["production_release"], "BLOCKED")
        self.assertIs(p["provider_terms_override"], True)
        self.assertIs(p["require_exact_method_matrix"], True)
        self.assertIs(p["no_live_acceptance_from_offline_tests"], True)
        self.assertEqual(p["unmapped_method_status"], "BLOCKED_UNTIL_VERIFIED")
        self.assertTrue({"required_scopes", "account_role", "official_reference",
                         "quota", "cost_class", "positive_test", "negative_test",
                         "provider_acceptance", "release_state"}
                        <= set(p["method_matrix_fields"]))


if __name__ == "__main__":
    unittest.main()
