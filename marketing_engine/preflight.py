"""Offline provider-auth preparation. No login, token retrieval or credential storage."""
import re
from urllib.parse import urlsplit

from .core import Blocked, OPERATIONS, private_path, bounded_json_loads

AUTH = {
    "cloud": ("oauth", "https://www.googleapis.com/auth/cloud-platform.read-only", ("cloudresourcemanager.googleapis.com",)),
    "datamanager": ("oauth", "https://www.googleapis.com/auth/datamanager", ("datamanager.googleapis.com",)),
    "ads": ("oauth", "https://www.googleapis.com/auth/adwords", ("googleads.googleapis.com",)),
    "ga4": ("oauth", "https://www.googleapis.com/auth/analytics.readonly",
            ("analyticsdata.googleapis.com", "analyticsadmin.googleapis.com")),
    "gtm": ("oauth", "https://www.googleapis.com/auth/tagmanager.readonly", ("tagmanager.googleapis.com",)),
    "gsc": ("oauth", "https://www.googleapis.com/auth/webmasters.readonly", ("searchconsole.googleapis.com",)),
    "pagespeed": ("restricted_api_key", None, ("pagespeedonline.googleapis.com",)),
    "crux": ("restricted_api_key", None, ("chromeuxreport.googleapis.com",)),
    "gbp": ("oauth", "https://www.googleapis.com/auth/business.manage",
            ("businessprofileperformance.googleapis.com","mybusinessbusinessinformation.googleapis.com","mybusinessplaceactions.googleapis.com","mybusiness.googleapis.com")),
    "merchant": ("oauth", "https://www.googleapis.com/auth/content", ("merchantapi.googleapis.com",)),
    "youtube": ("oauth", "https://www.googleapis.com/auth/yt-analytics.readonly", ("youtubeanalytics.googleapis.com","youtube.googleapis.com","www.googleapis.com")),
}
PROJECT = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
CLIENT = re.compile(r"[0-9]+-[A-Za-z0-9_-]{1,200}\.apps\.googleusercontent\.com")
MAX_INPUT = 128 * 1024


def read_private_bytes(path, limit=MAX_INPUT):
    p = private_path(path)
    if not p.is_file() or p.stat().st_size > limit:
        raise Blocked("PRIVATE_INPUT_INVALID")
    with p.open("rb") as f:
        data = f.read(limit + 1)
    if not data or len(data) > limit:
        raise Blocked("PRIVATE_INPUT_INVALID")
    return data


def read_private_json(path, limit=MAX_INPUT):
    try:
        return bounded_json_loads(read_private_bytes(path, limit))
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("PRIVATE_JSON_INVALID") from None


def loopback(uri):
    if not isinstance(uri, str) or len(uri) > 200 or any(ord(c) < 33 for c in uri):
        return False
    try:
        p = urlsplit(uri)
        return (p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1", "::1")
                and p.username is None and p.password is None and p.path in ("", "/")
                and not p.query and not p.fragment and (p.port is None or 1 <= p.port <= 65535))
    except ValueError:
        return False


def inspect_desktop_client(data, expected_project):
    """Shape/endpoint/project comparison only. Do not return or retain secret fields."""
    if not isinstance(expected_project, str) or not PROJECT.fullmatch(expected_project):
        raise Blocked("EXPECTED_PROJECT_REQUIRED")
    if not isinstance(data, dict) or set(data) != {"installed"} or not isinstance(data["installed"], dict):
        raise Blocked("DESKTOP_OAUTH_CLIENT_REQUIRED")
    entry = data["installed"]
    allowed = {"client_id", "project_id", "auth_uri", "token_uri", "auth_provider_x509_cert_url",
               "client_secret", "redirect_uris"}
    required = allowed - {"auth_provider_x509_cert_url"}
    if set(entry) - allowed or not required <= set(entry):
        raise Blocked("DESKTOP_OAUTH_CLIENT_INVALID")
    if entry["project_id"] != expected_project:
        raise Blocked("GOOGLE_PROJECT_MISMATCH")
    if not isinstance(entry["client_id"], str) or not CLIENT.fullmatch(entry["client_id"]):
        raise Blocked("DESKTOP_OAUTH_CLIENT_INVALID")
    if entry["auth_uri"] not in ("https://accounts.google.com/o/oauth2/auth",
                                 "https://accounts.google.com/o/oauth2/v2/auth"):
        raise Blocked("OAUTH_ENDPOINT_BLOCKED")
    if entry["token_uri"] != "https://oauth2.googleapis.com/token":
        raise Blocked("OAUTH_ENDPOINT_BLOCKED")
    if "auth_provider_x509_cert_url" in entry and entry["auth_provider_x509_cert_url"] != "https://www.googleapis.com/oauth2/v1/certs":
        raise Blocked("OAUTH_ENDPOINT_BLOCKED")
    if not isinstance(entry["client_secret"], str) or not re.fullmatch(r"[!-~]{1,4096}", entry["client_secret"]):
        raise Blocked("DESKTOP_OAUTH_CLIENT_INVALID")
    redirects = entry["redirect_uris"]
    if not isinstance(redirects, list) or not 1 <= len(redirects) <= 8 or not all(loopback(uri) for uri in redirects):
        raise Blocked("OAUTH_REDIRECT_BLOCKED")
    return "LOCAL_FORMAT_MATCH"


def auth_plan(cfg, client, provider, oauth_path=None, expected_project=None):
    if provider not in AUTH:
        raise Blocked("UNKNOWN_PROVIDER")
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    optional_field={"gbp":"gbp_location_id","merchant":"merchant_account_id","youtube":"youtube_channel_id","cloud":"google_cloud_project_id","datamanager":"ads_customer_id"}
    mapping=cfg["clients"][client]
    if not (any(p == provider and field in mapping for p, field, _ in OPERATIONS.values())
            or optional_field.get(provider) in mapping):
        raise Blocked("TARGET_NOT_CONFIGURED")
    kind, scope, services = AUTH[provider]
    check = "NOT_RUN" if kind == "oauth" else "NOT_APPLICABLE"
    if oauth_path is not None or expected_project is not None:
        if kind != "oauth" or oauth_path is None or expected_project is None:
            raise Blocked("OAUTH_INPUT_MISMATCH")
        if mapping.get("google_cloud_project_id") is not None and expected_project != mapping["google_cloud_project_id"]:
            raise Blocked("GOOGLE_PROJECT_MISMATCH")
        check = inspect_desktop_client(read_private_json(oauth_path), expected_project)
    return {
        "status": "AUTH_PREPARATION_ONLY", "provider": provider, "credential_type": kind,
        "required_scope": scope, "required_api_services": list(services),
        "desktop_client_check": check,
        "oauth_flow": "OWNER_INTERACTIVE_PKCE_LOOPBACK" if kind == "oauth" else "NOT_APPLICABLE",
        "scope_is_readonly": (provider not in ("ads","gbp","merchant","datamanager")) if kind == "oauth" else None,
        "additional_required_scopes": ["https://www.googleapis.com/auth/youtube.readonly"] if provider=="youtube" else [],
        "account_role_check": "NOT_RUN", "google_project_ownership": "NOT_RUN",
        "billing_check": "NOT_RUN", "credentials_issued": False, "os_isolation": "NOT_RUN",
        "provider_access": "NOT_RUN", "live_read_released": False,
        "live_write_allowed": False, "production": "BLOCKED",
    }
