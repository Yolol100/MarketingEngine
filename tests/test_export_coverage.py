import unittest
from datetime import date, timedelta
from marketing_engine.core import Blocked, OPERATIONS
from marketing_engine.export_coverage import CATALOG, CHECKLIST, EXTENSIONS, coverage, windows

class ExportCoverageTests(unittest.TestCase):
    def test_checklist_coverage_and_no_duplicate_ids(self):
        r=coverage("2025-07-28","2026-11-27")
        ids=[x["id"] for x in r["items"]]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(r["summary"]["checklist"],47)
        self.assertEqual(r["summary"]["requirements"],len(CATALOG))
        self.assertEqual(r["summary"]["partial_builders"]+r["summary"]["extended_plan_only"]+r["summary"]["collection_implemented_runtime_blocked"]+r["summary"]["manual_export_review_requirements"]+r["summary"]["offline_evidence_review_requirements"]+r["summary"]["local_evidence_tool_requirements"]+r["summary"]["local_inventory_only"]+r["summary"]["missing"]+r["summary"]["additional_partial_requirements"]+r["summary"]["additional_route_requirements"],len(ids))
    def test_dates_split_contiguously(self):
        self.assertEqual(windows("2025-07-28","2026-11-27"),[
            {"start":"2025-07-28","end":"2026-07-28"},
            {"start":"2026-07-29","end":"2026-11-27"}])
    def test_single_day(self):
        self.assertEqual(windows("2026-11-27","2026-11-27"),[{"start":"2026-11-27","end":"2026-11-27"}])
    def test_bad_dates(self):
        for a,b in [("2026-12-01","2026-11-01"),("20261101","2026-11-27"),("2026-02-30","2026-03-01"),("2000-01-01","2026-01-01"),("2026-01-01","2099-01-01"),(None,"2026-01-01")]:
            with self.subTest(a=a,b=b),self.assertRaises(Blocked):
                windows(a,b)
    def test_snapshot_and_forecast_not_historical(self):
        for item in coverage("2025-07-28","2026-11-27")["items"]:
            self.assertEqual(bool(item["date_windows"]),item["kind"]=="period")
    def test_no_live_or_artifact_claims(self):
        r=coverage("2025-07-28","2026-11-27")
        self.assertFalse(r["live_read_allowed"])
        self.assertFalse(r["live_write_allowed"])
        self.assertEqual(r["summary"]["verified_exports"],0)
        for item in r["items"]:
            self.assertEqual(item["provider_status"],"NOT_RUN")
            self.assertEqual(item["artifact_status"],"UNVERIFIED")
            if item["builder"]:
                self.assertIn(item["builder"],OPERATIONS)
    def test_manual_reports_not_claimed_as_api(self):
        items={x["id"]:x for x in coverage("2025-07-28","2026-11-27")["items"]}
        for k in ("gsc.latest_links","gsc.index_reasons","ads.auction_insights"):
            self.assertEqual(items[k]["route_candidate"],"UI_REQUIRED")
        self.assertEqual(items["ads.editor_aea"]["route_candidate"],"EDITOR")
        self.assertEqual(items["gtm.workspace_export"]["route_candidate"],"API_PARTIAL_UI")


    def test_new_plans_not_full_implementation(self):
        r=coverage("2025-07-28","2026-11-27")
        items={x["id"]:x for x in r["items"]}
        self.assertEqual(items["ga4.events_report"]["implementation"],"COLLECTION_IMPLEMENTED_RUNTIME_BLOCKED")
        self.assertEqual(items["ga4.events_report"]["collection_command"],"read-report")
        self.assertEqual(len(items["gsc.performance"]["extended_planners"]),7)
        self.assertEqual(items["ads.keyword_history"]["date_windows"],[])
        self.assertEqual(r["summary"]["verified_exports"],0)

    def test_scope_and_coverage_boundaries(self):
        r=coverage("2025-07-28","2026-11-27")
        by_id={x["id"]:x for x in r["items"]}
        self.assertEqual({x["id"] for x in r["items"] if x["scope"]=="checklist"},{x[0] for x in CHECKLIST})
        self.assertEqual({x["id"] for x in r["items"] if x["scope"]=="extension"},{x[0] for x in EXTENSIONS})
        self.assertEqual(by_id["ads.change_history"]["date_windows"],[])
        self.assertTrue(by_id["gsc.performance"]["existing_builder_present"])
        self.assertEqual(r["summary"]["existing_builder_references"],sum(x["existing_builder_present"] for x in r["items"]))
        end=date(2026,1,1)
        self.assertEqual(len(windows((end-timedelta(days=1829)).isoformat(),end.isoformat())),5)
        with self.assertRaises(Blocked):
            windows((end-timedelta(days=1830)).isoformat(),end.isoformat())
    def test_snapshot_and_recorded_assembly_are_not_live(self):
        r=coverage("2025-07-28","2026-11-27")
        items={x["id"]:x for x in r["items"]}
        self.assertEqual(len(items["ads.assets"]["extended_planners"]),3)
        self.assertEqual(len(items["ads.negative_lists"]["extended_planners"]),3)
        self.assertEqual(items["ga4.attribution"]["extended_planners"],["ga4.attribution"])
        self.assertEqual(items["ga4.events_report"]["offline_recorded_page_assemblers"],["ga4.events_report"])
        self.assertEqual(len(items["gsc.performance"]["offline_recorded_page_assemblers"]),7)
        self.assertEqual(r["summary"]["verified_exports"],0)
