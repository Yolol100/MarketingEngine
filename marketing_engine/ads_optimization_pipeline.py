"""Connect existing recorded Ads reports to an offline optimization overview.

One explicitly selected account and at most 100 selected campaigns. No network,
credentials, arbitrary GAQL, live release, Ads mutation or actual scheduler.
Source captures and measurement QA are owner declarations, not authenticated.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import stat
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import ads_optimization_review as opt, ads_campaign_lifecycle as life
from . import ads_search_candidate as search, final_routes as f
from .ads_pages import assemble_ads, _fields
from .core import Blocked, bounded_json_loads, canonical, load_config, private_path, sha
from .export_check import _read_bound
from .report_pages import _write_new_artifact

BUNDLE_FIELDS = ("schema_version", "snapshot_date", "current_period", "previous_period",
                 "captures", "campaigns")
CAMPAIGN_FIELDS = ("campaign_id", "campaign_type", "quality", "measurement_qa",
                   "policy", "recommendation_types")
MEASUREMENT_CHECKS = ("deduplication", "consent", "successful_action",
                      "effective_ads_goals", "historical_goal_comparability")
SOURCES = {"current": "ads.campaign_report", "previous": "ads.campaign_report",
           "account": "ads.account_settings", "settings": "ads.settings"}
MAX_BUNDLE = 16 * 1024 * 1024
PRIORITY = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def utc_now():
    return datetime.now(timezone.utc)


def period(row):
    f.exact(row, ("start", "end"))
    start, end = opt.day(row["start"]), opt.day(row["end"])
    search.need(7 <= (end - start).days + 1 <= 31, "PIPELINE_PERIOD_LENGTH")
    return row["start"], row["end"]


def capture_table(cfg, client, operation, capture, start=None, end=None):
    blob, receipt = assemble_ads(cfg, client, operation, start, end, capture)
    reader = csv.reader(io.StringIO(blob.decode("utf-8"), newline=""), strict=True)
    headers = next(reader, None)
    search.need(headers == list(_fields(operation)[2]), "PIPELINE_REPORT_HEADERS")
    rows = {}
    key = "customer.resourceName" if operation == "ads.account_settings" else "campaign.resourceName"
    for cells in reader:
        search.need(len(cells) == len(headers), "PIPELINE_REPORT_WIDTH")
        row = dict(zip(headers, cells))
        search.need(row[key] not in rows, "PIPELINE_DUPLICATE_REPORT_ROW")
        rows[row[key]] = row
    search.need(len(rows) == receipt["rows"], "PIPELINE_REPORT_COUNT")
    return rows, {k: receipt[k] for k in ("plan_sha256", "csv_sha256", "rows",
                                            "pagination_status", "missing_field_cells")}


def integer_cell(value):
    search.need(type(value) is str and bool(re.fullmatch(r"0|[1-9][0-9]{0,18}", value)),
                "PIPELINE_MISSING_OR_INVALID_METRIC")
    return f.integer(int(value), opt.MAX)


def fraction_cell(value):
    # Existing assembler preserves the decimal text and rejects nonfinite
    # numbers. Round to the optimizer's fixed millionths explicitly.
    search.need(type(value) is str and 0 < len(value) <= 80
                and bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?", value)),
                "PIPELINE_MISSING_OR_INVALID_CONVERSIONS")
    with localcontext() as ctx:
        ctx.prec = 128
        n = Decimal(value)
        search.need(n.is_finite() and 0 <= n <= Decimal(opt.MAX) / opt.SCALE,
                    "PIPELINE_CONVERSION_RANGE")
        scaled = n * opt.SCALE
        rounded = scaled.to_integral_value(rounding=ROUND_HALF_EVEN)
        search.need(n == 0 or rounded > 0, "PIPELINE_SUBMICRO_CONVERSION")
        return f.integer(int(rounded), opt.MAX), int(rounded != scaled)


def aggregate(row, dates):
    conversions, rounded = fraction_cell(row["metrics.conversions"])
    return {"start": dates[0], "end": dates[1],
            "impressions": integer_cell(row["metrics.impressions"]),
            "clicks": integer_cell(row["metrics.clicks"]),
            "cost_micros": integer_cell(row["metrics.costMicros"]),
            "conversions_millionths": conversions,
            # ads.campaign_report does not project conversions_value.
            # Never invent a zero, use GA4 event counts, or infer revenue.
            "conversion_value_micros": None}, rounded


def measurement_quality(campaign):
    q = dict(f.exact(campaign["quality"], opt.QUALITY_FIELDS))
    opt.validate_quality(q)
    checks = f.exact(campaign["measurement_qa"], MEASUREMENT_CHECKS + ("manifest_sha256",))
    life.evidence(checks["manifest_sha256"])
    for key in MEASUREMENT_CHECKS:
        search.need(checks[key] in ("PASS", "FAIL", "NOT_RUN"), "PIPELINE_MEASUREMENT_QA_STATE")
    states = [checks[k] for k in MEASUREMENT_CHECKS[:-1]]
    if "FAIL" in states or q["tracking_status"] == "ISSUE":
        q["tracking_status"] = "ISSUE"
    elif "NOT_RUN" in states or q["tracking_status"] == "UNKNOWN":
        q["tracking_status"] = "UNKNOWN"
    q["same_goal_and_attribution"] = (q["same_goal_and_attribution"]
        and checks["effective_ads_goals"] == checks["historical_goal_comparability"] == "PASS")
    q["value_measurement_reviewed"] = False
    return q


def finding(code, detail):
    return {"code": code, "priority": "HIGH", "next_review": detail, "action": "REVIEW_ONLY"}


def evaluate_bundle(cfg, client, raw, *, now):
    search.need(type(raw) is bytes and 0 < len(raw) <= MAX_BUNDLE, "PIPELINE_BUNDLE_SIZE")
    search.need(isinstance(now, datetime) and now.tzinfo is not None, "PIPELINE_CLOCK")
    search.need(cfg.get("live_reads_enabled") is False, "PIPELINE_OFFLINE_ONLY")
    customer = f.target(cfg, client, "ads_customer_id")
    bundle = bounded_json_loads(raw, parse_float=Decimal)
    f.exact(bundle, BUNDLE_FIELDS)
    search.need(type(bundle["schema_version"]) is int and bundle["schema_version"] == 1,
                "PIPELINE_SCHEMA")
    snapshot = opt.day(bundle["snapshot_date"])
    current, previous = period(bundle["current_period"]), period(bundle["previous_period"])
    search.need((opt.day(current[0]) - opt.day(previous[1])).days == 1
                and (opt.day(current[1]) - opt.day(current[0])).days ==
                    (opt.day(previous[1]) - opt.day(previous[0])).days, "PIPELINE_PERIOD_ALIGNMENT")
    captures = f.exact(bundle["captures"], SOURCES)
    tables, sources = {}, {}
    for name, operation in SOURCES.items():
        dates = current if name == "current" else previous if name == "previous" else (None, None)
        tables[name], sources[name] = capture_table(cfg, client, operation, captures[name], *dates)
    account_ref = "customers/" + customer
    search.need(set(tables["account"]) == {account_ref}, "PIPELINE_ACCOUNT_ROW")
    account = tables["account"][account_ref]
    search.need(account["customer.id"] == customer and account["customer.manager"] == "false",
                "PIPELINE_ACCOUNT_IDENTITY")
    currency = f.token(account["customer.currencyCode"], r"[A-Z]{3}")
    zone = f.token(account["customer.timeZone"], r"[A-Za-z0-9_+/-]{1,64}")
    try:
        # UTC requires no IANA database; other zones fail closed if absent.
        tz = timezone.utc if zone == "UTC" else ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise Blocked("PIPELINE_TIMEZONE_UNAVAILABLE") from exc
    local_day = now.astimezone(tz).date()
    search.need(0 <= (local_day - snapshot).days <= 1 and opt.day(current[1]) <= snapshot,
                "PIPELINE_STALE_OR_FUTURE_SNAPSHOT")
    scope = {"client": client, "customer": customer,
             "bundle_sha256": hashlib.sha256(raw).hexdigest(),
             "source_receipts": sources}
    rows, seen = [], set()
    campaigns = f.arr(bundle["campaigns"], 100)
    search.need(bool(campaigns), "PIPELINE_NO_SELECTED_CAMPAIGNS")
    for item in campaigns:
        f.exact(item, CAMPAIGN_FIELDS)
        ident = f.token(item["campaign_id"], r"[1-9][0-9]{0,18}")
        search.need(int(ident) <= 2**63 - 1 and ident not in seen, "PIPELINE_CAMPAIGN_ID")
        seen.add(ident)
        kind = item["campaign_type"]
        search.need(type(kind) is str and kind in life.CHANNELS, "PIPELINE_CAMPAIGN_VARIANT")
        opt.validate_policy(item["policy"])
        quality = measurement_quality(item)
        resource = f"{account_ref}/campaigns/{ident}"
        entry = {"campaign_id": ident, "campaign_type": kind, "status": "BLOCKED_INPUT",
                 "rounded_conversion_cells": 0, "conversion_value_available": False,
                 "findings": [], "review_sha256": None}
        # A missing row is not a zero-activity campaign. Keep it visible.
        if any(resource not in tables[key] for key in ("current", "previous", "settings")):
            entry["findings"] = [finding("REPORT_ROW_MISSING",
                "Obtain both period rows and the matching campaign settings; missing is not zero.")]
        else:
            try:
                settings = tables["settings"][resource]
                search.need(settings["campaign.id"] == ident
                    and settings["campaign.advertisingChannelType"] == life.CHANNELS[kind]
                    and settings["campaign.status"] in ("PAUSED", "ENABLED"),
                    "PIPELINE_SETTINGS_SCOPE")
                for name in ("current", "previous"):
                    row = tables[name][resource]
                    search.need(row["campaign.id"] == ident
                        and row["campaign.status"] == settings["campaign.status"],
                        "PIPELINE_CAMPAIGN_STATUS_DRIFT")
                a, ar = aggregate(tables["current"][resource], current)
                b, br = aggregate(tables["previous"][resource], previous)
                report = {"customer_id": customer, "campaign": resource,
                    "currency": currency, "campaign_type": kind, "account_timezone": zone,
                    "as_of_date": local_day.isoformat(), "snapshot_date": snapshot.isoformat(),
                    "metric_basis": "ADS_INTERACTION_DATE_PRIMARY_CONVERSIONS",
                    "scope_sha256": sha({**scope, "campaign": resource,
                        "measurement_manifest_sha256": item["measurement_qa"]["manifest_sha256"]}),
                    "current": a, "previous": b, "quality": quality,
                    "recommendation_types": item["recommendation_types"]}
                result = opt.evaluate(cfg, client, report, item["policy"])
                entry.update(status=("DECLARED_DATA_REVIEW" if result["declared_performance_comparable"]
                                     else "DATA_QUALITY_REVIEW"),
                             rounded_conversion_cells=ar + br, findings=result["findings"],
                             review_sha256=result["review_sha256"])
                if item["policy"]["target_roas_bps"] is not None and not any(
                        x["code"] == "CONVERSION_VALUE_UNVERIFIED" for x in entry["findings"]):
                    entry["findings"].append(finding("CONVERSION_VALUE_UNVERIFIED",
                        "Existing report has no conversion value; ROAS cannot be evaluated."))
            except (Blocked, ValueError, TypeError, KeyError):
                entry["findings"] = [finding("REPORT_INPUT_INVALID",
                    "Reconcile missing metrics, dates, settings, campaign scope and review policy.")]
        rows.append(entry)
    findings = [{**item, "campaign_id": row["campaign_id"]} for row in rows for item in row["findings"]]
    findings.sort(key=lambda x: (PRIORITY[x["priority"]], int(x["campaign_id"]), x["code"]))
    rows.sort(key=lambda x: int(x["campaign_id"]))
    return {"schema_version": 1, "status": "OFFLINE_ACCOUNT_OPTIMIZATION_OVERVIEW",
            "client": client, "source_bundle_sha256": scope["bundle_sha256"],
            "source_receipts": sources, "source_authenticity": "UNVERIFIED",
            "campaign_count": len(rows), "blocked_campaign_count": sum(
                row["status"] == "BLOCKED_INPUT" for row in rows),
            "data_quality_review_count": sum(row["status"] == "DATA_QUALITY_REVIEW" for row in rows),
            "finding_count": len(findings), "priority_counts": {
                p: sum(x["priority"] == p for x in findings) for p in PRIORITY},
            "campaigns": rows, "findings": findings, "conversion_value_available": False,
            "auto_apply": False, "provider_access": "NOT_RUN", "scheduler": "NOT_VERIFIED",
            "alert_delivery": "NOT_RUN", "live_read_allowed": False, "live_write_allowed": False,
            "production_release": "BLOCKED"}


def directory_path(directory):
    path = private_path(directory)
    info = path.lstat()
    search.need(stat.S_ISDIR(info.st_mode) and (os.name != "posix" or
        (info.st_uid == os.geteuid() and not info.st_mode & 0o077)), "PIPELINE_PRIVATE_DIRECTORY")
    return path, (info.st_dev, info.st_ino)


def account_key(cfg, client):
    return sha({"client": client, "customer": f.target(cfg, client, "ads_customer_id")})


def receipt_path(directory, key, slot):
    return directory / ("review-" + key + "-" + slot.isoformat() + ".json")


def public_status(status, **values):
    return {"status": status, "scheduler": "NOT_VERIFIED", "receipt_authority": "LOCAL_UNAUTHENTICATED",
            "alert_delivery": "NOT_RUN", "provider_access": "NOT_RUN",
            "live_read_allowed": False, "live_write_allowed": False, "production_release": "BLOCKED",
            **values}


def run_daily(cfg, client, bundle_path, directory):
    """One UTC day, create-only; designed for a separately installed scheduler."""
    root, identity = directory_path(directory)
    started = utc_now()
    _, raw = _read_bound(bundle_path, allowed_suffixes=(".json",))
    def before_publish():
        search.need(directory_path(directory) == (root, identity), "PIPELINE_CONTEXT_CHANGED")
    return _record_daily(cfg, client, raw, root, identity, started,
                         before_publish=before_publish)


def _record_daily(cfg, client, raw, root, identity, started, *, before_publish=lambda: None):
    """Reuse the exclusive daily receipt path for an already assembled offline bundle."""
    slot = started.date()
    overview = evaluate_bundle(cfg, client, raw, now=started)
    before_publish()
    ended = utc_now()
    search.need(started <= ended and ended.date() == slot
                and directory_path(root) == (root, identity), "PIPELINE_CONTEXT_CHANGED")
    key = account_key(cfg, client)
    payload = {"schema_version": 1, "slot_utc": slot.isoformat(), "account_key": key,
               "config_sha256": sha(cfg), "overview": overview}
    receipt = {**payload, "receipt_sha256": sha(payload)}
    blob = canonical(receipt)
    search.need(len(blob) <= MAX_BUNDLE, "PIPELINE_OUTPUT_LIMIT")
    _write_new_artifact(receipt_path(root, key, slot), blob, suffix=".json")
    return public_status("OFFLINE_DAILY_REVIEW_RECORDED",
        slot_utc=slot.isoformat(), campaigns=overview["campaign_count"],
        blocked_campaigns=overview["blocked_campaign_count"],
        data_quality_reviews=overview["data_quality_review_count"],
        findings=overview["finding_count"], priority_counts=overview["priority_counts"])


def observe_slot(root, key, slot, cfg, client):
    path = receipt_path(root, key, slot)
    try:
        path.lstat()
    except FileNotFoundError:
        return {"state": "MISSING"}
    _, raw = _read_bound(path, allowed_suffixes=(".json",))
    search.need(len(raw) <= MAX_BUNDLE, "PIPELINE_RECEIPT_SIZE")
    receipt = bounded_json_loads(raw)
    f.exact(receipt, ("schema_version", "slot_utc", "account_key", "config_sha256",
                      "overview", "receipt_sha256"))
    payload = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    search.need(type(receipt["schema_version"]) is int and receipt["schema_version"] == 1
                and receipt["slot_utc"] == slot.isoformat() and receipt["account_key"] == key
                and receipt["config_sha256"] == sha(cfg)
                and receipt["receipt_sha256"] == sha(payload), "PIPELINE_RECEIPT_MISMATCH")
    view = f.obj(receipt["overview"])
    search.need(view.get("client") == client and view.get("live_read_allowed") is False
                and view.get("live_write_allowed") is False and view.get("auto_apply") is False
                and view.get("source_authenticity") == "UNVERIFIED"
                and view.get("production_release") == "BLOCKED", "PIPELINE_RECEIPT_SCOPE")
    campaigns = f.arr(view["campaigns"], 100)
    findings = f.arr(view["findings"], 2000)
    blocked = f.integer(view["blocked_campaign_count"], len(campaigns))
    quality = f.integer(view["data_quality_review_count"], len(campaigns))
    search.need(view["campaign_count"] == len(campaigns) and view["finding_count"] == len(findings)
                and blocked + quality <= len(campaigns), "PIPELINE_RECEIPT_COUNTS")
    return {"state": "REVIEW_REQUIRED" if blocked or quality or findings else "OBSERVED_UNVERIFIED",
            "campaigns": len(campaigns), "blocked_campaigns": blocked,
            "data_quality_reviews": quality, "findings": len(findings)}


def daily_status(cfg, client, directory):
    search.need(cfg.get("live_reads_enabled") is False, "PIPELINE_OFFLINE_ONLY")
    root, identity = directory_path(directory)
    started = utc_now()
    slot, key = started.date(), account_key(cfg, client)
    prior = observe_slot(root, key, slot - timedelta(days=1), cfg, client)
    current = observe_slot(root, key, slot, cfg, client)
    ended = utc_now()
    search.need(started <= ended and ended.date() == slot
                and directory_path(directory) == (root, identity), "PIPELINE_CONTEXT_CHANGED")
    return public_status("OFFLINE_DAILY_SLOT_OBSERVATION", previous=prior, current=current,
                         previous_slot_missing=prior["state"] == "MISSING")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "status"))
    parser.add_argument("--config", required=True)
    parser.add_argument("--client", required=True)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--bundle")
    args = parser.parse_args(argv)
    try:
        _, cfg = load_config(args.config)
        if args.mode == "run" and args.bundle:
            result = run_daily(cfg, args.client, args.bundle, args.directory)
        elif args.mode == "status" and args.bundle is None:
            result = daily_status(cfg, args.client, args.directory)
        else:
            raise Blocked("PIPELINE_ARGUMENTS")
    except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        print(json.dumps(public_status("BLOCKED_INVALID_OR_UNAVAILABLE_REVIEW"), sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
