"""Review candidate: private, signed, exact-runtime, one-shot GA4 release checks.

No signer, trusted production reviewer key, or release action is supplied.
The trust anchor must be provisioned by a separate reviewed release.
"""
import base64
from contextlib import contextmanager
import hashlib
import hmac
import importlib.metadata
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import subprocess
import sys
import time
import webbrowser
from urllib.parse import urlencode
from urllib.request import Request

from .core import Blocked, CANCEL, ROOT, bounded_json_loads, canonical, private_path, sha, stop_requested
from .owner_connection_test import AUTH_URL, CallbackHandler, CallbackServer, challenge, request_json
from .preflight import AUTH, inspect_desktop_client

APPROVAL_NAME = "ga4-release.json"
LEASE_NAME = "ga4-pilot.consumed"
ATTEMPT_NAME = "ga4-pilot.attempted"
# No key may be supplied by the local envelope, CLI, or environment.
TRUSTED_REVIEWER_KEY = None
AUTH_SCOPES = frozenset({"openid", "email", AUTH["ga4"][1]})
# Google may return the URI alias for the same primary-email permission.
# No profile, Gmail, or write scopes are accepted.
EMAIL_SCOPE_ALIAS = "https://www.googleapis.com/auth/userinfo.email"
DISCOVERY = "https://accounts.google.com/.well-known/openid-configuration"
JWKS = "https://www.googleapis.com/oauth2/v3/certs"
TOKEN_URL = "https://oauth2.googleapis.com/token"
HEX64 = re.compile(r"[a-f0-9]{64}")
FIELDS = {
    "schema_version", "approval_id", "scope_sha256", "config_sha256",
    "oauth_client_sha256", "oauth_document_sha256", "project_evidence_sha256",
    "project_id", "project_number",
    "subject_sha256", "principal_evidence_sha256", "review_evidence_sha256",
    "commit", "runtime_sha256", "issued_at", "expires_at", "identity_scope_approved",
    "same_user_risk_accepted", "max_reports", "signature_b64",
}


def require(ok, code):
    if not ok:
        raise Blocked(code)


def digest_text(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def subject_digest(sub):
    require(isinstance(sub, str) and re.fullmatch(r"[!-~]{1,255}", sub), "OIDC_SUBJECT_INVALID")
    return sha({"iss": "https://accounts.google.com", "sub": sub})


def verify_approval(approval, scope_digest, config, client_doc, project, *, now=None):
    """Signature proves a pinned reviewer's assertion, not independent evidence by itself."""
    require(type(TRUSTED_REVIEWER_KEY) is bytes and len(TRUSTED_REVIEWER_KEY) == 32,
            "GA4_TRUST_ANCHOR_NOT_PROVISIONED")
    require(isinstance(approval, dict) and set(approval) == FIELDS and
            type(approval["schema_version"]) is int and approval["schema_version"] == 2,
            "GA4_APPROVAL_INVALID")
    for name in FIELDS:
        if name.endswith("_sha256"):
            require(isinstance(approval[name], str) and HEX64.fullmatch(approval[name]),
                    "GA4_APPROVAL_INVALID")
    require(isinstance(approval["commit"], str) and re.fullmatch(r"[a-f0-9]{40}", approval["commit"]) and
            isinstance(approval["approval_id"], str) and re.fullmatch(r"[a-f0-9]{32}", approval["approval_id"]),
            "GA4_APPROVAL_INVALID")
    number = approval["project_number"]
    require(isinstance(approval["project_id"], str)
            and isinstance(number, str) and re.fullmatch(r"[1-9][0-9]{0,18}", number)
            and int(number) <= 9223372036854775807, "GA4_PROJECT_EVIDENCE_INVALID")
    require(approval["identity_scope_approved"] is True and approval["same_user_risk_accepted"] is True
            and type(approval["max_reports"]) is int and approval["max_reports"] == 1,
            "GA4_APPROVAL_SCOPE_INVALID")
    issued, expires = approval["issued_at"], approval["expires_at"]
    now = int(time.time()) if now is None else now
    require(type(issued) is int and type(expires) is int and type(now) is int
            and issued <= now < expires and 0 < expires - issued <= 1800, "GA4_APPROVAL_EXPIRED")
    require(isinstance(approval["signature_b64"], str) and
            re.fullmatch(r"[A-Za-z0-9+/]{86}==", approval["signature_b64"]), "GA4_APPROVAL_SIGNATURE_INVALID")
    body = {k: v for k, v in approval.items() if k != "signature_b64"}
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Blocked("GA4_CRYPTO_UNAVAILABLE") from None
    try:
        signature = base64.b64decode(approval["signature_b64"], validate=True)
        require(base64.b64encode(signature).decode("ascii") == approval["signature_b64"],
                "GA4_APPROVAL_SIGNATURE_INVALID")
        Ed25519PublicKey.from_public_bytes(TRUSTED_REVIEWER_KEY).verify(signature, canonical(body))
    except (ValueError, InvalidSignature):
        raise Blocked("GA4_APPROVAL_SIGNATURE_INVALID") from None
    inspect_desktop_client(client_doc, project)
    require(approval["scope_sha256"] == scope_digest and approval["config_sha256"] == sha(config),
            "GA4_APPROVAL_SCOPE_MISMATCH")
    client_id = client_doc["installed"]["client_id"]
    require(approval["oauth_client_sha256"] == digest_text(client_id)
            and approval["oauth_document_sha256"] == sha(client_doc), "GA4_OAUTH_CLIENT_MISMATCH")
    # Explicit, signed Console observations bind the independent reviewer's
    # association to this exact project and client. For this restricted desktop
    # format, also require the observed numeric prefix to agree. A prefix alone
    # never establishes Google-side provenance or replaces the trusted signature.
    require(approval["project_id"] == project
            and client_id.split("-", 1)[0] == number, "GA4_PROJECT_ASSOCIATION_MISMATCH")
    return sha(approval)


def local_path(path, *, directory=False, system_binary=False):
    """Reject reparse points, nonregular files and hardlinks in runtime inputs."""
    path = Path(path).absolute()
    for part in (path, *path.parents):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                "GA4_RUNTIME_REPARSE_BLOCKED")
    info = path.lstat()
    if directory:
        require(stat.S_ISDIR(info.st_mode), "GA4_RUNTIME_DIRECTORY_REQUIRED")
    else:
        require(stat.S_ISREG(info.st_mode) and (info.st_nlink == 1 or system_binary), "GA4_RUNTIME_FILE_INVALID")
    return path


def powershell_executable():
    require(sys.platform == "win32", "GA4_WINDOWS_REQUIRED")
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
    require(0 < size < len(buf), "GA4_SYSTEM_DIRECTORY_UNAVAILABLE")
    return local_path(Path(buf.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe", system_binary=True)


def audit_profile(root, *, prepared_only=False):
    root = private_path(root)
    require(root.is_dir(), "GA4_PRIVATE_ROOT_INVALID")
    names = ["clients.json", "ga4-pilot.json", "oauth-desktop.json"]
    if not prepared_only:
        names.append(APPROVAL_NAME)
    for name in (CANCEL, ATTEMPT_NAME, LEASE_NAME):
        # lstat includes dangling/reparse entries; they must not be ignored.
        try:
            (root / name).lstat()
        except FileNotFoundError:
            continue
        names.append(name)
    for name in names:
        p = private_path(root / name)
        require(p.is_file() and p.stat().st_nlink == 1, "GA4_PRIVATE_FILE_INVALID")
    args = [str(powershell_executable()), "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
            str(local_path(ROOT / "scripts" / "windows-ga4-acl.ps1")), "-Root", str(root)]
    if prepared_only:
        args.append("-PreparedOnly")
    try:
        r = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise Blocked("GA4_OPERATIONAL_ACL_BLOCKED") from None
    require(r.returncode == 0 and r.stdout.strip() == b"GA4_PRIVATE_ACL_PASS" and not r.stderr.strip(),
            "GA4_OPERATIONAL_ACL_BLOCKED")


def launcher_layout():
    require(sys.platform == "win32" and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 11) and struct.calcsize("P") == 8
            and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode,
            "GA4_EXACT_LAUNCHER_REQUIRED")
    exe = local_path(sys.executable)
    base = local_path(sys.base_prefix, directory=True)
    venv = local_path(exe.parent.parent, directory=True)
    require(exe.name.lower() == "python.exe" and exe.parent.name.lower() == "scripts"
            and venv != base, "GA4_PINNED_VENV_REQUIRED")
    local_path(venv / "pyvenv.cfg")
    site = local_path(venv / "Lib" / "site-packages", directory=True)
    local_path(ROOT, directory=True)
    return exe, base, venv, site, [
        str(base / "python311.zip"), str(base / "DLLs"), str(base / "Lib"), str(base),
        str(ROOT), str(site),
    ]


def require_launcher():
    from __main__ import __file__ as main_file
    exe, base, venv, site, expected = launcher_layout()
    require(Path(main_file).absolute() == ROOT / "scripts" / "ga4_pilot_launcher.py"
            and sys.path == expected, "GA4_EXACT_LAUNCHER_REQUIRED")
    return exe, base, venv, site


def inventory_digest(entries):
    """Exact inventory of permitted runtime trees; no raw paths or hashes are printed."""
    out = hashlib.sha256()
    count = total = 0
    for label, root, exclude in entries:
        root = Path(root)
        out.update(canonical([label, str(root)]))
        def visit(p, relative):
            nonlocal count, total
            info = p.lstat()
            require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                    "GA4_RUNTIME_REPARSE_BLOCKED")
            if stat.S_ISDIR(info.st_mode):
                out.update(canonical(["dir", relative]))
                for child in sorted(p.iterdir(), key=lambda c: c.name):
                    rel = (relative + "/" if relative else "") + child.name
                    if rel not in exclude:
                        visit(child, rel)
            else:
                require(stat.S_ISREG(info.st_mode) and (info.st_nlink == 1 or (label == "powershell" and relative == "")), "GA4_RUNTIME_FILE_INVALID")
                count += 1
                total += info.st_size
                require(count <= 100000 and total <= 2 * 1024**3, "GA4_RUNTIME_INVENTORY_LIMIT")
                h = hashlib.sha256()
                with p.open("rb") as f:
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(block)
                require(p.stat().st_size == info.st_size, "GA4_RUNTIME_DRIFT")
                out.update(canonical(["file", relative, info.st_size, h.hexdigest()]))
        visit(root, "")
    return out.hexdigest()


def runtime_digest(commit):
    exe, base, venv, site = require_launcher()
    # A detached reviewed checkout and independently signed complete content
    # inventory are required. HEAD text alone is not proof of a clean tree.
    head = local_path(ROOT / ".git" / "HEAD")
    require(head.stat().st_size <= 100 and head.read_text(encoding="ascii").strip() == commit,
            "GA4_RUNTIME_COMMIT_MISMATCH")
    for package, version in (("cryptography", "50.0.2"), ("cffi", "2.1.1"), ("pycparser", "3.12"),
                             ("playwright", "1.65.2"), ("greenlet", "3.5.6")):
        require(importlib.metadata.version(package) == version, "GA4_RUNTIME_DEPENDENCY_MISMATCH")
    # Source root must not contain a venv. All runtime-loadable files, including
    # bytecode, are bound; no untracked/ignored source is exempt except Git metadata.
    runtime = inventory_digest([
        ("source", ROOT, {".git"}),
        ("base", base, {"Lib/site-packages"}),
        ("venv", venv, set()),
        ("powershell", powershell_executable(), set()),
    ])
    return sha({"commit": commit, "inventory": runtime, "python": str(exe),
                "python_version": list(sys.version_info[:3]), "sys_path": sys.path})


def verify_runtime(approval):
    require(runtime_digest(approval["commit"]) == approval["runtime_sha256"], "GA4_RUNTIME_DRIFT")


def rearm_stop(root):
    # Never delete or overwrite an operator stop, including malformed entries.
    root = private_path(root)
    if stop_requested(root / "clients.json"):
        return
    try:
        path = private_path(root / CANCEL, must_exist=False)
    except Blocked:
        if stop_requested(root / "clients.json"):
            return
        raise
    try:
        with path.open("xb") as f:
            f.write(b"GA4_ONE_SHOT_STOPPED\n")
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        pass
    except OSError:
        if not stop_requested(root / "clients.json"):
            raise Blocked("GA4_STOP_REARM_FAILED") from None
    require(stop_requested(root / "clients.json"), "GA4_STOP_REARM_FAILED")


@contextmanager
def live_attempt(root):
    """Re-arm an operator-removed stop around every live preflight and run step."""
    root = private_path(root)
    require(root.is_dir(), "GA4_PRIVATE_ROOT_INVALID")
    # A stop already present at entry is an explicit operator decision. Do not
    # touch it or proceed. Only a previously absent marker is re-armed on exit.
    require(not stop_requested(root / "clients.json"), "READS_STOPPED")
    # Reserve the attempt before any policy or approval read. Even a partial
    # file left by a hard kill is evidence of a consumed attempt. Never
    # automatically clear it, including when no OAuth lease was acquired.
    try:
        try:
            handle = (root / ATTEMPT_NAME).open("xb")
        except FileExistsError:
            raise Blocked("GA4_ATTEMPT_ALREADY_CONSUMED") from None
        with handle:
            handle.write(b"GA4_ATTEMPT_STARTED\n")
            handle.flush()
            os.fsync(handle.fileno())
        yield
    finally:
        rearm_stop(root)


def verify_lease(root, digest):
    p = private_path(Path(root) / LEASE_NAME)
    require(p.is_file() and p.stat().st_nlink == 1 and p.stat().st_size == 65
            and p.read_bytes() == (digest + "\n").encode("ascii"), "GA4_LEASE_CHANGED")


@contextmanager
def single_run(root, digest):
    require(isinstance(digest, str) and HEX64.fullmatch(digest), "GA4_LEASE_INVALID")
    root = private_path(root)
    require(not stop_requested(root / "clients.json"), "READS_STOPPED")
    path = root / LEASE_NAME
    # Permanent, exclusive reservation before any OAuth call. Never clear it
    # automatically. If killed, even an incomplete file prevents another run.
    try:
        handle = path.open("xb")
    except FileExistsError:
        raise Blocked("GA4_ALREADY_CONSUMED") from None
    try:
        with handle:
            handle.write((digest + "\n").encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        verify_lease(root, digest)
        yield
    finally:
        rearm_stop(root)


def get_code(client, scopes, nonce, *, checkpoint=None):
    require(frozenset(scopes) == AUTH_SCOPES and isinstance(nonce, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce), "GA4_OIDC_SCOPE_INVALID")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    with CallbackServer(("127.0.0.1", 0), CallbackHandler) as server:
        redirect = "http://127.0.0.1:" + str(server.server_port) + "/"
        server.expected_state, server.outcome, server.timeout = state, None, 0.5
        url = AUTH_URL + "?" + urlencode({
            "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": "openid email " + AUTH["ga4"][1], "include_granted_scopes": "false",
            "state": state, "nonce": nonce, "code_challenge": challenge(verifier),
            "code_challenge_method": "S256", "access_type": "online", "prompt": "select_account consent",
        })
        if checkpoint is not None:
            checkpoint()
        require(webbrowser.open(url, new=2), "OWNER_BROWSER_UNAVAILABLE")
        end = time.monotonic() + 180
        while server.outcome is None and time.monotonic() < end:
            if checkpoint is not None:
                checkpoint()
            server.handle_request()
        if checkpoint is not None:
            checkpoint()
        require(server.outcome is not None, "OWNER_CONSENT_TIMEOUT")
        require(server.outcome[0] == "accepted", "OWNER_CONSENT_DENIED")
        return server.outcome[1], verifier, redirect


def token_grant(data, scopes):
    require(isinstance(data, dict) and "error" not in data, "UNEXPECTED_TOKEN_RESPONSE")
    data.pop("refresh_token", None)
    data.pop("refresh_token_expires_in", None)
    token, identity, scope = data.get("access_token"), data.get("id_token"), data.get("scope")
    require(isinstance(token, str) and re.fullmatch(r"[!-~]{8,4096}", token)
            and isinstance(identity, str) and len(identity) <= 16384, "GA4_TOKEN_INVALID")
    require(isinstance(scope, str) and len(scope) <= 4096, "UNEXPECTED_GRANTED_SCOPES")
    granted = frozenset("email" if item == EMAIL_SCOPE_ALIAS else item for item in scope.split())
    require(granted == AUTH_SCOPES and frozenset(scopes) == AUTH_SCOPES
            and str(data.get("token_type", "")).lower() == "bearer", "UNEXPECTED_GRANTED_SCOPES")
    return token, identity


def b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def unb64(text):
    require(isinstance(text, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,16384}", text),
            "OIDC_ENCODING_INVALID")
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise Blocked("OIDC_ENCODING_INVALID") from None
    require(b64url(raw) == text, "OIDC_ENCODING_INVALID")
    return raw


def json_part(encoded):
    try:
        out = bounded_json_loads(unb64(encoded))
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("OIDC_JSON_INVALID") from None
    require(isinstance(out, dict), "OIDC_JSON_INVALID")
    return out


def verify_id_token(identity, token, client_id, nonce, expected_subject, jwks, *, now=None):
    """Strict RS256 verification using pinned crypto and Google discovery keys."""
    require(isinstance(identity, str) and len(identity) <= 16384 and identity.count(".") == 2,
            "OIDC_TOKEN_INVALID")
    head, payload, sig = identity.split(".")
    header, claims = json_part(head), json_part(payload)
    require(set(header) <= {"alg", "kid", "typ"} and header.get("alg") == "RS256"
            and header.get("typ", "JWT") == "JWT"
            and isinstance(header.get("kid"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", header["kid"]),
            "OIDC_HEADER_INVALID")
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    require(isinstance(keys, list) and 1 <= len(keys) <= 16 and all(isinstance(k, dict) for k in keys),
            "OIDC_KEYS_INVALID")
    matches = [k for k in keys if k.get("kid") == header["kid"]]
    require(len(matches) == 1, "OIDC_KEY_UNVERIFIED")
    key = matches[0]
    require(key.get("kty") == "RSA" and key.get("alg") == "RS256" and key.get("use") == "sig",
            "OIDC_KEY_INVALID")
    n, e = int.from_bytes(unb64(key.get("n")), "big"), int.from_bytes(unb64(key.get("e")), "big")
    require(2048 <= n.bit_length() <= 4096 and e == 65537, "OIDC_KEY_INVALID")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
    except ImportError:
        raise Blocked("GA4_CRYPTO_UNAVAILABLE") from None
    try:
        rsa.RSAPublicNumbers(e, n).public_key().verify(unb64(sig), (head + "." + payload).encode("ascii"),
                                                      padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError):
        raise Blocked("OIDC_SIGNATURE_INVALID") from None
    now = int(time.time()) if now is None else now
    iat, exp = claims.get("iat"), claims.get("exp")
    require(claims.get("iss") in ("https://accounts.google.com", "accounts.google.com")
            and claims.get("aud") == client_id and claims.get("azp", client_id) == client_id
            and type(iat) is int and type(exp) is int and iat <= now + 30 and now < exp
            and 0 < exp - iat <= 7200 and iat >= now - 7200, "OIDC_CLAIMS_INVALID")
    require(isinstance(claims.get("nonce"), str) and hmac.compare_digest(claims["nonce"], nonce),
            "OIDC_NONCE_MISMATCH")
    at_hash = b64url(hashlib.sha256(token.encode("ascii")).digest()[:16])
    require(isinstance(claims.get("at_hash"), str) and hmac.compare_digest(claims["at_hash"], at_hash),
            "OIDC_ACCESS_TOKEN_MISMATCH")
    require(subject_digest(claims.get("sub")) == expected_subject, "OIDC_PRINCIPAL_MISMATCH")


def verify_google_grant(opener, identity, token, client_id, nonce, expected_subject, *, checkpoint=None):
    # No credential in discovery/key requests. No tokeninfo, no arbitrary endpoints.
    if checkpoint is not None:
        checkpoint()
    discovery = request_json(opener, Request(DISCOVERY, headers={"Accept": "application/json"}))
    require(discovery.get("issuer") == "https://accounts.google.com"
            and discovery.get("authorization_endpoint") == AUTH_URL
            and discovery.get("token_endpoint") == TOKEN_URL and discovery.get("jwks_uri") == JWKS,
            "OIDC_DISCOVERY_MISMATCH")
    if checkpoint is not None:
        checkpoint()
    keys = request_json(opener, Request(JWKS, headers={"Accept": "application/json"}))
    if checkpoint is not None:
        checkpoint()
    verify_id_token(identity, token, client_id, nonce, expected_subject, keys)
