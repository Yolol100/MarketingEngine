"""Pure request-plan primitives from Webactueel MarketingEngine a84c051fb5363fe87de418e93df1d2b30d173d97.
No filesystem, credentials, execution or transport.
"""
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit

NUM = re.compile(r"[0-9]{1,20}")
ADS_ID = re.compile(r"[0-9]{10}")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
class Blocked(Exception):
    """Public-safe error code; never include credentials or provider body."""


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def sha(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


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
        elif val.startswith("sc-creator-profile:"):
            # Preserve the exact Sites API property. Google-only policy: YouTube.
            # Conservative ASCII subset; no queries, credentials or URL normalization.
            ok = re.fullmatch(r"sc-creator-profile:(?:www\.)?youtube\.com/[A-Za-z0-9_@./-]+", val) and not any(x in (".", "..", "") for x in val.split("/", 1)[1].split("/"))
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


