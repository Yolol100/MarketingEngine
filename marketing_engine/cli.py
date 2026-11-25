"""JSON-only CLI; fixed commands, no write path."""
import argparse
import json
import sqlite3
from .core import Blocked, OPERATIONS, build_plan, load_config
from .transport import execute


def main(argv=None):
    parser = argparse.ArgumentParser(prog="me-cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    for command in ("plan", "read"):
        p = commands.add_parser(command)
        p.add_argument("--config", required=True)
        p.add_argument("--client", required=True)
        p.add_argument("--operation", required=True, choices=sorted(OPERATIONS))
        p.add_argument("--start")
        p.add_argument("--end")
        if command == "read":
            p.add_argument("--confirm-plan", required=True)
    a = parser.parse_args(argv)
    try:
        if a.command == "capabilities":
            result = {"version": "0.1.0", "status": "CANDIDATE",
                      "operations": sorted(OPERATIONS), "production": "BLOCKED",
                      "provider_access": "NOT_RUN", "live_write_allowed": False}
        elif a.command == "plan":
            _, cfg = load_config(a.config)
            result = build_plan(cfg, a.client, a.operation, a.start, a.end).preview()
        else:
            result = execute(a.config, a.client, a.operation, a.start, a.end, a.confirm_plan)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True))
        return 0
    except Blocked as exc:
        print(json.dumps({"status": "BLOCKED", "code": str(exc), "live_write_allowed": False}))
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print(json.dumps({"status": "BLOCKED", "code": "LOCAL_RUNTIME_ERROR", "live_write_allowed": False}))
        return 2
