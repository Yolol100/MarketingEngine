"""Offline contract tests: no Google calls, credentials or release approval."""
import contextlib
import copy
import io
import json
import unittest
from unittest.mock import patch

from scripts import marketing_master_status as status


class MarketingMethodMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.master, cls.blob = status.load_json(status.REGISTER)
        cls.matrix, _ = status.load_json(status.MATRIX)

    def test_actual_matrix_and_source_pin(self):
        self.assertTrue(status.validate(self.master, self.matrix, self.blob))
        self.assertEqual(len(self.matrix["requirements"]), 269)
        self.assertEqual(len(self.matrix["routes"]), 110)
        self.assertEqual(sum(len(row["route_ids"]) for row in self.matrix["requirements"]), 423)
        self.assertEqual(len(status.worklist(self.matrix)), 324)

    def test_missing_duplicate_and_unknown_links_fail(self):
        edits = [
            lambda m: m["requirements"].pop(),
            lambda m: m["requirements"].append(copy.deepcopy(m["requirements"][0])),
            lambda m: m["requirements"][0].update(route_ids=[]),
            lambda m: m["requirements"][0].update(route_ids=["unknown"]),
            lambda m: m["requirements"][0].update(route_ids=["local.controls", "local.controls"]),
            lambda m: m["routes"].update(unused=copy.deepcopy(m["routes"]["local.controls"])),
        ]
        for edit in edits:
            with self.subTest(edit=edits.index(edit)):
                matrix = copy.deepcopy(self.matrix)
                edit(matrix)
                with self.assertRaises(ValueError):
                    status.validate(self.master, matrix, self.blob)

    def test_drift_and_false_release_declarations_fail(self):
        edits = [
            lambda m: m.update(master_register_blob="0" * 40),
            lambda m: m["policy"].update(live_write_allowed=True),
            lambda m: m["policy"].update(unknown_or_paid_cost="ALLOW"),
            lambda m: m["policy"].update(method_level_complete=True),
            lambda m: m["requirements"][0].update(provider_acceptance="PASS"),
            lambda m: m["requirements"][0].update(method_level_complete=True),
            lambda m: m["routes"]["ads.enable"].update(release_state="RELEASED"),
            lambda m: m["routes"]["ads.enable"].update(approval_class="AUTHORIZED_SCOPE_NO_EXTERNAL_WRITE"),
            lambda m: m["routes"]["ga4.report"].update(required_scopes=["*"]),
            lambda m: m["routes"]["gtm.publish"].update(positive_test=""),
            lambda m: m["routes"]["ga4.report"].update(checked_on=None),
        ]
        for edit in edits:
            with self.subTest(edit=edits.index(edit)):
                matrix = copy.deepcopy(self.matrix)
                edit(matrix)
                with self.assertRaises(ValueError):
                    status.validate(self.master, matrix, self.blob)

    def test_worklist_is_unique_and_fail_closed(self):
        tasks = status.worklist(self.matrix)
        self.assertEqual(len(tasks), len({task["task_id"] for task in tasks}))
        covered = {ident for task in tasks for ident in task["requirement_ids"]}
        self.assertEqual(covered, {row["requirement_id"] for row in self.matrix["requirements"]})
        for task in tasks:
            self.assertEqual(task["release_state"], "BLOCKED")
            self.assertEqual(task["provider_acceptance"], "NOT_RUN")
            for key in ("exact_method_verified", "exact_scope_verified",
                        "actual_access_verified", "cost_verified"):
                self.assertIs(task[key], False)
        self.assertIn("accounts.containers.workspaces.tags.delete",
                      {t["method_candidate"] for t in tasks})
        self.assertEqual(status.candidate_risk("write", "accounts.containers.workspaces.tags.delete"),
                         "DESTRUCTIVE_REVIEW")
        self.assertEqual(status.candidate_risk("publish", "CampaignService.MutateCampaigns (update status ENABLED)"),
                         "PUBLICATION_REVIEW")
        self.assertEqual(status.candidate_risk("delete", "videos.delete"), "DESTRUCTIVE_REVIEW")

    def test_summary_does_not_claim_live_acceptance(self):
        result = status.summary(self.master, self.matrix)
        self.assertEqual(result["legacy_offline_coverage"]["requirements"], 129)
        self.assertEqual(result["mapped_requirement_groups"], 269)
        self.assertEqual(result["method_or_workflow_candidates"], 324)
        self.assertEqual(result["individually_verified_methods"], 0)
        self.assertEqual(result["live_accepted_requirements"], 0)
        self.assertFalse(result["live_write_allowed"])

    def test_cli_target_and_unknown_requirement(self):
        for args, expected in [
            (["--requirement", "master.ads.activation"], 0),
            (["--requirement", "not-a-requirement"], 2),
        ]:
            with self.subTest(args=args), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(status.main(args), expected)
                result = json.loads(output.getvalue())
                self.assertIs(result["live_read_allowed"], False)
                self.assertIs(result["live_write_allowed"], False)
                if expected == 0:
                    self.assertIn("ads.enable", result["routes"])
                    self.assertIn("ads.pause", result["routes"])
                    self.assertIn("ads.remove", result["routes"])

    def test_invalid_nested_matrix_is_redacted(self):
        for invalid_policy in (None, [], "PRIVATE_INPUT"):
            matrix = copy.deepcopy(self.matrix)
            matrix["policy"] = invalid_policy
            with self.subTest(policy=type(invalid_policy).__name__), \
                 patch.object(status, "load_json", side_effect=[(self.master, self.blob), (matrix, "unused")]), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(status.main(["--summary"]), 2)
                result = json.loads(output.getvalue())
                self.assertEqual(result["status"], "BLOCKED_INVALID_OR_UNAVAILABLE_MATRIX")
                self.assertFalse(result["live_read_allowed"])
                self.assertNotIn("PRIVATE_INPUT", output.getvalue())

    def test_boolean_schema_version_is_invalid(self):
        matrix = copy.deepcopy(self.matrix)
        matrix["schema_version"] = True
        with self.assertRaisesRegex(ValueError, "SCHEMA_VERSION"):
            status.validate(self.master, matrix, self.blob)

    def test_json_duplicate_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE_JSON_KEY"):
            json.loads('{"a": 1, "a": 2}', object_pairs_hook=status.unique_object)


if __name__ == "__main__":
    unittest.main()
