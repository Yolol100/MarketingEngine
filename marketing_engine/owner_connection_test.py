"""Owner-operated one-shot diagnostic, not a released engine transport.

No persistent tokens, no refresh grant, no customer report, no Ads or writes.
Only run in the owner's interactive terminal with a reviewed code checkout.
The engine's STOP_ALL_READS.flag and real-transport gate remain untouched.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import sys
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from .core import Blocked, private_path, unique_pairs
from .preflight import AUTH, inspect_desktop_client, read_private_json
from .transport import NoRedirect

# Deliberately not arbitrary URLs, scopes, property IDs or operations.
CHECKS = (
    ("analytics_admin", AUTH["ga4"][1],
     "https://analyticsadmin.googleapis.com/v1beta/accounts?pageSize=1&fields=nextPageToken"),
    ("tag_manager", AUTH["gtm"][1],
     "https://tagmanager.googleapis.com/tagmanager/v2/accounts?fields=nextPageToken"),
    ("search_console", AUTH["gsc"][1],
     "https://www.googleapis.com/webmasters/v3/sites?fields=siteEntry%28permissionLevel%29"),
)
SCOPES = frozenset(scope for _, scope, _ in CHECKS)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
MAX_BODY = 256 * 1024


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")


def authorization_url(client, redirect, state, verifier):
    return AUTH_URL + "?" + urlencode({
        "client_id": client["client_id"],
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(sorted(SCOPES)),
        "state": state,
        "code_challenge": challenge(verifier),
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account consent",
    })


def parse_callback(path, expected_state):
    """Never return an unvalidated code or reflect input in the browser."""
    if not isinstance(path, str) or len(path) > 8192:
        return None
    try:
        u = urlsplit(path)
        if u.scheme or u.netloc or u.fragment or u.path != "/":
            return None
        q = parse_qs(u.query, keep_blank_values=True, max_num_fields=12)
        if any(len(v) != 1 for v in q.values()):
            return None
        state = q.get("state", [""])[0]
        if not hmac.compare_digest(state.encode("utf-8"), expected_state.encode("utf-8")):
            return None
        if "error" in q:
            return ("denied", None)
        code = q.get("code", [""])[0]
        if not re.fullmatch(r"[!-~]{1,4096}", code):
            return None
        return ("accepted", code)
    except (ValueError, UnicodeError):
        return None


class CallbackServer(HTTPServer):
    allow_reuse_address = False
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(3)
        return sock, addr

    def handle_error(self, request, client_address):
        # Base implementation logs tracebacks; do not log callback input.
        pass


class CallbackHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        host = "127.0.0.1:" + str(self.server.server_port)
        outcome = None
        if self.headers.get_all("Host") == [host]:
            outcome = parse_callback(self.path, self.server.expected_state)
        if outcome and self.server.outcome is None:
            self.server.outcome = outcome
        body = (b"Authorization response received. Close this tab and return to MarketingEngine."
                if outcome else b"Not a valid authorization response.")
        self.send_response(200 if outcome else 400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def get_code(client):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    with CallbackServer(("127.0.0.1", 0), CallbackHandler) as server:
        redirect = "http://127.0.0.1:" + str(server.server_port) + "/"
        server.expected_state = state
        server.outcome = None
        server.timeout = 0.5
        url = authorization_url(client, redirect, state, verifier)
        if not webbrowser.open(url, new=2):
            raise Blocked("OWNER_BROWSER_UNAVAILABLE")
        print("Choose the authorized Google account and review the three read-only permissions.", flush=True)
        end = time.monotonic() + 180
        while server.outcome is None and time.monotonic() < end:
            server.handle_request()
        if server.outcome is None:
            raise Blocked("OWNER_CONSENT_TIMEOUT")
        if server.outcome[0] != "accepted":
            raise Blocked("OWNER_CONSENT_DENIED")
        return server.outcome[1], verifier, redirect


def token_grant(data):
    if not isinstance(data, dict) or "error" in data or "refresh_token" in data:
        raise Blocked("UNEXPECTED_TOKEN_RESPONSE")
    token = data.get("access_token")
    scope = data.get("scope")
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{8,4096}", token):
        raise Blocked("INVALID_ACCESS_TOKEN")
    if not isinstance(scope, str) or not scope.strip() or len(scope) > 4096:
        raise Blocked("GRANTED_SCOPES_UNVERIFIED")
    granted = frozenset(scope.split())
    if not granted or not granted <= SCOPES or str(data.get("token_type", "")).lower() != "bearer":
        raise Blocked("UNEXPECTED_GRANTED_SCOPES")
    return token, granted


def request_json(opener, request):
    with opener.open(request, timeout=15) as response:
        if response.status != 200:
            raise Blocked("NON_200_RESPONSE")
        content = response.read(MAX_BODY + 1)
        if len(content) > MAX_BODY:
            raise Blocked("RESPONSE_TOO_LARGE")
        data = json.loads(content, object_pairs_hook=unique_pairs)
        if not isinstance(data, dict) or "error" in data:
            raise Blocked("UNEXPECTED_RESPONSE")
        return data


def probe(opener, client, code, verifier, redirect):
    body = urlencode({
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "code": code, "code_verifier": verifier, "redirect_uri": redirect,
        "grant_type": "authorization_code",
    }).encode("ascii")
    reply = request_json(opener, Request(TOKEN_URL, data=body, method="POST",
                         headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}))
    token, granted = token_grant(reply)
    results = {}
    for name, scope, url in CHECKS:
        if scope not in granted:
            results[name] = "NOT_GRANTED"
            continue
        try:
            request_json(opener, Request(url, method="GET", headers={
                "Authorization": "Bearer " + token, "Accept": "application/json"}))
            results[name] = "HTTP_200"
        except HTTPError as exc:
            # Never return provider error bodies or URLs.
            results[name] = "HTTP_" + str(exc.code) if exc.code in (400, 401, 403, 404, 429, 500, 502, 503) else "HTTP_ERROR"
            exc.close()
        except Exception:
            results[name] = "BLOCKED_OR_UNAVAILABLE"
    return results


def execute(client, opener=None, code_flow=get_code):
    if opener is None:
        opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    code, verifier, redirect = code_flow(client)
    return probe(opener, client, code, verifier, redirect)


def receipt(results, status):
    return {
        "schema_version": 1, "kind": "OWNER_DIAGNOSTIC_ONLY", "status": status,
        "utc": datetime.now(timezone.utc).isoformat(),
        "provider_checks": results, "provider_customer_target_verified": False,
        "customer_reports_read": False, "tokens_persisted": False,
        "google_ads": "NOT_RUN", "analytics_data": "NOT_RUN", "pagespeed": "NOT_RUN", "crux": "NOT_RUN",
        "same_user_process_isolation": "NOT_PROVIDED",
        "independent_qa": "NOT_RUN", "live_read_released": False, "live_write_allowed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    if sys.platform != "win32" or not sys.stdin.isatty() or not sys.stdout.isatty():
        print("OWNER_INTERACTIVE_WINDOWS_TERMINAL_REQUIRED")
        return 2
    root = private_path(Path(os.environ["LOCALAPPDATA"]) / "Webactueel" / "MarketingEngine")
    # Exact local owner-created directory, not an arbitrary path supplied by an agent.
    data = read_private_json(root / "oauth-desktop.json")
    inspect_desktop_client(data, args.project)
    print("One-time owner diagnostic: Analytics Admin, Tag Manager, Search Console.")
    print("No reporting data, no Ads access, no refresh token or saved access token.")
    print("This is not process isolation. The engine remains disabled for live reads and writes.")
    if input("Type TEST READONLY to authorize the three read-only checks, or Enter to cancel: ") != "TEST READONLY":
        print("CANCELLED")
        return 1
    checks = {}
    status = "NOT_RUN"
    try:
        checks = execute(data["installed"])
        status = "THREE_HTTP_200" if all(checks.get(n) == "HTTP_200" for n, _, _ in CHECKS) else "PARTIAL_OR_BLOCKED"
    except HTTPError as exc:
        exc.close()
        status = "AUTH_HTTP_ERROR"
    except Blocked as exc:
        status = str(exc) if str(exc) in ("OWNER_BROWSER_UNAVAILABLE", "OWNER_CONSENT_TIMEOUT", "OWNER_CONSENT_DENIED", "UNEXPECTED_GRANTED_SCOPES", "GRANTED_SCOPES_UNVERIFIED") else "BLOCKED"
    except Exception:
        status = "BLOCKED_OR_UNAVAILABLE"
    result = receipt(checks, status)
    # Nonsecret, create-only receipt; no raw provider bodies or account identifiers.
    path = root / ("owner-connection-test-" + secrets.token_hex(12) + ".json")
    with path.open("x", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True)
    print(json.dumps(result, sort_keys=True), flush=True)
    return 0 if status == "THREE_HTTP_200" else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("CANCELLED")
        sys.exit(1)
    except Exception:
        print("OWNER_DIAGNOSTIC_BLOCKED")
        sys.exit(2)
