"""Consent requirements for the existing Google read plans.

Pure planning only: no credentials, login, token exchange, secret storage,
provider requests or live access decisions.
"""
from .core import Blocked
from .report_plans import GA4
from urllib.parse import urlsplit

_SCOPE = "https://www.googleapis.com/auth/"
_PROFILES = {
    "ads": ("oauth", ("adwords",), True, ("googleads.googleapis.com",),
            "Cloud project access level and Ads user/manager role; keyword planning entitlement separately"),
    "analytics_data": ("oauth", ("analytics.readonly",), False, ("analyticsdata.googleapis.com",),
                       "Exact GA4 property access"),
    "analytics_admin": ("oauth", ("analytics.readonly",), False, ("analyticsadmin.googleapis.com",),
                        "Exact GA4 property access; administrative read prerequisites"),
    "search_console": ("oauth", ("webmasters.readonly",), False,
                       ("searchconsole.googleapis.com",), "Exact verified property and feature eligibility"),
    "tag_manager": ("oauth", ("tagmanager.readonly",), False, ("tagmanager.googleapis.com",),
                    "Exact Tag Manager account/container access"),
    "merchant": ("oauth", ("content",), True, ("merchantapi.googleapis.com",),
                 "Merchant developer registration and account role"),
    "business_profile": ("oauth", ("business.manage",), True,
                         ("mybusinessbusinessinformation.googleapis.com",
                          "businessprofileperformance.googleapis.com",
                          "mybusinessplaceactions.googleapis.com",
                          "mybusiness.googleapis.com"),
                         "Approved Business Profile project and location/account role; reviews API eligibility"),
    "youtube_data": ("oauth", ("youtube.readonly",), False, ("youtube.googleapis.com",),
                     "Exact authorized channel; public metadata may use a restricted API key instead"),
    "youtube_analytics": ("oauth", ("youtube.readonly", "yt-analytics.readonly"), False,
                          ("youtubeanalytics.googleapis.com",), "Exact channel rights; no monetary reports"),
    "pagespeed": ("public_or_api_key", (), False, ("pagespeedonline.googleapis.com",),
                  "Public origin; restricted API key recommended for automation"),
    "crux": ("api_key", (), False, ("chromeuxreport.googleapis.com",),
             "Restricted Chrome UX Report API key; public origin with eligible data"),
    "indexing_status": ("separate_oauth", ("indexing",), True, ("indexing.googleapis.com",),
                        "Separate eligible ownership/credential setup; notification status only for jobs/livestreams"),
}

_HOSTS = {name: set(row[3]) for name, row in _PROFILES.items()}
_ALIASES = {"search_console": "/webmasters/v3/", "youtube_data": "/youtube/v3/",
            "pagespeed": "/pagespeedonline/v5/"}
for name in _ALIASES:
    _HOSTS[name].add("www.googleapis.com")

def profile_for(operation):
    """Classify fixed operations from the existing catalog."""
    prefix = operation.split(".", 1)[0]
    if prefix == "ga4":
        return "analytics_data" if operation in GA4 or operation in (
            "ga4.realtime", "ga4.funnel") else "analytics_admin"
    if prefix == "youtube":
        return "youtube_data" if operation == "youtube.channel_metadata" else "youtube_analytics"
    profiles = {"ads": "ads", "gsc": "search_console", "gbp": "business_profile",
                "merchant": "merchant", "crux": "crux", "pagespeed": "pagespeed"}
    if prefix not in profiles:
        raise Blocked("UNSUPPORTED_AUTHORIZATION_PROFILE")
    return profiles[prefix]

def requirements(profile):
    if profile not in _PROFILES:
        raise Blocked("UNSUPPORTED_AUTHORIZATION_PROFILE")
    mode, scopes, broad, apis, prerequisite = _PROFILES[profile]
    return {"profile": profile, "auth_mode": mode,
            "oauth_scopes": [_SCOPE + x for x in scopes],
            "broad_scope_requires_explicit_approval": broad,
            "api_services": list(apis), "prerequisite": prerequisite,
            "provider_access": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False}

def authorization_for_plan(operation, url):
    profile = profile_for(operation)
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in _HOSTS[profile]:
        raise Blocked("AUTHORIZATION_SERVICE_MISMATCH")
    if parsed.netloc == "www.googleapis.com" and not parsed.path.startswith(_ALIASES[profile]):
        raise Blocked("AUTHORIZATION_SERVICE_MISMATCH")
    return requirements(profile)

def catalog_profiles():
    return [requirements(name) for name in sorted(_PROFILES)]

def prepare_consent(profiles, approved_broad=()):
    """Pure scope selection; approval here never grants provider access."""
    if not isinstance(profiles, (list, tuple)) or not profiles:
        raise Blocked("SELECT_AUTHORIZATION_PROFILES")
    if not isinstance(approved_broad, (list, tuple)):
        raise Blocked("INVALID_BROAD_SCOPE_APPROVAL")
    if any(not isinstance(x, str) or x not in _PROFILES for x in (*profiles, *approved_broad)):
        raise Blocked("UNSUPPORTED_AUTHORIZATION_PROFILE")
    selected, approvals = set(profiles), set(approved_broad)
    broad = {x for x in selected if _PROFILES[x][2]}
    if approvals != broad:
        raise Blocked("BROAD_SCOPE_APPROVAL_REQUIRED")
    rows = [requirements(x) for x in sorted(selected)]
    scopes = sorted({scope for row in rows if row["auth_mode"] == "oauth"
                     for scope in row["oauth_scopes"]})
    return {"status": "CONSENT_PLAN_ONLY", "profiles": rows, "oauth_scopes": scopes,
            "api_services": sorted({api for row in rows for api in row["api_services"]}),
            "separate_credentials": [row["profile"] for row in rows
                                     if row["auth_mode"] != "oauth"],
            "provider_access": "NOT_RUN", "live_read_allowed": False,
            "live_write_allowed": False}
