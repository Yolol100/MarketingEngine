"""Offline capture handoff and redacted notification preparation.

No network, credentials, external mailbox mutation, task registration or
authorization grant. The page reader is a fixture/recorded-data dependency,
not a provider transport. A validated inbox is still unauthenticated.
"""
import argparse
import hashlib
import json
from decimal import Decimal

from . import ads_daily_job as daily, ads_optimization_pipeline as pipe
from . import final_routes as f, report_collect as collector, watchdog
from .core import Blocked, bounded_json_loads, canonical, sha
from .export_check import _read_bound
from .report_pages import _write_new_artifact

META_FIELDS = tuple(k for k in pipe.BUNDLE_FIELDS if k != "captures")
ISSUE_TEXT = {
    "WATCHDOG_ATTENTION": "Lokale veiligheidscontrole vraagt aandacht.",
    "REVIEW_RECEIPT_UNAVAILABLE": "Het lokale beoordelingsresultaat is niet leesbaar of ongeldig.",
    "PREVIOUS_SLOT_MISSING": "De vorige dagelijkse beoordeling ontbreekt.",
    "CURRENT_SLOT_MISSING": "De huidige dagelijkse beoordeling ontbreekt.",
    "PREVIOUS_REVIEW_REQUIRED": "De vorige beoordeling bevat aandachtspunten.",
    "CURRENT_REVIEW_REQUIRED": "De huidige beoordeling bevat aandachtspunten.",
}
NOTICE_FIELDS = ("schema_version", "slot_utc", "issues", "attention_required",
                 "receipt_authority", "provider_access", "scheduler", "alert_delivery",
                 "live_read_allowed", "live_write_allowed", "production_release",
                 "notice_sha256")


def require(condition, code):
    if not condition:
        raise Blocked(code)


def capture_bytes(value):
    # Google Ads numeric metrics accept exact decimal strings in the existing
    # assembler. Never round a Decimal via float; reject unsupported types.
    def decimal_string(item):
        if isinstance(item, Decimal) and item.is_finite():
            return str(item)
        raise TypeError("Unsupported capture value")
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":"), default=decimal_string).encode("ascii")


def collect_bundle(cfg, client, metadata, recorded, *, now, before_page=lambda: None):
    """Recollect exact bound recorded pages using the existing fixed collector."""
    require(cfg.get("live_reads_enabled") is False, "HANDOFF_OFFLINE_ONLY")
    f.exact(metadata, META_FIELDS)
    f.exact(recorded, tuple(pipe.SOURCES))
    plan = daily.collection_plan(cfg, client, metadata["current_period"],
                                 metadata["previous_period"])
    captures, blobs, total = {}, {}, 0
    for row in plan["reports"]:
        name = row["filename"].removesuffix(".json")
        supplied = f.exact(recorded[name], ("schema_version", "plan_sha256", "pages"))
        require(type(supplied["schema_version"]) is int and supplied["schema_version"] == 1
                and supplied["plan_sha256"] == row["plan_sha256"], "HANDOFF_SOURCE_PLAN")
        pages = f.arr(supplied["pages"], collector.ADS_MAX_PAGES)
        require(bool(pages), "HANDOFF_EMPTY_CAPTURE")
        index = 0

        def replay(base, cursor):
            nonlocal index
            require(index < len(pages), "HANDOFF_CAPTURE_INCOMPLETE")
            page = f.exact(pages[index], ("request_sha256", "response"))
            expected = collector.derive_page(base, cursor).digest
            require(page["request_sha256"] == expected, "HANDOFF_PAGE_BINDING")
            index += 1
            return f.obj(page["response"])

        _, _, capture = collector._collect_with_capture(
            cfg, client, row["operation"], row["start"], row["end"],
            replay, before_page=before_page)
        require(index == len(pages) and capture is not None, "HANDOFF_EXTRA_PAGES")
        blob = capture_bytes(capture)
        total += len(blob)
        require(total <= pipe.MAX_BUNDLE, "HANDOFF_CAPTURE_LIMIT")
        blobs[name] = blob
        captures[name] = capture
    raw = capture_bytes({**metadata, "captures": captures})
    require(len(raw) <= pipe.MAX_BUNDLE, "HANDOFF_BUNDLE_LIMIT")
    overview = pipe.evaluate_bundle(cfg, client, raw, now=now)
    manifest = {**metadata, "client": client, "config_sha256": sha(cfg),
                "slot_utc": now.date().isoformat(),
                "capture_sha256": {k: hashlib.sha256(v).hexdigest()
                                   for k, v in blobs.items()}}
    manifest_blob = canonical(manifest)
    require(len(manifest_blob) <= daily.MAX_MANIFEST, "HANDOFF_MANIFEST_LIMIT")
    return blobs, manifest_blob, overview


def prepare_inbox(config, client, source, inbox):
    """Publish all validated captures, then manifest last, to a new empty inbox."""
    path, cfg = daily.config_snapshot(config)
    root, identity = pipe.directory_path(inbox)
    require(next(root.iterdir(), None) is None, "HANDOFF_EMPTY_INBOX_REQUIRED")
    # Source file must not be part of the destination directory.
    from .core import private_path
    source_path = private_path(source)
    require(root not in source_path.parents, "HANDOFF_SOURCE_DESTINATION_OVERLAP")
    started = pipe.utc_now()

    def guard():
        require(daily.config_snapshot(config) == (path, cfg)
                and pipe.directory_path(inbox) == (root, identity)
                and pipe.utc_now().date() == started.date(), "HANDOFF_CONTEXT_CHANGED")
        require(watchdog.check(path)["watchdog_pass"] is True, "HANDOFF_WATCHDOG_ATTENTION")

    guard()
    _, raw = _read_bound(source_path, allowed_suffixes=(".json",))
    require(0 < len(raw) <= pipe.MAX_BUNDLE, "HANDOFF_SOURCE_LIMIT")
    data = bounded_json_loads(raw, parse_float=Decimal)
    f.exact(data, pipe.BUNDLE_FIELDS)
    metadata = {k: data[k] for k in META_FIELDS}
    blobs, manifest, overview = collect_bundle(cfg, client, metadata, data["captures"],
                                              now=started, before_page=guard)
    guard()
    require(next(root.iterdir(), None) is None, "HANDOFF_EMPTY_INBOX_REQUIRED")
    for name, blob in blobs.items():
        guard()
        _write_new_artifact(root / (name + ".json"), blob, suffix=".json")
    guard()
    _write_new_artifact(root / "manifest.json", manifest, suffix=".json")
    combined, manifest_digest = daily.assemble_inbox(cfg, client, root, started.date())
    verified = pipe.evaluate_bundle(cfg, client, combined, now=started)
    require(overview["campaign_count"] == verified["campaign_count"]
            and overview["findings"] == verified["findings"], "HANDOFF_READBACK_MISMATCH")
    return pipe.public_status("OFFLINE_INBOX_PREPARED", reports=len(blobs),
                              campaigns=verified["campaign_count"],
                              manifest_sha256=manifest_digest,
                              collection="RECORDED_FILES_ONLY")


def prepare_notice(notice, *, expected_slot):
    """Return only fixed text; do not trust a recipient, arbitrary body or URL."""
    f.exact(notice, NOTICE_FIELDS)
    payload = {k: v for k, v in notice.items() if k != "notice_sha256"}
    require(type(notice["schema_version"]) is int and notice["schema_version"] == 1
            and notice["slot_utc"] == expected_slot.isoformat()
            and notice["notice_sha256"] == sha(payload)
            and notice["receipt_authority"] == "LOCAL_UNAUTHENTICATED"
            and notice["provider_access"] == "NOT_RUN"
            and notice["scheduler"] == "NOT_VERIFIED"
            and notice["alert_delivery"] == "NOT_RUN"
            and notice["live_read_allowed"] is False
            and notice["live_write_allowed"] is False
            and notice["production_release"] == "BLOCKED", "HANDOFF_NOTICE_SCOPE")
    issues = f.arr(notice["issues"], len(ISSUE_TEXT))
    require(all(type(x) is str and x in ISSUE_TEXT for x in issues)
            and len(set(issues)) == len(issues)
            and notice["attention_required"] is bool(issues), "HANDOFF_NOTICE_ISSUES")
    if not issues:
        return pipe.public_status("NO_NOTIFICATION_REQUIRED", notification=None)
    return pipe.public_status("OFFLINE_NOTIFICATION_PREPARED", notification={
        "subject": "MarketingEngine - lokale controle vraagt aandacht",
        "body": "\n".join(["Lokale controle (UTC): " + expected_slot.isoformat(),
                           "", *[ISSUE_TEXT[x] for x in issues], "",
                           "Bron: lokaal, niet onafhankelijk geauthenticeerd.",
                           "Google-data en externe bezorging zijn niet geverifieerd.",
                           "Controleer de lokale MarketingEngine-status."]),
        "recipient": None, "send_allowed": False},
        notice_sha256=notice["notice_sha256"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    p = modes.add_parser("prepare")
    for key in ("config", "client", "source", "inbox"):
        p.add_argument("--" + key, required=True)
    p = modes.add_parser("notice")
    p.add_argument("--file", required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "prepare":
            result = prepare_inbox(args.config, args.client, args.source, args.inbox)
        else:
            _, value = daily.read_json_bytes(args.file, daily.MAX_MANIFEST)
            result = prepare_notice(value, expected_slot=pipe.utc_now().date())
    except daily.EXPECTED_ERRORS:
        print(json.dumps(pipe.public_status("BLOCKED_OFFLINE_HANDOFF")))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
