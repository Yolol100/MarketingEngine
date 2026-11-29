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


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise Blocked("INVALID_ARGUMENTS")


def main(argv=None):
    parser = JsonArgumentParser(prog="me-cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    commands.add_parser("doctor")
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
