"""Strict local config, fixed read request plans, and sanitized audit events."""
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import hashlib
import math
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
import stat
from urllib.parse import quote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MAX_CONFIG = 128 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
OPERATIONS = {
    "ads.summary": ("ads", "ads_customer_id", True),
    "ads.campaigns": ("ads", "ads_customer_id", False),
    "ads.conversion_actions": ("ads", "ads_customer_id", False),
    "ga4.key_events": ("ga4", "ga4_property_id", False),
    "ga4.ads_links": ("ga4", "ga4_property_id", False),
    "gtm.live_version": ("gtm", "gtm_container_path", False),
    "ga4.summary": ("ga4", "ga4_property_id", True),
    "ga4.streams": ("ga4", "ga4_property_id", False),
    "gtm.workspaces": ("gtm", "gtm_container_path", False),
    "gsc.summary": ("gsc", "gsc_property", True),
    "pagespeed.mobile": ("pagespeed", "public_origin", False),
    "crux.mobile": ("crux", "public_origin", False),
}
FIELDS = {"ads_customer_id", "ads_login_customer_id", "ga4_property_id",
          "gtm_container_path", "gsc_property", "public_origin",
          "gbp_location_id", "merchant_account_id", "youtube_channel_id", "google_cloud_project_id"}
SLUG = re.compile(r"[a-z][a-z0-9_-]{0,39}")
NUM = re.compile(r"[0-9]{1,20}")
ADS_ID = re.compile(r"[0-9]{10}")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
CANCEL = "STOP_ALL_READS.flag"


def stop_requested(config_path):
    """A present directory entry (including a dangling link) or denied check stops reads."""
    try:
        (Path(config_path).parent / CANCEL).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True



class Blocked(Exception):
    """Public-safe error code; never include credentials or provider body."""


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def sha(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Blocked("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def bounded_json_loads(raw, *, parse_float=float):
    """Decode with a stable nesting limit independent of the interpreter."""
    def invalid_constant(_):
        raise Blocked("INVALID_JSON_CONSTANT")
    value = json.loads(raw, object_pairs_hook=unique_pairs, parse_float=parse_float,
                       parse_constant=invalid_constant)
    stack = [iter((value,))]
    while stack:
        try:
            item = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        if (isinstance(item,float) and not math.isfinite(item)) or (isinstance(item,Decimal) and not item.is_finite()):
            raise Blocked("INVALID_JSON_CONSTANT")
        if isinstance(item, (dict, list)):
            if len(stack) > 128:
                raise ValueError("JSON nesting limit")
            stack.append(iter(item.values() if isinstance(item, dict) else item))
    return value


def _local_path(path, *, must_exist=True):
    try:
        original = Path(path).expanduser().absolute()
    except (RuntimeError, OSError):
        raise Blocked("PRIVATE_PATH_UNAVAILABLE") from None
    # Reject symlinks and Windows reparse points anywhere in the existing path.
    # This is defense in depth, not an ACL or race-free filesystem sandbox.
    for candidate in (original, *original.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise Blocked("PRIVATE_PATH_UNAVAILABLE") from None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise Blocked("SYMLINK_BLOCKED")
    try:
        return original.resolve(strict=must_exist)
    except (OSError, RuntimeError):
        raise Blocked("PRIVATE_PATH_UNAVAILABLE") from None


def private_path(path, *, must_exist=True):
    resolved = _local_path(path, must_exist=must_exist)
    if resolved == ROOT or ROOT in resolved.parents:
        raise Blocked("PRIVATE_PATH_IN_CHECKOUT")
    if any((p / ".git").exists() for p in (resolved, *resolved.parents)):
        raise Blocked("PRIVATE_PATH_IN_GIT")
    return resolved


def is_domain(value):
    return isinstance(value, str) and DOMAIN.fullmatch(value) is not None and not value.endswith(
        (".local", ".internal", ".localhost", ".test", ".invalid"))


def origin(value):
    if not isinstance(value, str) or not value.startswith("https://"):
        raise Blocked("INVALID_PUBLIC_ORIGIN")
    try:
        p = urlsplit(value)
    except ValueError:
        raise Blocked("INVALID_PUBLIC_ORIGIN") from None
    if not is_domain(p.netloc) or p.path not in ("", "/") or p.query or p.fragment:
        raise Blocked("INVALID_PUBLIC_ORIGIN")
    return "https://" + p.netloc


def valid_http_url(value):
    # Never normalize provider identities; reject characters urlsplit silently
    # strips and malformed percent escapes before parsing.
    if (not isinstance(value, str) or not value.startswith(("http://", "https://"))
            or re.search(r"[\x00-\x20\x7f-\x9f\\]", value)
            or re.search(r"%(?![0-9a-fA-F]{2})|%(?:0[0-9a-fA-F]|1[0-9a-fA-F]|7[fF])", value)):
        raise Blocked("INVALID_TARGET")
    try:
        p = urlsplit(value)
        port = p.port
    except ValueError:
        raise Blocked("INVALID_TARGET") from None
    if (not is_domain(p.hostname) or p.username is not None or p.password is not None
            or p.netloc.endswith(":") or (port is not None and not 1 <= port <= 65535)):
        raise Blocked("INVALID_TARGET")
    return p


def valid_field(key, val):
    if not isinstance(val, str):
        raise Blocked("INVALID_TARGET")
    if key in ("ads_customer_id", "ads_login_customer_id"):
        ok = ADS_ID.fullmatch(val)
    elif key == "google_cloud_project_id":
        ok = re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", val)
    elif key == "ga4_property_id":
        ok = NUM.fullmatch(val)
    elif key in ("gbp_location_id", "merchant_account_id"):
        ok = re.fullmatch(r"[1-9][0-9]{0,19}", val)
    elif key == "youtube_channel_id":
        ok = re.fullmatch(r"UC[A-Za-z0-9_-]{22}", val)
    elif key == "gtm_container_path":
        ok = re.fullmatch(r"accounts/[0-9]{1,20}/containers/[0-9]{1,20}", val)
    elif key == "gsc_property":
        if val.startswith("sc-domain:"):
            ok = is_domain(val[10:])
        else:
            p = valid_http_url(val)
            # Search Console identifies a property by the exact prefix, not a
            # normalized public origin. It is encoded into a fixed API path.
            ok = "?" not in val and "#" not in val and not p.query and not p.fragment
    elif key == "public_origin":
        ok = val == origin(val)
    else:
        ok = False
    if not ok:
        raise Blocked("INVALID_TARGET")


def read_private_input(path, limit, invalid_code):
    """Use the existing bound snapshot reader for private inputs, not export filters."""
    # Deferred import avoids a core/local_exports import cycle.
    from .local_exports import _read_snapshot

    if type(limit) is not int or limit <= 0:
        raise Blocked(invalid_code)
    path = private_path(path)
    try:
        raw = _read_snapshot(path, limit, unsafe_code=invalid_code, changed_code=invalid_code)
    except OSError:
        raise Blocked(invalid_code) from None
    return path, raw


def load_config(path):
    path, raw = read_private_input(path, MAX_CONFIG, "INVALID_CONFIG_FILE")
    try:
        cfg = bounded_json_loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("INVALID_CONFIG_JSON") from None
    if (not isinstance(cfg, dict) or set(cfg) != {"schema_version", "live_reads_enabled", "clients"}
            or type(cfg["schema_version"]) is not int or cfg["schema_version"] != 1
            or type(cfg["live_reads_enabled"]) is not bool or not isinstance(cfg["clients"], dict)
            or not 1 <= len(cfg["clients"]) <= 200):
        raise Blocked("INVALID_CONFIG_SCHEMA")
    seen_targets = set()
    for slug, mapping in cfg["clients"].items():
        if not SLUG.fullmatch(slug) or not isinstance(mapping, dict) or not mapping or set(mapping) - FIELDS:
            raise Blocked("INVALID_CLIENT_MAPPING")
        for key, val in mapping.items():
            valid_field(key, val)
            # A shared manager is allowed; reporting targets are not shared
            # across distinct clients in this deliberately strict first release.
            if key != "ads_login_customer_id":
                identity = (key, val)
                if identity in seen_targets:
                    raise Blocked("CROSS_CLIENT_TARGET_REUSE")
                seen_targets.add(identity)
        if "ads_login_customer_id" in mapping and "ads_customer_id" not in mapping:
            raise Blocked("INVALID_CLIENT_MAPPING")
    return path, cfg


def validate_dates(start, end, required):
    if not required:
        if start is not None or end is not None:
            raise Blocked("UNEXPECTED_DATE_RANGE")
        return
    if not isinstance(start, str) or not isinstance(end, str):
        raise Blocked("DATE_RANGE_REQUIRED")
    try:
        a, b = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise Blocked("INVALID_DATE_RANGE") from None
    if (a.isoformat() != start or b.isoformat() != end or a > b or
            (b - a).days > 365 or b > datetime.now(timezone.utc).date()):
        raise Blocked("INVALID_DATE_RANGE")


@dataclass(frozen=True)
class RequestPlan:
    operation: str
    provider: str
    client: str
    target: str
    method: str
    url: str
    body: dict | None
    start: str | None = None
    end: str | None = None
    login_customer_id: str | None = None

    @property
    def digest(self):
        return sha(asdict(self))

    def preview(self):
        return {"operation": self.operation, "provider": self.provider, "plan_sha256": self.digest,
                "start": self.start, "end": self.end, "method": self.method,
                "status": "PLAN_ONLY", "live_read_verified": False, "live_write_allowed": False}


def build_plan(cfg, client, operation, start=None, end=None):
    if operation not in OPERATIONS:
        raise Blocked("UNSUPPORTED_OPERATION")
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    provider, field, dated = OPERATIONS[operation]
    mapping = cfg["clients"][client]
    if field not in mapping:
        raise Blocked("TARGET_NOT_CONFIGURED")
    target = mapping[field]
    valid_field(field, target)
    validate_dates(start, end, dated)
    method, body, login = "GET", None, None
    if operation == "ads.summary":
        method = "POST"
        url = f"https://googleads.googleapis.com/v26/customers/{target}/googleAds:search"
        body = {"query": ("SELECT customer.id, customer.currency_code, metrics.impressions, "
                          "metrics.clicks, metrics.cost_micros, metrics.conversions FROM customer "
                          f"WHERE segments.date BETWEEN '{start}' AND '{end}'")}
        login = mapping.get("ads_login_customer_id")
    elif operation in ("ads.campaigns", "ads.conversion_actions"):
        method = "POST"
        url = f"https://googleads.googleapis.com/v26/customers/{target}/googleAds:search"
        query = {
            "ads.campaigns": "SELECT campaign.resource_name, campaign.status FROM campaign ORDER BY campaign.resource_name LIMIT 1001",
            "ads.conversion_actions": "SELECT conversion_action.resource_name, conversion_action.status, conversion_action.primary_for_goal, conversion_action.category FROM conversion_action ORDER BY conversion_action.resource_name LIMIT 1001",
        }[operation]
        body = {"query": query}
        login = mapping.get("ads_login_customer_id")
    elif operation == "ga4.summary":
        method = "POST"
        url = f"https://analyticsdata.googleapis.com/v1beta/properties/{target}:runReport"
        body = {"dateRanges": [{"startDate": start, "endDate": end}],
                "metrics": [{"name": n} for n in ("sessions", "activeUsers", "keyEvents")], "limit": "1"}
    elif operation == "ga4.streams":
        url = f"https://analyticsadmin.googleapis.com/v1beta/properties/{target}/dataStreams?pageSize=50"
    elif operation in ("ga4.key_events", "ga4.ads_links"):
        collection = "keyEvents" if operation == "ga4.key_events" else "googleAdsLinks"
        url = f"https://analyticsadmin.googleapis.com/v1beta/properties/{target}/{collection}?pageSize=50"
    elif operation == "gtm.live_version":
        url = f"https://tagmanager.googleapis.com/tagmanager/v2/{target}/versions:live"
    elif operation == "gtm.workspaces":
        url = f"https://tagmanager.googleapis.com/tagmanager/v2/{target}/workspaces"
    elif operation == "gsc.summary":
        method = "POST"
        url = "https://www.googleapis.com/webmasters/v3/sites/" + quote(target, safe="") + "/searchAnalytics/query"
        body = {"startDate": start, "endDate": end, "dimensions": [], "type": "web",
                "dataState": "final", "rowLimit": 1}
    elif operation == "pagespeed.mobile":
        url = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed?" + urlencode(
            {"url": target + "/", "strategy": "mobile", "category": "performance"})
    elif operation == "crux.mobile":
        method = "POST"
        url = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"
        body = {"origin": target, "formFactor": "PHONE",
                "metrics": ["largest_contentful_paint", "interaction_to_next_paint", "cumulative_layout_shift"]}
    return RequestPlan(operation, provider, client, target, method, url, body, start, end, login)


def audit(path, plan, status):
    db = private_path(path.parent / "audit.sqlite3", must_exist=False)
    with closing(sqlite3.connect(db, timeout=5)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, utc TEXT NOT NULL, "
                    "plan_sha256 TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL)")
        con.execute("INSERT INTO events(utc,plan_sha256,operation,status) VALUES (?,?,?,?)",
                    (datetime.now(timezone.utc).isoformat(), plan.digest, plan.operation, status))
