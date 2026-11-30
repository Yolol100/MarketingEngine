"""Owner-operated GA4 release PREPARATION, not a live release path.

Independent automated code evidence is fetched directly from the fixed public
GitHub repo over TLS. Owner consent is separate, and never substitutes for
provider identity/project or trusted-runtime acceptance. No signing key, secret,
OAuth flow, report request, stop transition, or release-flag change here.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import ssl
import stat
import time
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from . import ga4_release_guard as guard, provider_validation, transport
from .core import Blocked, ROOT, bounded_json_loads, sha, private_path, stop_requested

API = "https://api.github.com/repos/Yolol100/MarketingEngine"
REPO_ID = 1472131513
OWNER_ID = 22932777
PR_ID = 5562684491
PR = 3
BRANCH = "pilot/v14-current-profile-ga4"
BASE_BRANCH = "pilot/v14-production"
BASE_COMMIT = "6d98eb0ece34020f21c6752935781fa122484267"
BOT_ID = 199175422
BOT_APP_ID = 1144995
BOT_LOGIN = "chatgpt-codex-connector[bot]"
SUMMARY_ID = 7275541148
WORKFLOW_ID = 430667891
WORKFLOW_PATH = ".github/workflows/offline-ci.yml"
# Changing the workflow requires explicit re-review of this policy.
WORKFLOW_BLOB = "8b9e9143c4f4a4bc9a547b57467d3669c5a2b2b9"
MAIN_BRANCH = "main"
MAIN_WORKFLOW_BLOB = "15739135dd08e8bc46dfebb2560a1deb692756b1"
MAIN_INTEGRATION_PR = 4
MAIN_INTEGRATION_HEAD = "5576c33a1c370e5d9e879ca30c707dc922660249"
MAIN_INTEGRATION_BASE = "24eeabace533f720460e2006bc69f17de5b805b4"
MAIN_INTEGRATION_MERGE = "13f238b8c33730bd735b4d6b601e7a6f5b656726"
MAIN_INTEGRATION_BRANCH = "integration/main-ga4-owner-7bc5a4d"
HEX40 = re.compile(r"[a-f0-9]{40}")
MAX_BODY = 4 * 1024 * 1024
JOBS = {f"offline-tests ({os_name}, {version})" for os_name in
        ("windows-latest", "ubuntu-latest") for version in ("3.11", "3.14")}
REQUIRED_STEPS = {"Check out candidate", "Set up Python", "Offline unit tests",
                  "Mandatory pinned crypto acceptance", "Candidate capabilities",
                  "Local runtime inventory"}
WINDOWS_STEPS = {"Synthetic Chrome acceptance (Windows x64 / Python 3.11)",
                 "Pilot bootstrap PowerShell syntax"}
MAIN_WINDOWS_STEPS = {"Native Task Scheduler XML validation (no registration)"}
MARKER = re.compile(r"^<!-- codex-review-state:v1 (\{[^\r\n]{1,12000}\}) -->$", re.M)
MODE = "OWNER_CONSENT_ONLY_NOT_RELEASE"


def need(condition, code):
    if not condition:
        raise Blocked(code)


def commit_id(commit):
    need(isinstance(commit, str) and HEX40.fullmatch(commit), "OWNER_QA_EXACT_COMMIT_REQUIRED")
    return commit


def object_id(value, expected):
    return type(value) is int and value == expected


def check_pr(data, commit):
    need(isinstance(data, dict) and object_id(data.get("id"), PR_ID)
         and object_id(data.get("number"), PR) and data.get("state") == "open"
         and data.get("draft") is True
         and object_id(data.get("user", {}).get("id"), OWNER_ID), "OWNER_QA_PR_MISMATCH")
    for name, branch, revision in (("head", BRANCH, commit), ("base", BASE_BRANCH, BASE_COMMIT)):
        ref = data.get(name, {})
        repo = ref.get("repo", {})
        need(object_id(repo.get("id"), REPO_ID) and repo.get("full_name") == "Yolol100/MarketingEngine"
             and repo.get("private") is False and ref.get("ref") == branch and ref.get("sha") == revision,
             "OWNER_QA_PR_DRIFT")


def check_review(comment, commit):
    need(isinstance(comment, dict) and object_id(comment.get("id"), SUMMARY_ID)
         and comment.get("issue_url") == API + "/issues/3", "OWNER_QA_REVIEW_TARGET")
    bot, app = comment.get("user", {}), comment.get("performed_via_github_app", {})
    need(isinstance(bot, dict) and isinstance(app, dict)
         and object_id(bot.get("id"), BOT_ID) and bot.get("type") == "Bot" and bot.get("login") == BOT_LOGIN
         and object_id(app.get("id"), BOT_APP_ID) and app.get("slug") == "chatgpt-codex-connector",
         "OWNER_QA_REVIEW_AUTHOR")
    body = comment.get("body")
    need(isinstance(body, str) and len(body) <= 65536
         and body.count("<!-- codex-review-state:v1 ") == 1
         and body.startswith("<!-- codex-pull-request-review-summary -->\n"),
         "OWNER_QA_REVIEW_FORMAT")
    matches = MARKER.findall(body)
    need(len(matches) == 1, "OWNER_QA_REVIEW_FORMAT")
    state = bounded_json_loads(matches[0])
    need(type(state) is dict and set(state) == {"code_review", "security_review"},
         "OWNER_QA_REVIEW_FORMAT")
    review = state["code_review"]
    need(type(review) is dict and review.get("commit_sha") == commit, "OWNER_QA_REVIEW_STALE")
    need(review.get("status") == "completed", "OWNER_QA_REVIEW_NOT_COMPLETE")
    # Deliberately stricter than just 'unresolved=false': findings cannot be
    # silently waived through an owner-edited local record.
    need(review.get("has_any_findings") is False and review.get("has_unresolved_findings") is False,
         "OWNER_QA_REVIEW_FINDINGS")
    sec = state["security_review"]
    need(type(sec) is dict, "OWNER_QA_REVIEW_FORMAT")
    separate = "NOT_ATTESTED"
    if sec.get("commit_sha") == commit:
        need(sec.get("status") == "completed" and sec.get("has_any_findings") is False
             and sec.get("has_unresolved_findings") is False, "OWNER_QA_SECURITY_REVIEW_NOT_CLEAR")
        separate = "COMPLETED_NO_FINDINGS"
    elif sec.get("status") == "running":
        raise Blocked("OWNER_QA_SECURITY_REVIEW_NOT_CLEAR")
    return {"comment_id": SUMMARY_ID, "commit": commit, "review": "COMPLETED_NO_FINDINGS",
            "separate_security_review": separate, "snapshot_sha256": sha(state),
            "updated_at": comment.get("updated_at")}


def select_run(result, commit, *, branch=BRANCH):
    need(isinstance(result, dict) and isinstance(result.get("workflow_runs"), list),
         "OWNER_QA_CI_FORMAT")
    rows = result["workflow_runs"]
    need(type(result.get("total_count")) is int and result["total_count"] == len(rows)
         and 1 <= len(rows) <= 10 and all(isinstance(r, dict) for r in rows), "OWNER_QA_CI_INCOMPLETE")
    matches = [r for r in rows if object_id(r.get("workflow_id"), WORKFLOW_ID)]
    need(bool(matches) and all(type(r.get("id")) is int and r["id"] > 0 for r in matches),
         "OWNER_QA_CI_NOT_FOUND")
    # GitHub returns runs newest first. Do not pick an older green run over a
    # newer red/queued run of this workflow for the same exact commit.
    need([r["id"] for r in matches] == sorted({r["id"] for r in matches}, reverse=True),
         "OWNER_QA_CI_ORDER")
    run = matches[0]
    check_run(run, commit, branch=branch)
    return run


def check_run(run, commit, *, branch=BRANCH):
    need(isinstance(run, dict) and object_id(run.get("workflow_id"), WORKFLOW_ID)
         and run.get("head_sha") == commit and run.get("head_branch") == branch
         and run.get("path") == WORKFLOW_PATH and run.get("event") == "push"
         and object_id(run.get("repository", {}).get("id"), REPO_ID)
         and object_id(run.get("head_repository", {}).get("id"), REPO_ID)
         and type(run.get("id")) is int and run["id"] > 0
         and type(run.get("run_attempt")) is int and run["run_attempt"] >= 1, "OWNER_QA_CI_TARGET")
    need(run.get("status") == "completed" and run.get("conclusion") == "success", "OWNER_QA_CI_NOT_GREEN")


def check_jobs(result, run, commit, *, branch=BRANCH):
    need(isinstance(result, dict) and object_id(result.get("total_count"), len(JOBS))
         and isinstance(result.get("jobs"), list) and len(result["jobs"]) == len(JOBS),
         "OWNER_QA_CI_MATRIX_INCOMPLETE")
    jobs = result["jobs"]
    need(all(isinstance(j, dict) for j in jobs) and {j.get("name") for j in jobs} == JOBS,
         "OWNER_QA_CI_MATRIX_INCOMPLETE")
    for job in jobs:
        need(job.get("head_sha") == commit and object_id(job.get("run_attempt"), run["run_attempt"])
             and job.get("status") == "completed" and job.get("conclusion") == "success",
             "OWNER_QA_CI_JOB_FAILED")
        steps = job.get("steps")
        need(isinstance(steps, list) and 1 <= len(steps) <= 50 and all(isinstance(s, dict) for s in steps),
             "OWNER_QA_CI_STEP_MISSING")
        names = [s.get("name") for s in steps]
        need(all(isinstance(n, str) for n in names) and len(set(names)) == len(names),
             "OWNER_QA_CI_STEP_MISSING")
        expected = set(REQUIRED_STEPS)
        if job["name"] == "offline-tests (windows-latest, 3.11)":
            expected |= WINDOWS_STEPS
            if branch == MAIN_BRANCH:
                expected |= MAIN_WINDOWS_STEPS
        need(expected <= set(names), "OWNER_QA_CI_STEP_MISSING")
        for step in steps:
            if step["name"] in expected:
                need(step.get("status") == "completed" and step.get("conclusion") == "success",
                     "OWNER_QA_CI_STEP_FAILED")
    return {"run_id": run["id"], "run_attempt": run["run_attempt"], "workflow_id": WORKFLOW_ID,
            "jobs": sorted(JOBS), "status": "SUCCESS", "updated_at": run.get("updated_at")}


def remote_files(commit_data, tree, commit, *, workflow_blob=WORKFLOW_BLOB):
    need(isinstance(commit_data, dict) and commit_data.get("sha") == commit, "OWNER_QA_COMMIT_MISMATCH")
    meta = commit_data.get("commit", {}).get("tree", {})
    tree_sha = meta.get("sha")
    need(isinstance(tree_sha, str) and HEX40.fullmatch(tree_sha) and isinstance(tree, dict)
         and tree.get("sha") == tree_sha and tree.get("truncated") is False
         and isinstance(tree.get("tree"), list) and 1 <= len(tree["tree"]) <= 2000, "OWNER_QA_TREE_INCOMPLETE")
    files, paths, total = {}, set(), 0
    for item in tree["tree"]:
        need(isinstance(item, dict), "OWNER_QA_TREE_INVALID")
        path = item.get("path")
        need(isinstance(path, str) and 1 <= len(path) <= 300
             and re.fullmatch(r"[A-Za-z0-9_./+ -]+", path)
             and all(part not in ("", ".", "..") and part.casefold() != ".git"
                     and not part.endswith((".", " ")) for part in path.split("/"))
             and path.casefold() not in paths, "OWNER_QA_TREE_INVALID")
        paths.add(path.casefold())
        if item.get("type") == "tree":
            need(item.get("mode") == "040000", "OWNER_QA_TREE_INVALID")
            continue
        need(item.get("type") == "blob" and item.get("mode") in ("100644", "100755")
             and isinstance(item.get("sha"), str) and HEX40.fullmatch(item["sha"])
             and type(item.get("size")) is int and 0 <= item["size"] <= 16 * 1024 * 1024,
             "OWNER_QA_TREE_INVALID")
        total += item["size"]
        need(total <= 64 * 1024 * 1024, "OWNER_QA_TREE_LIMIT")
        files[path] = (item["sha"], item["size"])
    need(files.get(WORKFLOW_PATH, ("",))[0] == workflow_blob, "OWNER_QA_WORKFLOW_CHANGED")
    return tree_sha, files


def git_blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data,
                        usedforsecurity=False).hexdigest()


def detached_commit(root=ROOT):
    """Read only the exact detached HEAD, never resolve a moving branch."""
    head = guard.local_path(Path(root) / ".git" / "HEAD")
    need(head.stat().st_size <= 100, "OWNER_QA_DETACHED_HEAD_REQUIRED")
    revision = head.read_text(encoding="ascii").strip()
    need(HEX40.fullmatch(revision), "OWNER_QA_DETACHED_HEAD_REQUIRED")
    return revision


def check_source(root, commit, files):
    root = guard.local_path(root, directory=True)
    need(detached_commit(root) == commit, "OWNER_QA_DETACHED_HEAD_REQUIRED")
    seen = set()
    for directory, dirs, names in os.walk(root, topdown=True, followlinks=False,
                                          onerror=lambda e: (_ for _ in ()).throw(e)):
        parent = Path(directory)
        for name in list(dirs):
            p = parent / name
            guard.local_path(p, directory=True)
            if parent == root and name == ".git":
                dirs.remove(name)
                continue
            # Even empty untracked directories are not accepted.
            prefix = p.relative_to(root).as_posix() + "/"
            need(any(path.startswith(prefix) for path in files), "OWNER_QA_UNTRACKED_SOURCE")
        for name in names:
            p = guard.local_path(parent / name)
            rel = p.relative_to(root).as_posix()
            need(rel in files and rel not in seen, "OWNER_QA_UNTRACKED_SOURCE")
            expected, size = files[rel]
            need(p.stat().st_size == size, "OWNER_QA_SOURCE_BYTES_CHANGED")
            with p.open("rb") as stream:
                b = stream.read(size + 1)
            need(len(b) == size and git_blob(b) == expected, "OWNER_QA_SOURCE_BYTES_CHANGED")
            seen.add(rel)
    need(seen == set(files), "OWNER_QA_SOURCE_MISSING")
    return {"files": len(files), "status": "EXACT_GITHUB_BLOBS"}


class PublicGithub:
    """Fixed, credential-free public API; no redirects, proxies or arbitrary URLs."""
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), transport.NoRedirect(),
                                   HTTPSHandler(context=ssl.create_default_context()))

    def get(self, path):
        need(isinstance(path, str) and path.startswith("/") and not path.startswith("//")
             and not any(ch in path for ch in ("\\", "#", "\r", "\n")), "OWNER_QA_API_PATH")
        request = Request(API + path, headers={"Accept": "application/vnd.github+json",
            "User-Agent": "MarketingEngine-Owner-QA", "X-GitHub-Api-Version": "2022-11-28",
            "Cache-Control": "no-cache"})
        with self.opener.open(request, timeout=15) as response:
            need(response.status == 200, "OWNER_QA_API_UNAVAILABLE")
            raw = response.read(MAX_BODY + 1)
        need(len(raw) <= MAX_BODY, "OWNER_QA_RESPONSE_LIMIT")
        value = bounded_json_loads(raw)
        need(isinstance(value, dict), "OWNER_QA_RESPONSE_INVALID")
        return value


def check_main_ref(data, commit):
    need(isinstance(data, dict) and data.get("ref") == "refs/heads/main"
         and data.get("object", {}).get("type") == "commit"
         and data.get("object", {}).get("sha") == commit,
         "OWNER_MAIN_REF_MISMATCH")


def check_main_integration(data):
    repo = {"id": REPO_ID, "full_name": "Yolol100/MarketingEngine", "private": False}
    need(isinstance(data, dict) and data.get("number") == MAIN_INTEGRATION_PR
         and data.get("state") == "closed" and data.get("merged") is True
         and isinstance(data.get("merged_at"), str) and data["merged_at"]
         and data.get("merge_commit_sha") == MAIN_INTEGRATION_MERGE,
         "OWNER_MAIN_INTEGRATION_NOT_MERGED")
    for name, ref, sha_value in (
        ("base", MAIN_BRANCH, MAIN_INTEGRATION_BASE),
        ("head", MAIN_INTEGRATION_BRANCH, MAIN_INTEGRATION_HEAD),
    ):
        item = data.get(name, {})
        remote = item.get("repo", {})
        need(object_id(remote.get("id"), REPO_ID)
             and remote.get("full_name") == repo["full_name"]
             and remote.get("private") is False
             and item.get("ref") == ref and item.get("sha") == sha_value,
             "OWNER_MAIN_INTEGRATION_DRIFT")
    return {"pr": MAIN_INTEGRATION_PR, "merge_commit": MAIN_INTEGRATION_MERGE,
            "status": "MERGED_TO_MAIN"}


def check_main_ancestry(data, commit):
    need(isinstance(data, dict) and data.get("status") in ("ahead", "identical")
         and type(data.get("ahead_by")) is int and data["ahead_by"] >= 0
         and data.get("behind_by") == 0
         and data.get("merge_base_commit", {}).get("sha") == MAIN_INTEGRATION_MERGE,
         "OWNER_MAIN_INTEGRATION_ANCESTRY")
    return {"status": data["status"], "ahead_by": data["ahead_by"],
            "merge_base": MAIN_INTEGRATION_MERGE, "head": commit}


def inspect_main(commit, root=ROOT, *, api=None):
    """Verify exact main source, merged integration ancestry and main push CI.

    This is owner-operated automated QA only. It does not enable OAuth,
    release flags, or provider transport and does not require a second
    reviewer. The caller must supply an exact detached main checkout.
    """
    commit_id(commit)
    api = PublicGithub() if api is None else api
    report = {"commit": commit, "code_review": "NOT_REQUIRED_OWNER_POLICY",
              "review_policy": "OWNER_CI_ONLY", "main": "NOT_RUN",
              "source": "NOT_RUN", "ci": "NOT_RUN", "automated_code_qa": "BLOCKED",
              "technical_release": "BLOCKED", "provider_access": "NOT_RUN",
              "provider_project_principal_binding": "NOT_RUN",
              "live_write_allowed": False}
    errors = {}

    def part(name, fn):
        try:
            value = fn()
            report[name] = "PASS"
            return value
        except (Blocked, OSError, URLError, TimeoutError, ValueError, TypeError,
                KeyError, AttributeError, RecursionError) as exc:
            code = str(exc) if isinstance(exc, Blocked) else "OWNER_MAIN_QA_API_OR_SCHEMA_ERROR"
            errors[name] = code if re.fullmatch(r"[A-Z0-9_]{1,100}", code) else "OWNER_MAIN_QA_BLOCKED"
            report[name] = "BLOCKED"
            return None

    def main():
        check_main_ref(api.get("/git/ref/heads/main"), commit)
        integration = check_main_integration(api.get("/pulls/" + str(MAIN_INTEGRATION_PR)))
        ancestry = check_main_ancestry(
            api.get("/compare/" + MAIN_INTEGRATION_MERGE + "..." + commit), commit)
        return {"ref": "refs/heads/main", "integration": integration, "ancestry": ancestry}

    main_data = part("main", main)

    def source():
        info = api.get("/commits/" + commit)
        tree_sha = info.get("commit", {}).get("tree", {}).get("sha")
        commit_id(tree_sha)
        tree = api.get("/git/trees/" + tree_sha + "?recursive=1")
        remote_sha, files = remote_files(info, tree, commit, workflow_blob=MAIN_WORKFLOW_BLOB)
        return {"tree": remote_sha, **check_source(root, commit, files)}

    source_data = part("source", source)

    def ci():
        listing = api.get("/actions/runs?head_sha=" + commit + "&event=push&per_page=10")
        run = select_run(listing, commit, branch=MAIN_BRANCH)
        detail = api.get("/actions/runs/" + str(run["id"]))
        check_run(detail, commit, branch=MAIN_BRANCH)
        need(detail["id"] == run["id"] and detail["run_attempt"] == run["run_attempt"]
             and detail.get("updated_at") == run.get("updated_at"), "OWNER_QA_CI_DRIFT")
        jobs = api.get("/actions/runs/" + str(run["id"]) + "/jobs?per_page=10")
        return check_jobs(jobs, detail, commit, branch=MAIN_BRANCH)

    ci_data = part("ci", ci)
    if not errors and all(value is not None for value in (main_data, source_data, ci_data)):
        report["automated_code_qa"] = "PASS"
        report["main_detail"] = main_data
        report["source_detail"] = source_data
        report["ci_detail"] = ci_data
        report["evidence_sha256"] = sha({"repo": REPO_ID, "branch": MAIN_BRANCH,
            "main": main_data, "source": source_data, "ci": ci_data,
            "review_policy": "OWNER_CI_ONLY"})
    report["errors"] = errors
    return report


def inspect(commit, root=ROOT, *, api=None, require_review=True):
    """Inspect independent evidence even when one individual gate is blocked."""
    commit_id(commit)
    api = PublicGithub() if api is None else api
    report = {"commit": commit, "code_review": "NOT_RUN", "ci": "NOT_RUN",
              "source": "NOT_RUN", "automated_code_qa": "BLOCKED",
              "technical_release": "BLOCKED", "provider_access": "NOT_RUN",
              "runtime_independent_acceptance": "NOT_RUN",
              "provider_project_principal_binding": "NOT_RUN", "live_write_allowed": False,
              "human_reviewer_key_required_for_preparation": False}
    errors = {}
    def part(name, fn):
        try:
            value = fn()
            report[name] = "PASS"
            return value
        except (Blocked, OSError, URLError, TimeoutError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            code = str(exc) if isinstance(exc, Blocked) else "OWNER_QA_API_OR_SCHEMA_ERROR"
            errors[name] = code if re.fullmatch(r"[A-Z0-9_]{1,100}", code) else "OWNER_QA_BLOCKED"
            report[name] = "BLOCKED"
            return None
    def pr_check():
        check_pr(api.get("/pulls/" + str(PR)), commit)
        return True

    initial = part("pr", pr_check)
    if initial is None:
        report["errors"] = errors
        return report
    def source():
        info = api.get("/commits/" + commit)
        tree_sha = info.get("commit", {}).get("tree", {}).get("sha")
        commit_id(tree_sha)
        tree = api.get("/git/trees/" + tree_sha + "?recursive=1")
        remote_sha, files = remote_files(info, tree, commit)
        return {"tree": remote_sha, **check_source(root, commit, files)}
    source_data = part("source", source)
    def ci():
        listing = api.get("/actions/runs?head_sha=" + commit + "&event=push&per_page=10")
        run = select_run(listing, commit)
        detail = api.get("/actions/runs/" + str(run["id"]))
        check_run(detail, commit)
        need(detail["id"] == run["id"] and detail["run_attempt"] == run["run_attempt"]
             and detail.get("updated_at") == run.get("updated_at"), "OWNER_QA_CI_DRIFT")
        jobs = api.get("/actions/runs/" + str(run["id"]) + "/jobs?per_page=10")
        return check_jobs(jobs, detail, commit)
    ci_data = part("ci", ci)
    if require_review:
        review_data = part("code_review", lambda: check_review(api.get("/issues/comments/" + str(SUMMARY_ID)), commit))
    else:
        # Explicit owner-operated preparation policy, not independent review.
        report["review_policy"] = "OWNER_CI_ONLY"
        report["code_review"] = "NOT_REQUIRED_OWNER_POLICY"
        review_data = {"status": "NOT_REQUIRED_OWNER_POLICY"}
    part("pr_after", pr_check)
    for name, detail in (("source", source_data), ("ci", ci_data), ("review", review_data)):
        if detail is not None:
            report[name + "_detail"] = detail
    if not errors and all(x is not None for x in (source_data, ci_data, review_data)):
        report["automated_code_qa"] = "PASS"
        report["evidence_sha256"] = sha({"repo": REPO_ID, "pr": PR_ID, "base": BASE_COMMIT,
            "source": source_data, "ci": ci_data, "review": review_data})
    report["errors"] = errors
    return report


def preparation_status(commit=None, root=ROOT, *, api=None):
    """User-facing overview only; never an approval or a release operation."""
    exact = detached_commit(root) if commit is None else commit_id(commit)
    result = inspect(exact, root, api=api)
    if result["automated_code_qa"] == "PASS":
        action = "OWNER_CONSENT_PREPARATION_ONLY"
    else:
        actions = {"pr": "VERIFY_EXACT_PR", "source": "VERIFY_EXACT_CHECKOUT",
                   "ci": "CHECK_CI", "code_review": "CHECK_CODE_REVIEW",
                   "pr_after": "RECHECK_EXACT_PR"}
        action = next((actions[name] for name in actions if name in result["errors"]),
                      "CHECK_REPORTED_ERRORS")
    return {**result, "next_action": action, "live_release_ready": False}


def consent_snapshot(root, commit, evidence):
    """Bind owner consent to exact code evidence, runtime, and private plan.

    This snapshot is NOT a release envelope and cannot be read by the
    existing live approval verifier. No assertion about Google authority is
    derived from a locally editable client document.
    """
    from . import current_profile_ga4 as pilot
    from .core import load_config
    need(evidence.get("commit") == commit and evidence.get("automated_code_qa") == "PASS"
         and isinstance(evidence.get("evidence_sha256"), str)
         and guard.HEX64.fullmatch(evidence["evidence_sha256"]), "OWNER_QA_NOT_CLEAR")
    need(pilot.CURRENT_PROFILE_GA4_RELEASED is False and guard.TRUSTED_REVIEWER_KEY is None
         and transport.REAL_TRANSPORT_RELEASED is False and provider_validation.VALIDATION_TRANSPORT_RELEASED is False,
         "OWNER_PREPARATION_REQUIRES_DISABLED_RELEASE")
    root = private_path(root)
    guard.audit_profile(root, prepared_only=True)
    path, cfg = load_config(root / "clients.json")
    need(cfg["live_reads_enabled"] is False and stop_requested(path), "OWNER_PREPARATION_REQUIRES_STOP")
    for name in (guard.APPROVAL_NAME, guard.LEASE_NAME):
        need(not os.path.lexists(root / name), "OWNER_PREPARATION_CONFLICT")
    policy = pilot.read_local(root / pilot.POLICY_NAME)
    plan, scope = pilot.build_scope(policy)
    doc = pilot.read_local(root / "oauth-desktop.json")
    guard.inspect_desktop_client(doc, policy["project_id"])
    runtime = guard.runtime_digest(commit)
    return {"mode": MODE, "commit": commit, "evidence_sha256": evidence["evidence_sha256"],
            "scope_sha256": scope, "config_sha256": sha(cfg), "runtime_sha256": runtime,
            "oauth_client_sha256": guard.digest_text(doc["installed"]["client_id"]),
            "oauth_document_sha256": sha(doc), "policy": policy, "metrics": list(pilot.METRICS),
            "scopes": sorted(pilot.SCOPE), "max_reports": 1,
            "independent_runtime_acceptance": "NOT_RUN",
            "provider_project_principal_binding": "NOT_RUN", "technical_release": "BLOCKED"}


def confirm_owner(root, commit):
    """Owner consent in the local terminal, with fresh independently read QA.

    No reviewer key and no self-approved technical release. This preparation
    record is a consent receipt only. It cannot authorize the old live path.
    """
    from . import current_profile_ga4 as pilot
    need(pilot.owner_terminal_ready(), "OWNER_INTERACTIVE_WINDOWS_TERMINAL_REQUIRED")
    guard.require_launcher()
    evidence = inspect(commit)
    before = consent_snapshot(root, commit, evidence)
    now = int(time.time())
    intent = {"snapshot": before, "nonce": secrets.token_hex(16), "issued_at": now,
              "expires_at": now + 1800, "same_user_risk_accepted": True,
              "identity_scope_approved": True, "technical_release": "BLOCKED"}
    digest = sha(intent)
    # Explicit display of exact private plan locally, not in a tool receipt.
    print("Owner consent preparation only. No live Google calls. One aggregate GA4 report.")
    print(json.dumps({"policy": before["policy"], "metrics": before["metrics"],
                      "scopes": before["scopes"], "commit": commit}, sort_keys=True))
    print("Consent includes primary email identity, read-only analytics, and same-user residual risk.")
    print("Actual account/project binding and independent runtime acceptance remain unverified.")
    need(input("Enter CONSENT " + digest + " or Enter to cancel: ") == "CONSENT " + digest,
         "OWNER_CONSENT_DENIED")
    need(int(time.time()) < intent["expires_at"], "OWNER_CONSENT_EXPIRED")
    after = consent_snapshot(root, commit, inspect(commit))
    need(before == after and int(time.time()) < intent["expires_at"], "OWNER_CONSENT_CONTEXT_CHANGED")
    root = private_path(root)
    # Create-only, non-authorizing receipt. Never named ga4-release.json.
    path = private_path(root / ("ga4-owner-consent-" + commit[:12] + ".json"), must_exist=False)
    need(path.parent == root, "OWNER_CONSENT_PRIVATE_PATH")
    with path.open("xb") as f:
        f.write(json.dumps({"intent": intent, "intent_sha256": digest}, sort_keys=True).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    need(stop_requested(root / "clients.json"), "OWNER_PREPARATION_REQUIRES_STOP")
    guard.audit_profile(root, prepared_only=True)
    return {"status": "OWNER_CONSENT_RECORDED_NOT_RELEASED", "commit": commit,
            "intent_sha256": digest, "technical_release": "BLOCKED", "provider_access": "NOT_RUN"}
