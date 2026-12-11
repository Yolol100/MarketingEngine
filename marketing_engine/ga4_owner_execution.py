"""Owner-operated single-report execution candidate. NOT RELEASED.

The production authority is intentionally unprovisioned until technical
acceptance and authoritative Google project/principal evidence exist. A
local editable risk receipt, CLI switch or environment variable cannot
provision it. The owner, not a second reviewer, confirms the exact run.
No stop file is removed by this module and no persistent tokens are used.
"""
import hmac
import json
import secrets
import ssl
import time
from urllib.parse import urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from . import current_profile_ga4 as pilot, ga4_owner_pilot as owner
from . import ga4_owner_release as qa, ga4_release_guard as gate
from . import ga4_owner_acceptance, provider_validation, transport
from .core import CANCEL, canonical, private_path, sha, stop_requested

MODE = "OWNER_GA4_SINGLE_REPORT"
MAX_TTL = 300


def require_release():
    owner.need(owner.OWNER_PILOT_LIVE_RELEASED is True,
               "OWNER_PILOT_LIVE_NOT_RELEASED")
    owner.need(pilot.CURRENT_PROFILE_GA4_RELEASED is False
               and transport.REAL_TRANSPORT_RELEASED is False
               and provider_validation.VALIDATION_TRANSPORT_RELEASED is False,
               "OWNER_PILOT_OTHER_TRANSPORT_ENABLED")


def verified_acceptance(root=None, ctx=None, *, include_deadline=False):
    """Verify exact owner-attested evidence; no reviewer or release switch."""
    ga4_owner_acceptance.require_key()
    owner.need(root is not None and ctx is not None, "OWNER_ACCEPTANCE_CONTEXT_REQUIRED")
    return ga4_owner_acceptance.read_verified(root, ctx, include_deadline=include_deadline)


def validate_acceptance(acceptance, commit, evidence, ctx, runtime, *, now=None):
    """Validate exact bindings after trusted acceptance retrieval."""
    now = int(time.time()) if now is None else now
    fields = {"schema_version", "commit", "qa_sha256", "runtime_sha256",
              "scope_sha256", "binding_sha256", "risk_sha256",
              "config_sha256", "oauth_document_sha256", "project_id",
              "project_number", "subject_sha256", "project_evidence_sha256",
              "principal_evidence_sha256", "property_role_evidence_sha256",
              "hsm_key_evidence_sha256", "runtime_acceptance_sha256", "live_risk_acceptance_sha256",
              "issued_at", "expires_at", "max_reports"}
    owner.need(type(acceptance) is dict and set(acceptance) == fields
               and type(acceptance["schema_version"]) is int
               and acceptance["schema_version"] == 1
               and type(acceptance["max_reports"]) is int
               and acceptance["max_reports"] == 1,
               "OWNER_TECHNICAL_ACCEPTANCE_INVALID")
    owner.need(type(acceptance["issued_at"]) is int
               and type(acceptance["expires_at"]) is int
               and acceptance["issued_at"] <= now < acceptance["expires_at"]
               and 0 < acceptance["expires_at"] - acceptance["issued_at"] <= 1800,
               "OWNER_TECHNICAL_ACCEPTANCE_EXPIRED")
    for key in fields:
        if key.endswith("_sha256"):
            owner.need(isinstance(acceptance[key], str)
                       and gate.HEX64.fullmatch(acceptance[key]),
                       "OWNER_TECHNICAL_ACCEPTANCE_INVALID")
    owner.need(evidence.get("commit") == commit
               and evidence.get("automated_code_qa") == "PASS"
               and evidence.get("review_policy") == "OWNER_CI_ONLY"
               and evidence.get("code_review") == "NOT_REQUIRED_OWNER_POLICY",
               "OWNER_PILOT_QA_NOT_CLEAR")
    expected = {"commit": commit, "qa_sha256": evidence.get("evidence_sha256"),
                "runtime_sha256": runtime, "project_id": ctx["policy"]["project_id"]}
    for key in ("scope_sha256", "binding_sha256", "risk_sha256",
                "config_sha256", "oauth_document_sha256"):
        expected[key] = ctx[key]
    owner.need(all(acceptance[key] == value for key, value in expected.items()),
               "OWNER_TECHNICAL_ACCEPTANCE_DRIFT")
    number = acceptance["project_number"]
    client = ctx["document"]["installed"]["client_id"]
    owner.need(isinstance(number, str) and number.isascii() and number.isdecimal()
               and 0 < len(number) <= 19 and number[0] != "0"
               and int(number) <= 9223372036854775807
               and client.split("-", 1)[0] == number,
               "OWNER_PROJECT_ASSOCIATION_MISMATCH")
    return sha(acceptance)


def snapshot(root, commit):
    require_release()
    evidence = qa.inspect_main(commit)
    ctx = owner.bound_context(root)
    runtime = owner.runtime_digest(commit)
    acceptance, deadline = verified_acceptance(root, ctx, include_deadline=True)
    digest = validate_acceptance(acceptance, commit, evidence, ctx, runtime)
    snap = {"mode": MODE, "commit": commit, "qa_sha256": evidence["evidence_sha256"],
            "runtime_sha256": runtime, "scope_sha256": ctx["scope_sha256"],
            "binding_sha256": ctx["binding_sha256"], "risk_sha256": ctx["risk_sha256"],
            "config_sha256": ctx["config_sha256"],
            "oauth_document_sha256": ctx["oauth_document_sha256"],
            "acceptance_sha256": digest, "acceptance_valid_until": deadline,
            "policy": ctx["policy"],
            "subject_sha256": acceptance["subject_sha256"],
            "metrics": list(pilot.METRICS), "scopes": sorted(pilot.SCOPE),
            "max_reports": 1}
    return snap, ctx, acceptance


def challenge(snap, acceptance, *, now=None):
    now = int(time.time()) if now is None else now
    deadline = snap.get("acceptance_valid_until")
    owner.need(type(deadline) is int and now < deadline <= acceptance["expires_at"],
               "OWNER_TECHNICAL_ACCEPTANCE_EXPIRED")
    # Carry the earliest verified evidence deadline into the one-shot lease.
    # Lightweight browser/network checkpoints must not outlive an observation.
    return {"snapshot": snap, "nonce": secrets.token_hex(32),
            "issued_at": now, "expires_at": min(now + MAX_TTL, deadline)}


def confirm(intent, response, fresh, *, now=None):
    now = int(time.time()) if now is None else now
    owner.need(intent["snapshot"] == fresh and fresh["mode"] == MODE
               and fresh["max_reports"] == 1, "OWNER_LIVE_CONTEXT_CHANGED")
    owner.need(intent["issued_at"] <= now < intent["expires_at"]
               and 0 < intent["expires_at"] - intent["issued_at"] <= MAX_TTL,
               "OWNER_LIVE_INTENT_EXPIRED")
    digest = sha(intent)
    owner.need(isinstance(response, str)
               and hmac.compare_digest(response, "AUTHORIZE READ " + digest),
               "OWNER_LIVE_CONSENT_DENIED")
    return digest


def initial_stop(root):
    """An ordinary, singly-linked marker; do not accept malformed entries."""
    path = private_path(root / CANCEL)
    info = path.lstat()
    owner.need(path.is_file() and info.st_nlink == 1 and info.st_size <= 4096,
               "OWNER_STOP_MARKER_INVALID")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            sha(path.read_bytes().hex()))


def operator_transition(root, lease, expected_stop, monotonic_deadline):
    """The program never clears the stop. A future owner may do so
    explicitly after reservation, not before, in the same approved attempt.
    A fresh stop appearing afterwards blocks every next checkpoint.
    """
    require_release()
    lease.verify_records()
    owner.need(initial_stop(root) == expected_stop,
               "OWNER_STOP_MARKER_CHANGED")
    print("One-shot lease reserved. A separate explicit operator stop "
          "transition is required before any Google access.")
    response = input("After the authorized stop transition, enter CONTINUE "
                     + lease.digest + " or cancel: ")
    owner.need(isinstance(response, str)
               and hmac.compare_digest(response, "CONTINUE " + lease.digest),
               "OWNER_STOP_TRANSITION_CANCELLED")
    owner.need(time.monotonic() < monotonic_deadline, "OWNER_LIVE_INTENT_EXPIRED")
    lease.check()


def run_owner():
    """Exact, one-shot GA4 candidate; real invocation blocks before private I/O."""
    require_release()
    owner.need(pilot.owner_terminal_ready(), "OWNER_INTERACTIVE_WINDOWS_TERMINAL_REQUIRED")
    owner.require_launcher()
    commit = qa.detached_commit()
    root = pilot.profile_root()
    # No path, policy, lease or approval override through CLI/env.
    owner.need(stop_requested(root / "clients.json"), "OWNER_PILOT_STOP_REQUIRED")
    try:
        return _run_stopped(root, commit)
    finally:
        gate.rearm_stop(root)


def _run_stopped(root, commit):
    owner.need(stop_requested(root / "clients.json"), "OWNER_PILOT_STOP_REQUIRED")
    owner.need(all(owner.absent(root, name) for name in
                   (gate.APPROVAL_NAME, gate.ATTEMPT_NAME, gate.LEASE_NAME,
                    owner.REPORT_NAME)), "OWNER_PILOT_ALREADY_USED")
    marker = initial_stop(root)
    before, _, accepted = snapshot(root, commit)
    intent = challenge(before, accepted)
    monotonic_deadline = time.monotonic() + max(0, intent["expires_at"] - time.time())
    # Display locally only. Never print credentials, stable subject or evidence.
    print(json.dumps({"property": before["policy"]["property_id"],
                      "start": before["policy"]["start"], "end": before["policy"]["end"],
                      "timezone": before["policy"]["reporting_timezone"],
                      "metrics": before["metrics"], "scopes": before["scopes"],
                      "max_reports": 1, "commit": commit,
                      "same_user_isolation": "NOT_PROVIDED"}, sort_keys=True))
    answer = input("Enter AUTHORIZE READ " + sha(intent) + " or cancel: ")
    after, _, _ = snapshot(root, commit)
    digest = confirm(intent, answer, after)
    owner.need(time.monotonic() < monotonic_deadline, "OWNER_LIVE_INTENT_EXPIRED")
    owner.need(initial_stop(root) == marker, "OWNER_STOP_MARKER_CHANGED")
    with owner._reserve_digest(root, digest, intent["expires_at"]) as lease:
        operator_transition(root, lease, marker, monotonic_deadline)

        def check_light():
            require_release()
            owner.need(time.monotonic() < monotonic_deadline, "OWNER_LIVE_INTENT_EXPIRED")
            lease.check()

        def check(*, full=False):
            check_light()
            if full:
                fresh, ctx, _ = snapshot(root, commit)
                owner.need(fresh == before, "OWNER_LIVE_CONTEXT_CHANGED")
            else:
                ctx = owner.bound_context(root)
                owner.need(all(ctx[key] == before[key] for key in
                               ("policy", "scope_sha256", "binding_sha256", "risk_sha256",
                                "config_sha256", "oauth_document_sha256")),
                           "OWNER_LIVE_CONTEXT_CHANGED")
                # Between external stages, re-read the signed evidence and
                # all bound documents, not merely the original lease clock.
                # Full runtime/commit inspection remains at full checkpoints.
                accepted, deadline = verified_acceptance(root, ctx, include_deadline=True)
                owner.need(sha(accepted) == before["acceptance_sha256"]
                           and deadline == before["acceptance_valid_until"],
                           "OWNER_LIVE_CONTEXT_CHANGED")
            check_light()
            return ctx

        ctx = check(full=True)
        client = ctx["document"]["installed"]
        nonce = secrets.token_urlsafe(32)
        opener = build_opener(ProxyHandler({}), transport.NoRedirect(),
                              HTTPSHandler(context=ssl.create_default_context()))
        # The callback setup can take time; reverify signed acceptance before
        # opening the browser and while waiting for the operator's consent.
        code, verifier, redirect = gate.get_code(client, pilot.SCOPE, nonce,
                                                  checkpoint=check)
        check()
        body = urlencode({"client_id": client["client_id"],
                          "client_secret": client["client_secret"],
                          "code": code, "code_verifier": verifier, "redirect_uri": redirect,
                          "grant_type": "authorization_code"}).encode("ascii")
        response = pilot.request_json(opener, Request(gate.TOKEN_URL, data=body, method="POST",
                                      headers={"Content-Type": "application/x-www-form-urlencoded",
                                               "Accept": "application/json"}))
        token, identity = gate.token_grant(response, pilot.SCOPE)
        del body, response, code, verifier
        check()
        gate.verify_google_grant(opener, identity, token, client["client_id"], nonce,
                                 before["subject_sha256"], checkpoint=check)
        del identity, client, nonce
        ctx = check(full=True)
        plan = ctx["plan"]
        owner.need(plan.operation == "ga4.summary" and plan == pilot.build_scope(ctx["policy"])[0],
                   "OWNER_PILOT_OPERATION_BLOCKED")
        transport.verify_fixed_plan(plan)
        req = Request(plan.url, data=canonical(plan.body), method="POST",
                      headers={"Authorization": "Bearer " + token,
                               "Content-Type": "application/json", "Accept": "application/json"})
        lease.claim_report()
        # Claiming consumes the one-shot reservation even if authorization
        # drifts. Recheck the complete bound evidence before dispatch.
        check()
        data = pilot.request_json(opener, req, timeout=30)
        del req, token
        check()
        summary = pilot.summarize_report(plan, data, ctx["policy"]["reporting_timezone"])
        del data
        check(full=True)
    # Do not publish even an aggregate before the stop is restored,
    # permanent records match and the exact technical context is rechecked.
    require_release()
    owner.need(stop_requested(root / "clients.json"), "OWNER_STOP_REARM_FAILED")
    lease.verify_records()
    owner.need(lease.claimed, "OWNER_PILOT_REPORT_NOT_CLAIMED")
    fresh, _, _ = snapshot(root, commit)
    owner.need(fresh == before, "OWNER_LIVE_CONTEXT_CHANGED")
    owner.need(stop_requested(root / "clients.json"), "OWNER_STOP_REARM_FAILED")
    lease.verify_records()
    owner.need(time.monotonic() < monotonic_deadline and int(time.time()) < lease.expiry,
               "OWNER_LIVE_INTENT_EXPIRED")
    return {"status": "OWNER_GA4_REPORT", "summary": summary,
            "max_reports": 1, "tokens_persisted": False,
            "live_write_allowed": False, "same_user_process_isolation": "NOT_PROVIDED"}
