"""JSON-only CLI; fixed commands, no write path."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
from .core import Blocked, OPERATIONS, build_plan, load_config
from .transport import execute
from .readiness import doctor
from .measurement import load_trace, review
from .browser_fixture import run_fixture
from .inventory import audit_plan
from .preflight import AUTH, auth_plan
from .controller import fingerprint, from_files
from . import __version__
from .export_coverage import coverage, google_checklist
from .report_plans import REPORTS, report_preview
from .local_exports import inventory_directory
from .export_check import check_export
from .report_pages import REPORTS_WITH_PAGES, export_recorded_report
from .report_collect import COLLECTABLE, OPTIONAL_REPORTS, execute_report, export_optional_capture
from .ads_report_plans import ADS_REPORTS
from .ads_pages import export_ads_capture
from .targeted_plans import TARGETED_REPORTS, targeted_from_file
from .targeted_review import review_from_file
from .planning import OPERATIONS as PLANNING_OPERATIONS, preview_from_file
from .gtm_compare import compare
from .parameter_collect import OPERATIONS as PARAMETERIZED_OPERATIONS, execute as execute_parameterized, export_recorded_planning
from .manual_export import OPERATIONS as MANUAL_OPERATIONS, preview as manual_preview, review as review_manual
from .evidence_review import OPERATIONS as EVIDENCE_OPERATIONS, review as review_evidence
from .local_validation import compare_csv, runtime_health
from .watchdog import check as watchdog_check
from . import monitoring
from . import final_routes as final
from . import provider_validation as validation
from . import candidate_handoff as handoff
from . import zero_cost_additions as zero_cost


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise Blocked("INVALID_ARGUMENTS")


def config_args(commands, name, *, client=False):
    p = commands.add_parser(name)
    p.add_argument("--config", required=True)
    if client:
        p.add_argument("--client", required=True)
    return p


def report_args(commands, name, operations, *, dates=True, required_dates=False):
    p = config_args(commands, name, client=True)
    p.add_argument("--operation", required=True, choices=sorted(operations))
    if dates:
        p.add_argument("--start", required=required_dates)
        p.add_argument("--end", required=required_dates)
    return p


def build_parser():
    parser = JsonArgumentParser(prog="me-cli", description="MarketingEngine: use start for the compact offline overview.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    commands.add_parser("doctor")
    zero_cost.add_arguments(commands.add_parser("zero-cost", help="Compact offline zero-cost overview and URL tools"))
    p = report_args(commands, "planning-preview", PLANNING_OPERATIONS, dates=False)
    p.add_argument("--parameters", required=True)
    p = report_args(commands, "read-parameterized", PARAMETERIZED_OPERATIONS)
    p.add_argument("--parameters", required=True)
    p.add_argument("--confirm-plan", required=True)
    p.add_argument("--output")
    p = report_args(commands, "export-recorded-planning", PLANNING_OPERATIONS, dates=False)
    p.add_argument("--capture", required=True)
    p.add_argument("--output")
    p = report_args(commands, "manual-export-plan", MANUAL_OPERATIONS)
    p.add_argument("--selection", required=True)
    p = report_args(commands, "review-manual-export", MANUAL_OPERATIONS, dates=False)
    p.add_argument("--manifest", required=True)
    p.add_argument("--export", required=True)
    p.add_argument("--output")
    p = report_args(commands, "review-local-evidence", EVIDENCE_OPERATIONS, dates=False)
    p.add_argument("--capture", required=True)
    p.add_argument("--output")
    p = report_args(commands, "review-final-evidence", final.EVIDENCE, dates=False)
    p.add_argument("--capture", required=True)
    for cmd in ("review-editor-archive", "looker-link", "prepare-paused-campaign", "cloud-access-plan", "read-cloud-access"):
        p = config_args(commands, cmd, client=True)
        if cmd=="review-editor-archive":
            p.add_argument("--archive",required=True); p.add_argument("--receipt",required=True)
        elif cmd=="looker-link":
            p.add_argument("--account",required=True); p.add_argument("--template",required=True); p.add_argument("--alias",required=True)
        elif cmd=="prepare-paused-campaign":
            p.add_argument("--budget",required=True); p.add_argument("--name",required=True); p.add_argument("--confirm-nonpolitical",action="store_true")
        elif cmd=="read-cloud-access": p.add_argument("--confirm-plan",required=True)
    for cmd in ("prepare-native-handoff", "review-native-handoff"):
        p = report_args(commands, cmd, handoff.NATIVE, dates=False)
        p.add_argument("--parameters", required=True)
        p.add_argument("--archive")
        if cmd == "review-native-handoff":
            p.add_argument("--capture", required=True)
            p.add_argument("--before-backup")
    for cmd in ("prepare-gemini-request", "review-gemini-usage"):
        p = config_args(commands, cmd, client=True)
        p.add_argument("--parameters", required=True)
        if cmd == "review-gemini-usage": p.add_argument("--capture", required=True)
    p = report_args(commands, "prepare-provider-intent", validation.OPERATIONS, dates=False)
    p.add_argument("--parameters", required=True)
    for cmd in ("prepare-provider-validation","validate-provider-request"):
        p=report_args(commands,cmd,validation.OPERATIONS,dates=False)
        p.add_argument("--parameters",required=True)
        if cmd=="validate-provider-request": p.add_argument("--confirm-plan",required=True)
    for cmd in ("datamanager-status-plan","read-datamanager-status"):
        p=report_args(commands,cmd,("datamanager.conversions","datamanager.audiences"),dates=False)
        p.add_argument("--request-id",required=True); p.add_argument("--destination-id",required=True)
        p.add_argument("--record-count",required=True,type=int)
        if cmd=="read-datamanager-status": p.add_argument("--confirm-plan",required=True)
    p = commands.add_parser("compare-csv-roundtrip")
    p.add_argument("--expected",required=True)
    p.add_argument("--observed",required=True)
    p.add_argument("--key",action="append",required=True)
    p.add_argument("--delimiter",choices=(",",";","tab"),default=",")
    for cmd in ("runtime-health", "watchdog-check"):
        config_args(commands, cmd)
    for cmd in ("monitor-sample", "monitor-status"):
        config_args(commands, cmd).add_argument("--monitor-id", required=True)
    p = commands.add_parser("compare-gtm-exports")
    p.add_argument("--left", required=True)
    p.add_argument("--right", required=True)
    p.add_argument("--expected-container", required=True)
    p = report_args(commands, "review-targeted-capture", TARGETED_REPORTS)
    p.add_argument("--capture", required=True)
    p = report_args(commands, "targeted-report-plan", TARGETED_REPORTS)
    p.add_argument("--parameters", required=True)
    report_args(commands, "export-report-plan", REPORTS)
    p = report_args(commands, "read-report", COLLECTABLE)
    p.add_argument("--confirm-plan", required=True)
    p.add_argument("--output")
    for cmd, operations, required_dates in (
        ("export-recorded-optional", OPTIONAL_REPORTS, False),
        ("export-recorded-ads", ADS_REPORTS, False),
        ("export-recorded-report", REPORTS_WITH_PAGES, True),
    ):
        p = report_args(commands, cmd, operations, required_dates=required_dates)
        p.add_argument("--capture", required=True)
        p.add_argument("--output")
    p = commands.add_parser("check-export")
    p.add_argument("--file", required=True)
    p.add_argument("--delimiter", choices=(",",";","tab"), default=",")
    p.add_argument("--verify-zip", action="store_true")
    p = commands.add_parser("inventory-files")
    p.add_argument("--directory", required=True)
    p.add_argument("--recursive", action="store_true")
    p.add_argument("--check-structure", action="store_true")
    p.add_argument("--verify-zip", action="store_true")
    p.add_argument("--delimiter", choices=(",",";","tab"), default=",")
    p = commands.add_parser("export-coverage")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p = commands.add_parser("google-checklist")
    p.add_argument("--summary", action="store_true")
    commands.add_parser("browser-fixture")
    p = config_args(commands, "auth-preflight", client=True)
    p.add_argument("--provider", choices=sorted(AUTH), required=True)
    p.add_argument("--oauth-client")
    p.add_argument("--project")
    for command in ("fingerprint", "controller-plan"):
        p = config_args(commands, command)
        p.add_argument("--manifest", required=True)
        if command == "controller-plan":
            p.add_argument("--request", required=True)
    p = config_args(commands, "audit-plan", client=True)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p = commands.add_parser("review-measurement")
    p.add_argument("--trace", required=True)
    for command in ("plan", "read"):
        p = report_args(commands, command, OPERATIONS)
        if command == "read":
            p.add_argument("--confirm-plan", required=True)
    p = commands.add_parser("start", help="One compact local status and next-step overview")
    p.add_argument("--config", help="Optional private config; otherwise use the standard current Windows profile if available")
    return parser


def start_overview(config=None):
    """Reuse existing local checks; no setup, provider request or release."""
    runtime = doctor()
    result = {"status": "LOCAL_OVERVIEW_ONLY", "python_supported": runtime["python_supported"],
              "profile_check": "NOT_RUN", "production": runtime["production"],
              "provider_access": runtime["provider_access"], "live_write_allowed": runtime["live_write_allowed"],
              "next_step": "Choose a private config with --config, or use an offline task.",
              "tasks": {"plan": "audit-plan", "reports": "plan", "exports": "google-checklist --summary",
                        "file_check": "check-export", "zero_cost": "zero-cost", "advanced": "capabilities"}}
    if config is None and runtime["platform"] == "Windows" and os.environ.get("LOCALAPPDATA"):
        config = Path(os.environ["LOCALAPPDATA"]) / "Webactueel" / "MarketingEngine" / "clients.json"
    if config is not None:
        health = watchdog_check(config)
        result.update(profile_check="NO_DRIFT_OBSERVED" if health["watchdog_pass"] else "ATTENTION_REQUIRED",
                      watchdog_pass=health["watchdog_pass"], issues=health["issues"],
                      stop_marker=health["stop_marker"],
                      next_step=("Use an offline task. Live release is separate." if health["watchdog_pass"]
                                 else "Resolve the listed local issues; use watchdog-check for details."))
    return result


def main(argv=None):
    parser = build_parser()
    try:
        a = parser.parse_args(argv)
        if a.command == "start":
            result = start_overview(a.config)
        elif a.command == "zero-cost":
            result = zero_cost.run_action(a)
        elif a.command == "capabilities":
            result = {"version": __version__, "status": "CANDIDATE",
                      "operations": sorted(OPERATIONS), "production": "BLOCKED",
                      "offline_report_planners": sorted(REPORTS),
                      "report_collection_routes": sorted(COLLECTABLE),
                      "parameterized_collection_routes": sorted(PARAMETERIZED_OPERATIONS),
                      "recorded_planning_export_routes": sorted(PLANNING_OPERATIONS),
                      "manual_export_review_routes": sorted(MANUAL_OPERATIONS),
                      "local_evidence_review_routes": sorted(EVIDENCE_OPERATIONS),
                      "additional_candidate_routes": final.ROUTES,
                      "offline_native_handoff_routes": sorted(handoff.NATIVE),
                      "offline_gemini_request_plan": True,
                      "offline_provider_intent_routes": sorted(validation.OPERATIONS),
                      "provider_validate_only_routes": sorted(validation.OPERATIONS),
                      "provider_validation_runtime":"BLOCKED_PENDING_INDEPENDENT_RELEASE",
                      "report_collection_runtime": "BLOCKED_PENDING_RELEASE",
                      "optional_recorded_report_routes": sorted(OPTIONAL_REPORTS),
                      "offline_targeted_planners": sorted(TARGETED_REPORTS),
                      "offline_keyword_change_planners": sorted(PLANNING_OPERATIONS),
                      "offline_tools": ["zero-cost","google-checklist","export-coverage","inventory-files","export-report-plan","check-export","export-recorded-report","export-recorded-ads","export-recorded-optional","targeted-report-plan","review-targeted-capture","planning-preview","export-recorded-planning","manual-export-plan","review-manual-export","review-local-evidence","compare-gtm-exports","compare-csv-roundtrip","runtime-health","watchdog-check","monitor-sample","monitor-status"],
                      "provider_access": "NOT_RUN", "live_write_allowed": False}
        elif a.command == "auth-preflight":
            _, cfg = load_config(a.config)
            result = auth_plan(cfg, a.client, a.provider, a.oauth_client, a.project)
        elif a.command in ("fingerprint", "controller-plan"):
            _, cfg = load_config(a.config)
            result = (fingerprint(cfg, a.manifest) if a.command == "fingerprint"
                      else from_files(cfg, a.request, a.manifest))
        elif a.command == "audit-plan":
            _, cfg = load_config(a.config)
            result = audit_plan(cfg, a.client, a.start, a.end)
        elif a.command == "planning-preview":
            _, cfg = load_config(a.config)
            result = preview_from_file(cfg,a.client,a.operation,a.parameters)
        elif a.command == "read-parameterized":
            result = execute_parameterized(a.config,a.client,a.operation,a.parameters,a.start,a.end,a.confirm_plan,a.output)
        elif a.command == "export-recorded-planning":
            _, cfg = load_config(a.config)
            result = export_recorded_planning(cfg,a.client,a.operation,a.capture,a.output)
        elif a.command == "manual-export-plan":
            _, cfg = load_config(a.config)
            result = manual_preview(cfg,a.client,a.operation,a.start,a.end,a.selection)
        elif a.command == "review-manual-export":
            _, cfg = load_config(a.config)
            result = review_manual(cfg,a.client,a.operation,a.manifest,a.export,a.output)
        elif a.command == "review-local-evidence":
            _, cfg = load_config(a.config)
            result = review_evidence(cfg,a.client,a.operation,a.capture,a.output)
        elif a.command in ("prepare-native-handoff", "review-native-handoff", "prepare-gemini-request", "review-gemini-usage", "prepare-provider-intent"):
            _, cfg = load_config(a.config)
            params, _ = final.load_json(a.parameters)
            if a.command == "prepare-native-handoff":
                result = handoff.native_plan(cfg, a.client, a.operation, params, a.archive)
            elif a.command == "review-native-handoff":
                capture, _ = final.load_json(a.capture)
                result = handoff.review_native(cfg, a.client, a.operation, params, capture, a.archive, a.before_backup)
            elif a.command == "prepare-gemini-request":
                _, result = handoff.gemini_plan(cfg, a.client, params)
            elif a.command == "review-gemini-usage":
                capture, _ = final.load_json(a.capture)
                result = handoff.review_gemini(cfg, a.client, params, capture)
            else:
                result = handoff.provider_intent(cfg, a.client, a.operation, params)
        elif a.command == "prepare-provider-validation":
            _,cfg=load_config(a.config)
            result=validation.prepare(cfg,a.client,a.operation,a.parameters)
        elif a.command == "validate-provider-request":
            result=validation.execute(a.config,a.client,a.operation,a.parameters,a.confirm_plan)
        elif a.command == "datamanager-status-plan":
            _,cfg=load_config(a.config)
            plan,digest=final.dm_status_plan(cfg,a.client,a.operation,a.request_id,a.destination_id,a.record_count)
            result={**plan.preview(),"plan_sha256":digest,"scope":"STATUS_READ_ONLY","runtime":"BLOCKED_PENDING_RELEASE"}
        elif a.command == "read-datamanager-status":
            result=final.dm_status_execute(a.config,a.client,a.operation,a.request_id,a.destination_id,a.record_count,a.confirm_plan)
        elif a.command == "read-cloud-access":
            result=final.cloud_execute(a.config,a.client,a.confirm_plan)
        elif a.command in ("review-final-evidence","review-editor-archive","looker-link","prepare-paused-campaign","cloud-access-plan"):
            _,cfg=load_config(a.config)
            if a.command=="review-final-evidence": result=final.review_evidence(cfg,a.client,a.operation,a.capture)
            elif a.command=="review-editor-archive": result=final.review_archive(cfg,a.client,a.archive,a.receipt)
            elif a.command=="looker-link": result=final.looker_link(cfg,a.client,a.account,a.template,a.alias)
            elif a.command=="prepare-paused-campaign": result=final.paused_plan(cfg,a.client,a.budget,a.name,a.confirm_nonpolitical)
            else: result={**final.cloud_plan(cfg,a.client).preview(),"scope":"IAM_PERMISSION_PROBE_ONLY","runtime":"BLOCKED_PENDING_RELEASE"}
        elif a.command == "compare-csv-roundtrip":
            result=compare_csv(a.expected,a.observed,a.key,"\t" if a.delimiter=="tab" else a.delimiter)
        elif a.command == "runtime-health":
            result=runtime_health(a.config)
        elif a.command == "watchdog-check":
            result=watchdog_check(a.config)
        elif a.command in ("monitor-sample", "monitor-status"):
            result = (monitoring.sample if a.command == "monitor-sample" else monitoring.status)(a.config, a.monitor_id)
        elif a.command == "compare-gtm-exports":
            result = compare(a.left,a.right,a.expected_container)
        elif a.command == "review-targeted-capture":
            _, cfg = load_config(a.config)
            result = review_from_file(cfg,a.client,a.operation,a.capture,a.start,a.end)
        elif a.command == "targeted-report-plan":
            _, cfg = load_config(a.config)
            result = targeted_from_file(cfg,a.client,a.operation,a.parameters,a.start,a.end)
        elif a.command == "export-report-plan":
            _, cfg = load_config(a.config)
            result = report_preview(cfg, a.client, a.operation, a.start, a.end)
        elif a.command == "read-report":
            result = execute_report(a.config,a.client,a.operation,a.start,a.end,a.confirm_plan,a.output)
        elif a.command in ("export-recorded-optional", "export-recorded-ads", "export-recorded-report"):
            _, cfg = load_config(a.config)
            exporter = {"export-recorded-optional": export_optional_capture,
                        "export-recorded-ads": export_ads_capture,
                        "export-recorded-report": export_recorded_report}[a.command]
            result = exporter(cfg, a.client, a.operation, a.start, a.end, a.capture, a.output)
        elif a.command == "check-export":
            result = check_export(a.file,"\t" if a.delimiter=="tab" else a.delimiter,a.verify_zip)
        elif a.command == "inventory-files":
            result = inventory_directory(a.directory,a.recursive,a.check_structure,a.verify_zip,"\t" if a.delimiter=="tab" else a.delimiter)
        elif a.command == "export-coverage":
            result = coverage(a.start, a.end)
        elif a.command == "google-checklist":
            result = google_checklist(a.summary)
        elif a.command == "doctor":
            result = doctor()
        elif a.command == "browser-fixture":
            result = run_fixture()
        elif a.command == "review-measurement":
            result = review(load_trace(a.trace))
        elif a.command == "plan":
            _, cfg = load_config(a.config)
            result = build_plan(cfg, a.client, a.operation, a.start, a.end).preview()
        elif a.command == "read":
            result = execute(a.config, a.client, a.operation, a.start, a.end, a.confirm_plan)
        else:
            raise Blocked("UNSUPPORTED_COMMAND")
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True))
        return 2 if result.get("fixture_pass") is False or result.get("watchdog_pass") is False or result.get("monitor_pass") is False else 0
    except Blocked as exc:
        print(json.dumps({"status": "BLOCKED", "code": str(exc), "live_write_allowed": False}))
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print(json.dumps({"status": "BLOCKED", "code": "LOCAL_RUNTIME_ERROR", "live_write_allowed": False}))
        return 2