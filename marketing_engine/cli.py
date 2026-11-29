"""JSON-only CLI; fixed commands, no write path."""
import argparse
import json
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
from .export_coverage import coverage
from .report_plans import REPORTS, report_preview
from .local_exports import inventory_directory
from .export_check import check_export
from .report_pages import REPORTS_WITH_PAGES, export_recorded_report
from .ads_report_plans import ADS_REPORTS
from .ads_pages import export_ads_capture
from .targeted_plans import TARGETED_REPORTS, targeted_from_file
from .targeted_review import review_from_file
from .planning import OPERATIONS as PLANNING_OPERATIONS, preview_from_file
from .gtm_compare import compare


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise Blocked("INVALID_ARGUMENTS")


def main(argv=None):
    parser = JsonArgumentParser(prog="me-cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    commands.add_parser("doctor")
    p = commands.add_parser("planning-preview")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(PLANNING_OPERATIONS))
    p.add_argument("--parameters", required=True)
    p = commands.add_parser("compare-gtm-exports")
    p.add_argument("--left", required=True)
    p.add_argument("--right", required=True)
    p.add_argument("--expected-container", required=True)
    p = commands.add_parser("review-targeted-capture")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(TARGETED_REPORTS))
    p.add_argument("--capture", required=True)
    p.add_argument("--start")
    p.add_argument("--end")
    p = commands.add_parser("targeted-report-plan")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(TARGETED_REPORTS))
    p.add_argument("--parameters", required=True)
    p.add_argument("--start")
    p.add_argument("--end")
    p = commands.add_parser("export-report-plan")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(REPORTS))
    p.add_argument("--start")
    p.add_argument("--end")
    p = commands.add_parser("export-recorded-ads")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(ADS_REPORTS))
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--capture", required=True)
    p.add_argument("--output")
    p = commands.add_parser("export-recorded-report")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--operation", required=True, choices=sorted(REPORTS_WITH_PAGES))
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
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
    commands.add_parser("browser-fixture")
    p = commands.add_parser("auth-preflight")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--provider", choices=sorted(AUTH), required=True)
    p.add_argument("--oauth-client")
    p.add_argument("--project")
    for command in ("fingerprint", "controller-plan"):
        p = commands.add_parser(command)
        p.add_argument("--config", required=True)
        p.add_argument("--manifest", required=True)
        if command == "controller-plan":
            p.add_argument("--request", required=True)
    p = commands.add_parser("audit-plan")
    p.add_argument("--config", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p = commands.add_parser("review-measurement")
    p.add_argument("--trace", required=True)
    for command in ("plan", "read"):
        p = commands.add_parser(command)
        p.add_argument("--config", required=True)
        p.add_argument("--client", required=True)
        p.add_argument("--operation", required=True, choices=sorted(OPERATIONS))
        p.add_argument("--start")
        p.add_argument("--end")
        if command == "read":
            p.add_argument("--confirm-plan", required=True)
    try:
        a = parser.parse_args(argv)
        if a.command == "capabilities":
            result = {"version": __version__, "status": "CANDIDATE",
                      "operations": sorted(OPERATIONS), "production": "BLOCKED",
                      "offline_report_planners": sorted(REPORTS),
                      "offline_targeted_planners": sorted(TARGETED_REPORTS),
                      "offline_keyword_change_planners": sorted(PLANNING_OPERATIONS),
                      "offline_tools": ["export-coverage","inventory-files","export-report-plan","check-export","export-recorded-report","export-recorded-ads","targeted-report-plan","review-targeted-capture","planning-preview","compare-gtm-exports"],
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
        elif a.command == "export-recorded-ads":
            _, cfg = load_config(a.config)
            result = export_ads_capture(cfg,a.client,a.operation,a.start,a.end,a.capture,a.output)
        elif a.command == "export-recorded-report":
            _, cfg = load_config(a.config)
            result = export_recorded_report(cfg,a.client,a.operation,a.start,a.end,a.capture,a.output)
        elif a.command == "check-export":
            result = check_export(a.file,"\t" if a.delimiter=="tab" else a.delimiter,a.verify_zip)
        elif a.command == "inventory-files":
            result = inventory_directory(a.directory,a.recursive,a.check_structure,a.verify_zip,"\t" if a.delimiter=="tab" else a.delimiter)
        elif a.command == "export-coverage":
            result = coverage(a.start, a.end)
        elif a.command == "doctor":
            result = doctor()
        elif a.command == "browser-fixture":
            result = run_fixture()
        elif a.command == "review-measurement":
            result = review(load_trace(a.trace))
        elif a.command == "plan":
            _, cfg = load_config(a.config)
            result = build_plan(cfg, a.client, a.operation, a.start, a.end).preview()
        else:
            result = execute(a.config, a.client, a.operation, a.start, a.end, a.confirm_plan)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True))
        return 2 if result.get("fixture_pass") is False else 0
    except Blocked as exc:
        print(json.dumps({"status": "BLOCKED", "code": str(exc), "live_write_allowed": False}))
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print(json.dumps({"status": "BLOCKED", "code": "LOCAL_RUNTIME_ERROR", "live_write_allowed": False}))
        return 2
