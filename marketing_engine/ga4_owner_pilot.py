"""Owner-operated authorization candidate, strictly offline; no live transport.

The owner risk record is not a release or an authorization. This route prepares
a fresh, exact-scope challenge without a reviewer signature. The legacy
signed route remains disabled. No function in this module clears a stop.
"""
from contextlib import contextmanager
import hashlib
import hmac
import importlib.metadata
import os
from pathlib import Path
import re
import secrets
import ssl
import struct
import sys
import time

from . import current_profile_ga4 as pilot, ga4_owner_release as qa
from . import ga4_release_guard as gate, provider_validation, transport
from .core import Blocked, ROOT, bounded_json_loads, load_config, private_path, read_private_input, sha, stop_requested

BINDING_NAME = "ga4-owner-pilot-scope.json"
REPORT_NAME = "ga4-pilot.report-started"
MODE = "OWNER_PILOT_PREPARATION_ONLY"
OWNER_PILOT_LIVE_RELEASED = False
RISK_PATTERN = re.compile(r"ga4-same-user-risk-acceptance-[0-9]{8}\.json")


def need(condition, code):
    if not condition:
        raise Blocked(code)


def private_document(root, name):
    _, raw = read_private_input(Path(root) / name, 65536, "OWNER_PRIVATE_DOCUMENT_INVALID")
    try:
        data = bounded_json_loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("OWNER_PRIVATE_DOCUMENT_INVALID") from None
    need(type(data) is dict, "OWNER_PRIVATE_DOCUMENT_INVALID")
    return data, hashlib.sha256(raw).hexdigest()


def check_risk(root, binding):
    need(type(binding) is dict and set(binding) == {
        "schema_version", "record_type", "risk_file", "risk_sha256",
        "scope_sha256", "config_sha256", "oauth_document_sha256"
    } and type(binding["schema_version"]) is int and binding["schema_version"] == 1
        and binding["record_type"] == "SCOPE_BINDING_ONLY_NOT_RELEASE"
        and isinstance(binding["risk_file"], str)
        and RISK_PATTERN.fullmatch(binding["risk_file"]), "OWNER_SCOPE_BINDING_INVALID")
    for name in ("risk_sha256", "scope_sha256", "config_sha256", "oauth_document_sha256"):
        need(isinstance(binding[name], str) and gate.HEX64.fullmatch(binding[name]),
             "OWNER_SCOPE_BINDING_INVALID")
    risk, digest = private_document(root, binding["risk_file"])
    need(hmac.compare_digest(digest, binding["risk_sha256"])
        and type(risk.get("schema_version")) is int and risk["schema_version"] == 1
        and risk.get("record_type") == "RISK_ACCEPTANCE_ONLY_NOT_RELEASE"
        and risk.get("repository") == "Yolol100/MarketingEngine"
        and risk.get("same_user_process_memory_risk_accepted") is True
        and risk.get("same_user_isolation_provided") is False
        and risk.get("device") == "MSI"
        and isinstance(risk.get("candidate_commit"), str)
        and qa.HEX40.fullmatch(risk["candidate_commit"])
        and risk.get("technical_release") == "BLOCKED"
        and risk.get("oauth_authorized") is False
        and type(risk.get("max_reports")) is int and risk["max_reports"] == 1,
        "OWNER_RISK_ACCEPTANCE_INVALID")
    return digest


def require_launcher():
    from __main__ import __file__ as main_file
    need(sys.platform == "win32" and sys.implementation.name == "cpython"
        and sys.version_info[:3] == (3, 14, 10) and struct.calcsize("P") == 8
        and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode,
        "OWNER_PILOT_EXACT_LAUNCHER_REQUIRED")
    exe = gate.local_path(sys.executable)
    base = gate.local_path(sys.base_prefix, directory=True)
    venv = gate.local_path(exe.parent.parent, directory=True)
    site = gate.local_path(venv / "Lib" / "site-packages", directory=True)
    gate.local_path(venv / "pyvenv.cfg")
    need(exe.name.lower() == "python.exe" and exe.parent.name.lower() == "scripts"
         and venv != base and Path(main_file).absolute() == ROOT / "scripts" / "ga4_owner_pilot_launcher.py"
         and sys.path == [str(base / "python314.zip"), str(base / "DLLs"), str(base / "Lib"),
                          str(base), str(ROOT), str(site)], "OWNER_PILOT_EXACT_LAUNCHER_REQUIRED")
    return exe, base, venv


def verify_crypto_versions(tls_number, tls_text, crypto_number, crypto_text):
    """OpenSSL 3+ patch is in the fourth legacy Python tuple field.

    Exact numeric and textual checks are deliberately redundant. This
    describes the offline test runtime only, not security release approval.
    """
    need(tls_number == 0x30500090 and isinstance(tls_text, str)
         and tls_text.startswith("OpenSSL 3.5.9 ")
         and crypto_number == 0x40000030 and isinstance(crypto_text, str)
         and crypto_text.startswith("OpenSSL 4.0.3 "),
         "OWNER_PILOT_CRYPTO_RUNTIME_MISMATCH")


def runtime_digest(commit):
    exe, base, venv = require_launcher()
    need(qa.detached_commit() == commit, "OWNER_PILOT_RUNTIME_COMMIT_MISMATCH")
    for name, version in (("cryptography", "50.0.2"), ("cffi", "2.1.1"), ("pycparser", "3.12")):
        need(importlib.metadata.version(name) == version, "OWNER_PILOT_DEPENDENCY_MISMATCH")
    from cryptography.hazmat.backends.openssl.backend import backend
    verify_crypto_versions(ssl.OPENSSL_VERSION_NUMBER, ssl.OPENSSL_VERSION,
                           backend.openssl_version_number(), backend.openssl_version_text())
    inventory = gate.inventory_digest([
        ("source", ROOT, {".git"}), ("base", base, {"Lib/site-packages"}),
        ("venv", venv, set()), ("powershell", gate.powershell_executable(), set()),
    ])
    return sha({"commit": commit, "inventory": inventory, "python": str(exe),
                "python_version": list(sys.version_info[:3]), "sys_path": sys.path})


def absent(root, name):
    try:
        (root / name).lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def registry_scope_status(cfg, policy):
    """Report mapping consistency without changing the configured registry."""
    need(type(cfg) is dict and type(policy) is dict, "OWNER_PILOT_REGISTRY_INVALID")
    clients = cfg.get("clients")
    client, prop = policy.get("client"), policy.get("property_id")
    need(type(clients) is dict and isinstance(client, str)
         and isinstance(prop, str) and re.fullmatch(r"[1-9][0-9]{0,19}", prop),
         "OWNER_PILOT_REGISTRY_INVALID")
    for alias, mapping in clients.items():
        need(type(mapping) is dict, "OWNER_PILOT_REGISTRY_INVALID")
        target = mapping.get("ga4_property_id")
        if target is not None:
            need(isinstance(target, str) and re.fullmatch(r"[0-9]{1,20}", target),
                 "OWNER_PILOT_REGISTRY_INVALID")
            if alias != client:
                need(target.lstrip("0") != prop, "OWNER_PILOT_REGISTRY_CROSS_CLIENT")
    if client not in clients:
        return "SEPARATE_PILOT_ONLY"
    target = clients[client].get("ga4_property_id")
    if target is None:
        return "REGISTRY_GA4_NOT_CONFIGURED"
    need(target == prop, "OWNER_PILOT_REGISTRY_TARGET_MISMATCH")
    return "REGISTRY_TARGET_MATCHED"


def bound_context(root):
    """Read and bind private inputs; no stop transition or network call."""
    root = private_path(root)
    gate.audit_profile(root, prepared_only=True)
    path, cfg = load_config(root / "clients.json")
    need(cfg["live_reads_enabled"] is False, "OWNER_PILOT_GENERIC_TRANSPORT_ENABLED")
    binding, binding_hash = private_document(root, BINDING_NAME)
    risk_hash = check_risk(root, binding)
    policy = pilot.read_local(root / pilot.POLICY_NAME)
    plan, scope = pilot.build_scope(policy)
    registry_status = registry_scope_status(cfg, policy)
    doc = pilot.read_local(root / "oauth-desktop.json")
    gate.inspect_desktop_client(doc, policy["project_id"])
    need(binding["scope_sha256"] == scope and binding["config_sha256"] == sha(cfg)
         and binding["oauth_document_sha256"] == sha(doc), "OWNER_PILOT_SCOPE_DRIFT")
    return {"policy": policy, "plan": plan, "document": doc, "scope_sha256": scope,
            "binding_sha256": binding_hash, "risk_sha256": risk_hash,
            "config_sha256": sha(cfg), "oauth_document_sha256": sha(doc),
            "registry_scope_status": registry_status}


def snapshot(root, commit, evidence):
    need(evidence.get("commit") == commit and evidence.get("automated_code_qa") == "PASS"
         and evidence.get("review_policy") == "OWNER_CI_ONLY"
         and evidence.get("code_review") == "NOT_REQUIRED_OWNER_POLICY"
         and isinstance(evidence.get("evidence_sha256"), str)
         and gate.HEX64.fullmatch(evidence["evidence_sha256"]), "OWNER_PILOT_QA_NOT_CLEAR")
    need(not OWNER_PILOT_LIVE_RELEASED and not pilot.CURRENT_PROFILE_GA4_RELEASED
         and not transport.REAL_TRANSPORT_RELEASED and not provider_validation.VALIDATION_TRANSPORT_RELEASED,
         "OWNER_PILOT_PREPARATION_REQUIRES_DISABLED_RELEASE")
    root = private_path(root)
    gate.audit_profile(root, prepared_only=True)
    path, cfg = load_config(root / "clients.json")
    need(cfg["live_reads_enabled"] is False and stop_requested(path), "OWNER_PILOT_STOP_REQUIRED")
    need(all(absent(root, name) for name in (gate.APPROVAL_NAME, gate.ATTEMPT_NAME,
                                            gate.LEASE_NAME, REPORT_NAME)), "OWNER_PILOT_ALREADY_USED")
    ctx = bound_context(root)
    # Neither binding nor risk document is a grant.
    return {"mode": MODE, "commit": commit, "qa_sha256": evidence["evidence_sha256"],
            "runtime_sha256": runtime_digest(commit), "scope_sha256": ctx["scope_sha256"],
            "binding_sha256": ctx["binding_sha256"], "risk_sha256": ctx["risk_sha256"],
            "policy": ctx["policy"], "metrics": list(pilot.METRICS), "scopes": sorted(pilot.SCOPE),
            "max_reports": 1, "technical_release": "BLOCKED",
            "provider_project_principal_binding": "NOT_RUN",
            "registry_scope_status": ctx["registry_scope_status"]}


def challenge(snap, now=None):
    now = int(time.time()) if now is None else now
    need(type(now) is int and snap.get("mode") == MODE and snap.get("max_reports") == 1
         and snap.get("technical_release") == "BLOCKED", "OWNER_PILOT_INTENT_INVALID")
    return {"snapshot": snap, "nonce": secrets.token_hex(32), "issued_at": now, "expires_at": now + 300}


def verify_confirmation(intent, response, current, now=None):
    now = int(time.time()) if now is None else now
    need(type(intent) is dict and set(intent) == {"snapshot", "nonce", "issued_at", "expires_at"}
         and isinstance(intent["nonce"], str) and re.fullmatch(r"[a-f0-9]{64}", intent["nonce"])
         and type(intent["issued_at"]) is int and type(intent["expires_at"]) is int
         and type(now) is int and intent["issued_at"] <= now < intent["expires_at"]
         and intent["expires_at"] - intent["issued_at"] == 300, "OWNER_PILOT_INTENT_EXPIRED")
    need(intent["snapshot"] == current and current.get("mode") == MODE
         and current.get("technical_release") == "BLOCKED" and current.get("max_reports") == 1,
         "OWNER_PILOT_CONTEXT_CHANGED")
    digest = sha(intent)
    need(isinstance(response, str) and hmac.compare_digest(response, "AUTHORIZE " + digest),
         "OWNER_PILOT_CONSENT_DENIED")
    return digest


def exclusive_record(root, name, content):
    try:
        with (root / name).open("xb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        raise Blocked("OWNER_PILOT_ALREADY_USED") from None


class Lease:
    """Private in-process lease, not a reusable token; no transport capability."""
    def __init__(self, root, digest, expiry):
        self.root, self.digest, self.expiry = root, digest, expiry
        self.active = True
        self.claimed = False

    def check(self, *, now=None):
        now = int(time.time()) if now is None else now
        need(self.active and now < self.expiry, "OWNER_PILOT_LEASE_INACTIVE")
        need(not stop_requested(self.root / "clients.json"), "READS_STOPPED")
        self.verify_records()

    def verify_records(self):
        """Verify permanent records without requiring a cleared stop."""
        attempt = private_path(self.root / gate.ATTEMPT_NAME)
        need(attempt.is_file() and attempt.stat().st_nlink == 1
             and attempt.stat().st_size == 65
             and attempt.read_bytes() == (self.digest + "\n").encode("ascii"),
             "OWNER_PILOT_ATTEMPT_CHANGED")
        gate.verify_lease(self.root, self.digest)
        if self.claimed:
            report = private_path(self.root / REPORT_NAME)
            need(report.is_file() and report.stat().st_nlink == 1
                 and report.stat().st_size == 65
                 and report.read_bytes() == (self.digest + "\n").encode("ascii"),
                 "OWNER_PILOT_REPORT_CLAIM_CHANGED")
        else:
            need(absent(self.root, REPORT_NAME), "OWNER_PILOT_REPORT_ALREADY_CLAIMED")

    def claim_report(self, *, now=None):
        self.check(now=now)
        need(not self.claimed, "OWNER_PILOT_REPORT_ALREADY_CLAIMED")
        exclusive_record(self.root, REPORT_NAME, (self.digest + "\n").encode("ascii"))
        self.claimed = True
        self.check(now=now)


@contextmanager
def reserve_before_stop_transition(root, intent, response, current, *, now=None):
    """Testable lifecycle; the stop is never removed here.

    After fresh confirmation, persist the attempt and consumed lease while
    stopped. A later separately authorized operator transition could remove
    the stop only inside this same live process. An interrupted or replayed
    attempt is never resumed. This primitive does not enable a provider.
    """
    digest = verify_confirmation(intent, response, current, now=now)
    with _reserve_digest(root, digest, intent["expires_at"]) as lease:
        yield lease


@contextmanager
def _reserve_digest(root, digest, expiry):
    """Internal reservation shared by separately validated intent types."""
    root = private_path(root)
    need(isinstance(digest, str) and gate.HEX64.fullmatch(digest)
         and type(expiry) is int, "OWNER_PILOT_LEASE_INVALID")
    need(stop_requested(root / "clients.json"), "OWNER_PILOT_STOP_REQUIRED")
    need(all(absent(root, name) for name in (gate.ATTEMPT_NAME, gate.LEASE_NAME, REPORT_NAME)),
         "OWNER_PILOT_ALREADY_USED")
    lease = None
    try:
        exclusive_record(root, gate.ATTEMPT_NAME, (digest + "\n").encode("ascii"))
        need(stop_requested(root / "clients.json"), "OWNER_PILOT_STOP_CHANGED")
        exclusive_record(root, gate.LEASE_NAME, (digest + "\n").encode("ascii"))
        gate.verify_lease(root, digest)
        need(stop_requested(root / "clients.json"), "OWNER_PILOT_STOP_CHANGED")
        lease = Lease(root, digest, expiry)
        yield lease
    finally:
        if lease is not None:
            lease.active = False
        gate.rearm_stop(root)


def prepare():
    """Read-only operational preflight; never prompts, consumes or authorizes."""
    require_launcher()
    # Read-only preflight can run non-interactively; only final authorization
    # must be entered personally in the non-elevated owner's terminal.
    need(pilot.non_elevated_windows(), "OWNER_NON_ELEVATED_WINDOWS_REQUIRED")
    commit = qa.detached_commit()
    evidence = qa.inspect_main(commit)
    snap = snapshot(pilot.profile_root(), commit, evidence)
    return {"status": "OWNER_PILOT_PREPARATION_ONLY", "commit": commit,
            "scope_sha256": snap["scope_sha256"], "runtime_sha256": snap["runtime_sha256"],
            "ci": evidence["ci"], "code_review": evidence["code_review"],
            "risk_acceptance": "PASS", "technical_release": "BLOCKED", "provider_access": "NOT_RUN",
            "registry_scope_status": snap["registry_scope_status"]}
