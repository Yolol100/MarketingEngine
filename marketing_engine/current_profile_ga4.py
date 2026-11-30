"""Review-only current-profile GA4 pilot. No runtime release or stored tokens."""
import argparse
import ctypes
import json
import re
import secrets
import ssl
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from . import transport, provider_validation, ga4_release_guard as gate
from .core import Blocked, build_plan, canonical, load_config, private_path, sha, stop_requested
from .owner_connection_test import (
    non_elevated_windows, request_json, TOKEN_URL
)
from .preflight import AUTH, PROJECT, inspect_desktop_client, read_private_json

# A separately reviewed release is required. No CLI/env/config override.
CURRENT_PROFILE_GA4_RELEASED = False
SCOPE = gate.AUTH_SCOPES
get_code = gate.get_code
token_grant = gate.token_grant
METRICS = ("sessions", "activeUsers", "keyEvents")
POLICY_NAME = "ga4-pilot.json"


def windows_local_app_data():
    """Resolve the current token's Local AppData via Windows, never an env var."""
    if sys.platform != "win32":
        raise Blocked("WINDOWS_PROFILE_REQUIRED")
    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]
    folder = GUID(0xF1B32785, 0x6FBA, 0x4FCF,
                  (ctypes.c_ubyte * 8)(0x9D, 0x55, 0x7B, 0x8E, 0x7F, 0x15, 0x70, 0x91))
    value = None
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        get_known = shell32.SHGetKnownFolderPath
        get_known.argtypes = [ctypes.POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p,
                              ctypes.POINTER(ctypes.POINTER(ctypes.c_wchar))]
        get_known.restype = ctypes.c_long
        raw = ctypes.POINTER(ctypes.c_wchar)()
        result = get_known(ctypes.byref(folder), 0, None, ctypes.byref(raw))
        if result == 0 and raw:
            try:
                value = ctypes.wstring_at(raw)
            finally:
                free = ole32.CoTaskMemFree
                free.argtypes = [ctypes.c_void_p]
                free.restype = None
                free(ctypes.cast(raw, ctypes.c_void_p))
        elif raw:
            free = ole32.CoTaskMemFree
            free.argtypes = [ctypes.c_void_p]
            free.restype = None
            free(ctypes.cast(raw, ctypes.c_void_p))
    except (AttributeError, OSError):
        value = None
    if not value:
        # Older Windows API fallback; it also resolves the current token's
        # known folder and does not consult LOCALAPPDATA.
        try:
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            buffer = ctypes.create_unicode_buffer(32768)
            get_legacy = shell32.SHGetFolderPathW
            get_legacy.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                   ctypes.c_uint32, ctypes.POINTER(ctypes.c_wchar)]
            get_legacy.restype = ctypes.c_long
            if get_legacy(None, 0x001C, None, 0, buffer) == 0:
                value = buffer.value
        except (AttributeError, OSError):
            value = None
    path = Path(value) if isinstance(value, str) and value else None
    if path is None or not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive):
        raise Blocked("WINDOWS_PROFILE_PATH_UNAVAILABLE")
    return path


def profile_root():
    return private_path(windows_local_app_data() / "Webactueel" / "MarketingEngine")


def read_local(path):
    path = private_path(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise Blocked("PRIVATE_INPUT_INVALID")
    return read_private_json(path)


def build_scope(policy):
    keys = {"schema_version", "client", "project_id", "property_id", "start", "end", "reporting_timezone"}
    if not isinstance(policy, dict) or set(policy) != keys or type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        raise Blocked("PILOT_POLICY_INVALID")
    if not isinstance(policy["client"], str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", policy["client"]):
        raise Blocked("PILOT_POLICY_INVALID")
    if not isinstance(policy["project_id"], str) or not PROJECT.fullmatch(policy["project_id"]):
        raise Blocked("PILOT_PROJECT_INVALID")
    prop = policy["property_id"]
    if not isinstance(prop, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", prop):
        raise Blocked("PILOT_PROPERTY_INVALID")
    zone = policy["reporting_timezone"]
    if not isinstance(zone, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_+/-]{0,99}", zone):
        raise Blocked("PILOT_TIMEZONE_INVALID")
    cfg = {"schema_version": 1, "live_reads_enabled": False,
           "clients": {policy["client"]: {"ga4_property_id": prop}}}
    plan = build_plan(cfg, policy["client"], "ga4.summary", policy["start"], policy["end"])
    a, b = [datetime.fromisoformat(x).date() for x in (plan.start, plan.end)]
    if (b-a).days > 30 or b > datetime.now(timezone.utc).date() - timedelta(days=2):
        raise Blocked("PILOT_PERIOD_NOT_COMPLETED_OR_TOO_LONG")
    transport.verify_fixed_plan(plan)
    return plan, sha({"policy": policy, "request_sha256": plan.digest, "scope": sorted(SCOPE)})


def preview(policy):
    p, digest = build_scope(policy)
    return {"status": "CURRENT_PROFILE_GA4_PLAN_ONLY", "scope_sha256": digest,
            "start": p.start, "end": p.end, "metrics": list(METRICS),
            "release": "BLOCKED", "same_user_process_isolation": "NOT_PROVIDED",
            "provider_access": "NOT_RUN", "tokens_persisted": False, "live_write_allowed": False}


def guard(root, expected):
    # The generic engine remains disabled. The same existing global stop applies.
    if CURRENT_PROFILE_GA4_RELEASED is not True:
        raise Blocked("CURRENT_PROFILE_GA4_NOT_RELEASED")
    if transport.REAL_TRANSPORT_RELEASED or provider_validation.VALIDATION_TRANSPORT_RELEASED:
        raise Blocked("GENERIC_TRANSPORT_MUST_REMAIN_DISABLED")
    gate.audit_profile(root)
    config_path, cfg = load_config(root / "clients.json")
    if stop_requested(config_path):
        raise Blocked("READS_STOPPED")
    if cfg["live_reads_enabled"] is not False:
        raise Blocked("GENERIC_TRANSPORT_MUST_REMAIN_DISABLED")
    policy = read_local(root / POLICY_NAME)
    plan, digest = build_scope(policy)
    if expected != digest:
        raise Blocked("PILOT_SCOPE_CHANGED")
    return policy, plan


def summarize_report(plan, data, zone):
    if not isinstance(data, dict) or "error" in data:
        raise Blocked("UNEXPECTED_RESPONSE")
    if data.get("dimensionHeaders") not in (None, []) or any(data.get(k) for k in ("totals", "maximums", "minimums", "nextPageToken")):
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    meta = data.get("metadata")
    if not isinstance(meta, dict) or meta.get("timeZone") != zone:
        raise Blocked("PILOT_TIMEZONE_UNVERIFIED")
    headers = data.get("metricHeaders")
    if not isinstance(headers, list) or any(not isinstance(h, dict) for h in headers) or [h.get("name") for h in headers] != list(METRICS):
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    if type(data.get("rowCount")) is not int or data["rowCount"] not in (0, 1):
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    rows = data.get("rows")
    if rows is not None and (not isinstance(rows, list) or len(rows) != data["rowCount"]):
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    if rows is None and data["rowCount"] != 0:
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    if rows and (not isinstance(rows[0], dict) or rows[0].get("dimensionValues") not in (None, [])):
        raise Blocked("INCOMPLETE_OR_UNEXPECTED_RESPONSE")
    if rows:
        values = rows[0].get("metricValues")
        if not isinstance(values, list) or len(values) != 3:
            raise Blocked("UNEXPECTED_RESPONSE")
        for i, metric in enumerate(values):
            pattern = r"[0-9]{1,20}" if i < 2 else r"[0-9]{1,20}(?:\.[0-9]{1,12})?"
            value = metric.get("value") if isinstance(metric, dict) else None
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise Blocked("UNEXPECTED_RESPONSE")
    result = transport.summarize(plan, data)
    restrictions = meta.get("schemaRestrictionResponse")
    truncation = meta.get("dataTruncationReasons")
    if restrictions is not None and not isinstance(restrictions, dict):
        raise Blocked("UNEXPECTED_RESPONSE")
    if truncation is not None and not isinstance(truncation, list):
        raise Blocked("UNEXPECTED_RESPONSE")
    if restrictions or truncation or meta.get("emptyReason"):
        result["report_quality"] = "LIMITATION_INDICATED"
    if result["data_status"] != "DATA":
        result["report_quality"] = "EMPTY_NOT_ZERO"
    return result


def owner_terminal_ready():
    return (sys.platform == "win32" and sys.stdin.isatty()
            and sys.stdout.isatty() and non_elevated_windows())


def checkpoint(root, expected, *, accepted=None, runtime=False, leased=False):
    policy, plan = guard(root, expected)
    approval = read_local(root / gate.APPROVAL_NAME)
    client_doc = read_local(root / "oauth-desktop.json")
    digest = gate.verify_approval(approval, expected, read_local(root / "clients.json"),
                                  client_doc, policy["project_id"])
    if accepted is not None and digest != accepted:
        raise Blocked("GA4_APPROVAL_CHANGED")
    if runtime:
        gate.verify_runtime(approval)
    if leased:
        gate.verify_lease(root, digest)
    return policy, plan, approval, client_doc, digest


def run_once(root, expected):
    if CURRENT_PROFILE_GA4_RELEASED is not True:
        raise Blocked("CURRENT_PROFILE_GA4_NOT_RELEASED")
    with gate.live_attempt(root):
        return _run_once_in_attempt(root, expected)


def _run_once_in_attempt(root, expected):
    if CURRENT_PROFILE_GA4_RELEASED is not True:
        raise Blocked("CURRENT_PROFILE_GA4_NOT_RELEASED")
    if not owner_terminal_ready():
        raise Blocked("OWNER_INTERACTIVE_WINDOWS_TERMINAL_REQUIRED")
    gate.require_launcher()
    policy, plan, approval, client_doc, digest = checkpoint(root, expected, runtime=True)
    # The signed approval, including identity and runtime, is the owner consent
    # digest. The old policy-only preview digest is never sufficient for a run.
    with gate.single_run(root, digest):
        def check(*, runtime=False):
            return checkpoint(root, expected, accepted=digest, runtime=runtime, leased=True)
        check()
        print("One-time GA4 report: property " + plan.target + ", " + plan.start + " to " + plan.end)
        print("Same-user process isolation is NOT provided. Analytics read-only + OpenID and primary email identity (not stored); no persistent tokens.")
        if input("Enter READ " + digest + " or Enter to cancel: ") != "READ " + digest:
            raise Blocked("OWNER_CONSENT_DENIED")
        check()
        client = client_doc["installed"]
        nonce = secrets.token_urlsafe(32)
        opener = build_opener(ProxyHandler({}), transport.NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
        code, verifier, redirect = get_code(client, SCOPE, nonce)
        check()
        body = urlencode({"client_id": client["client_id"], "client_secret": client["client_secret"],
                          "code": code, "code_verifier": verifier, "redirect_uri": redirect,
                          "grant_type": "authorization_code"}).encode("ascii")
        response = request_json(opener, Request(TOKEN_URL, data=body, method="POST",
                                headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}))
        token, identity = token_grant(response, SCOPE)
        del response, body, code, verifier, client_doc
        check()
        gate.verify_google_grant(opener, identity, token, client["client_id"], nonce, approval["subject_sha256"])
        del identity, client, nonce
        policy, plan, _, _, _ = check(runtime=True)
        transport.verify_fixed_plan(plan)
        req = Request(plan.url, data=canonical(plan.body), method="POST",
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json"})
        data = request_json(opener, req, timeout=30)
        del req, token
        check()
        summary = summarize_report(plan, data, policy["reporting_timezone"])
        del data
        check(runtime=True)
    # No report output before the stop is restored and the consumed record is
    # checked. The generic transport gates remain disabled.
    gate.audit_profile(root)
    gate.verify_lease(root, digest)
    gate.verify_runtime(approval)
    if not stop_requested(root / "clients.json"):
        raise Blocked("GA4_STOP_REARM_FAILED")
    return {"status": "OWNER_GA4_REPORT_NOT_INDEPENDENT_QA", "scope_sha256": digest,
            "summary": summary, "tokens_persisted": False, "live_write_allowed": False,
            "same_user_process_isolation": "NOT_PROVIDED"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="blocked in this review candidate")
    mode.add_argument("--runtime-review", help="offline inventory for independently reviewed exact commit")
    mode.add_argument("--owner-release-check", nargs="?", const=True, metavar="COMMIT",
                      help="read-only code QA; defaults to exact detached HEAD; never releases")
    mode.add_argument("--owner-consent", metavar="COMMIT", help="local owner consent preparation; never releases")
    args = parser.parse_args()
    try:
        if args.owner_release_check is not None or args.owner_consent is not None:
            from . import ga4_owner_release as owner
            gate.require_launcher()
            if args.owner_release_check is not None:
                commit = None if args.owner_release_check is True else args.owner_release_check
                result = owner.preparation_status(commit)
                print(json.dumps(result, sort_keys=True))
                return 0 if result["automated_code_qa"] == "PASS" else 2
            owner.commit_id(args.owner_consent)
            result = owner.confirm_owner(profile_root(), args.owner_consent)
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.runtime_review is not None:
            if not re.fullmatch(r"[a-f0-9]{40}", args.runtime_review):
                raise Blocked("EXACT_COMMIT_REQUIRED")
            print(json.dumps({"status": "RUNTIME_INVENTORY_ONLY", "runtime_sha256": gate.runtime_digest(args.runtime_review),
                              "independent_runtime_acceptance": "NOT_RUN", "release": "BLOCKED"}, sort_keys=True))
            return 0
        if args.run and not CURRENT_PROFILE_GA4_RELEASED:
            raise Blocked("CURRENT_PROFILE_GA4_NOT_RELEASED")
        root = profile_root()
        if args.run:
            # The outer boundary includes policy read/preview and every
            # pre-lease check. The stop is restored before any result is printed.
            with gate.live_attempt(root):
                policy = read_local(root / POLICY_NAME)
                result = preview(policy)
                result = _run_once_in_attempt(root, result["scope_sha256"])
        else:
            policy = read_local(root / POLICY_NAME)
            result = preview(policy)
        print(json.dumps(result, sort_keys=True))
        return 0
    except HTTPError as exc:
        code = exc.code
        exc.close()
        print(json.dumps({"status": {401: "AUTH_EXPIRED", 403: "ACCESS_DENIED", 429: "QUOTA_EXCEEDED"}.get(code, "PROVIDER_HTTP_ERROR")}))
    except (URLError, TimeoutError, OSError):
        print('{"status":"NETWORK_OR_LOCAL_ERROR"}')
    except Blocked as exc:
        # Existing helpers use only sanitized codes; do not print unknown exceptions.
        code = str(exc)
        print(json.dumps({"status": code if re.fullmatch(r"[A-Z0-9_]{1,80}", code) else "PILOT_BLOCKED"}))
    except KeyboardInterrupt:
        print('{"status":"CANCELLED"}')
    except Exception:
        print('{"status":"PILOT_BLOCKED"}')
    return 2


if __name__ == "__main__":
    sys.exit(main())
