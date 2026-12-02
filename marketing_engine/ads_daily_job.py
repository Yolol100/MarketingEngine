"""Offline fixed-file daily Ads review and local attention outbox.

No provider collection, credential access, network, scheduler registration or
external delivery. Captures and their manifest are supplied by an authorized
operator; hashes establish consistency, not provenance. Run/observe are
one-shot entry points for a separately approved scheduler.
"""
import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from . import ads_optimization_pipeline as pipe, final_routes as f, watchdog
from .core import Blocked, bounded_json_loads, canonical, load_config, sha
from .export_check import _read_bound
from .report_pages import _write_new_artifact

MANIFEST_FIELDS = ("schema_version", "client", "config_sha256", "slot_utc",
                   "snapshot_date", "current_period", "previous_period",
                   "campaigns", "capture_sha256")
MAX_MANIFEST = 256 * 1024
EXPECTED_ERRORS = (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError,
                   RecursionError)


def require(condition, code):
    if not condition:
        raise Blocked(code)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json_bytes(path, limit):
    _, raw = _read_bound(path, allowed_suffixes=(".json",))
    require(0 < len(raw) <= limit, "DAILY_INPUT_LIMIT")
    # Parse UTF-8 explicitly so raw captures can be embedded without changing
    # decimal precision. Reject BOMs, duplicate keys and nonfinite numbers.
    value = bounded_json_loads(raw.decode("utf-8"), parse_float=Decimal)
    f.obj(value)
    return raw, value


def assemble_inbox(cfg, client, inbox, slot):
    """Read only the five fixed files from an explicitly selected directory."""
    root, identity = pipe.directory_path(inbox)
    manifest_raw, manifest = read_json_bytes(root / "manifest.json", MAX_MANIFEST)
    f.exact(manifest, MANIFEST_FIELDS)
    require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1
            and manifest["client"] == client and manifest["config_sha256"] == sha(cfg)
            and manifest["slot_utc"] == slot.isoformat(), "DAILY_MANIFEST_SCOPE")
    require(cfg.get("live_reads_enabled") is False, "DAILY_OFFLINE_ONLY")
    f.target(cfg, client, "ads_customer_id")
    hashes = f.exact(manifest["capture_sha256"], tuple(pipe.SOURCES))
    metadata = {k: manifest[k] for k in pipe.BUNDLE_FIELDS if k != "captures"}
    # Metadata is already typed by the downstream evaluator; no floats or
    # arbitrary objects are silently converted. Capture JSON remains exact.
    prefix = canonical(metadata)
    parts = []
    size = len(prefix)
    for name in pipe.SOURCES:
        expected = f.token(hashes[name], r"[a-f0-9]{64}")
        raw, _ = read_json_bytes(root / (name + ".json"), pipe.MAX_BUNDLE)
        require(digest(raw) == expected, "DAILY_CAPTURE_DIGEST")
        part = canonical(name) + b":" + raw
        size += len(part) + 1
        require(size <= pipe.MAX_BUNDLE, "DAILY_BUNDLE_LIMIT")
        parts.append(part)
    require(pipe.directory_path(inbox) == (root, identity), "DAILY_INBOX_CHANGED")
    again, _ = read_json_bytes(root / "manifest.json", MAX_MANIFEST)
    require(again == manifest_raw, "DAILY_MANIFEST_CHANGED")
    combined = prefix[:-1] + b',"captures":{' + b",".join(parts) + b"}}"
    require(len(combined) <= pipe.MAX_BUNDLE, "DAILY_BUNDLE_LIMIT")
    return combined, digest(manifest_raw)


def collection_plan(cfg, client, current_period, previous_period):
    """Expose the four exact existing report plans, without a transport or IDs."""
    from .report_plans import report_plan
    from datetime import date
    require(cfg.get("live_reads_enabled") is False, "DAILY_OFFLINE_ONLY")
    f.target(cfg, client, "ads_customer_id")
    a = pipe.period(current_period)
    b = pipe.period(previous_period)
    aa, ab, ba, bb = map(date.fromisoformat, (*a, *b))
    require((aa - bb).days == 1 and (ab - aa).days == (bb - ba).days,
            "DAILY_PERIOD_ALIGNMENT")
    rows = []
    for name, operation in pipe.SOURCES.items():
        dates = a if name == "current" else b if name == "previous" else (None, None)
        plan = report_plan(cfg, client, operation, *dates)
        rows.append({"filename": name + ".json", "operation": operation,
                     "start": dates[0], "end": dates[1], "plan_sha256": plan.digest})
    return {"status": "FIXED_COLLECTION_PLAN_ONLY", "reports": rows,
            "config_sha256": sha(cfg), "capture_origin": "OWNER_SUPPLIED_REQUIRED",
            "provider_access": "NOT_RUN", "scheduler": "NOT_VERIFIED",
            "alert_delivery": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False, "production_release": "BLOCKED"}


def contexts(inbox, reviews, outbox):
    roots = [pipe.directory_path(p) for p in (inbox, reviews, outbox)]
    for i, (a, ai) in enumerate(roots):
        for b, bi in roots[:i]:
            require(a != b and ai != bi and a not in b.parents and b not in a.parents,
                    "DAILY_DIRECTORY_OVERLAP")
    return tuple(roots)


def config_snapshot(config):
    path, cfg = load_config(config)
    require(cfg.get("live_reads_enabled") is False, "DAILY_OFFLINE_ONLY")
    return path, cfg


def run(config, client, inbox, reviews, outbox):
    path, cfg = config_snapshot(config)
    ctx = contexts(inbox, reviews, outbox)
    started = pipe.utc_now()
    require(watchdog.check(path)["watchdog_pass"] is True, "DAILY_WATCHDOG_ATTENTION")
    raw, manifest_digest = assemble_inbox(cfg, client, inbox, started.date())

    def before_publish():
        require(config_snapshot(config) == (path, cfg)
                and contexts(inbox, reviews, outbox) == ctx,
                "DAILY_CONTEXT_CHANGED")
        require(watchdog.check(path)["watchdog_pass"] is True, "DAILY_WATCHDOG_ATTENTION")

    root, identity = ctx[1]
    result = pipe._record_daily(cfg, client, raw, root, identity, started,
                                before_publish=before_publish)
    return {**result, "manifest_sha256": manifest_digest,
            "collection": "RECORDED_FILES_ONLY", "scheduler": "NOT_VERIFIED",
            "alert_delivery": "NOT_RUN"}


def observe(config, client, inbox, reviews, outbox):
    """Record one redacted local notice after the intended daily run window."""
    path, cfg = config_snapshot(config)
    ctx = contexts(inbox, reviews, outbox)
    started = pipe.utc_now()
    slot = started.date()
    issues = []
    if not watchdog.check(path)["watchdog_pass"]:
        issues.append("WATCHDOG_ATTENTION")
    try:
        status = pipe.daily_status(cfg, client, reviews)
    except EXPECTED_ERRORS:
        issues.append("REVIEW_RECEIPT_UNAVAILABLE")
    else:
        for key, prefix in (("previous", "PREVIOUS"), ("current", "CURRENT")):
            state = status[key]["state"]
            require(state in ("MISSING", "REVIEW_REQUIRED", "OBSERVED_UNVERIFIED"),
                    "DAILY_RECEIPT_STATE")
            if state == "MISSING":
                issues.append(prefix + "_SLOT_MISSING")
            elif state == "REVIEW_REQUIRED":
                issues.append(prefix + "_REVIEW_REQUIRED")
    require(config_snapshot(config) == (path, cfg)
            and contexts(inbox, reviews, outbox) == ctx, "DAILY_CONTEXT_CHANGED")
    ended = pipe.utc_now()
    require(started <= ended and ended.date() == slot, "DAILY_CLOCK_CHANGED")
    payload = {"schema_version": 1, "slot_utc": slot.isoformat(),
               "issues": issues, "attention_required": bool(issues),
               "receipt_authority": "LOCAL_UNAUTHENTICATED",
               "provider_access": "NOT_RUN", "scheduler": "NOT_VERIFIED",
               "alert_delivery": "NOT_RUN", "live_read_allowed": False,
               "live_write_allowed": False, "production_release": "BLOCKED"}
    notice = {**payload, "notice_sha256": sha(payload)}
    # The account key is used only in the private filename, never stdout.
    root, _ = ctx[2]
    _write_new_artifact(root / ("notice-" + pipe.account_key(cfg, client) + "-"
                                + slot.isoformat() + ".json"), canonical(notice), suffix=".json")
    return {"status": "OFFLINE_LOCAL_NOTICE_RECORDED", **notice}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("run", "observe", "plan"):
        command = modes.add_parser(mode)
        for name in ("config", "client"):
            command.add_argument("--" + name, required=True)
        if mode == "plan":
            for name in ("current-start", "current-end", "previous-start", "previous-end"):
                command.add_argument("--" + name, required=True)
        else:
            for name in ("inbox", "reviews", "outbox"):
                command.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "plan":
            _, cfg = config_snapshot(args.config)
            result = collection_plan(cfg, args.client,
                {"start": args.current_start, "end": args.current_end},
                {"start": args.previous_start, "end": args.previous_end})
        else:
            result = (run if args.mode == "run" else observe)(
                args.config, args.client, args.inbox, args.reviews, args.outbox)
    except EXPECTED_ERRORS:
        print(json.dumps(pipe.public_status("BLOCKED_DAILY_OFFLINE_JOB"), sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 2 if result.get("attention_required") or result.get("blocked_campaigns") else 0


if __name__ == "__main__":
    raise SystemExit(main())
