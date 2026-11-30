"""Synthetic QA evidence and owner-consent tests, no external network."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from marketing_engine import ga4_owner_release as q, current_profile_ga4 as pilot
from marketing_engine.core import Blocked

COMMIT = "1" * 40
TREE = "2" * 40

def pr():
    repo = {"id": q.REPO_ID, "full_name": "Yolol100/MarketingEngine", "private": False}
    return {"id": q.PR_ID, "number": 3, "state": "open", "draft": True, "user": {"id": q.OWNER_ID},
            "head": {"repo": repo, "ref": q.BRANCH, "sha": COMMIT},
            "base": {"repo": repo, "ref": q.BASE_BRANCH, "sha": q.BASE_COMMIT}}

def review():
    state = {"code_review": {"commit_sha": COMMIT, "status": "completed", "has_any_findings": False,
                             "has_unresolved_findings": False},
             "security_review": {"commit_sha": None, "status": None, "has_any_findings": None,
                                 "has_unresolved_findings": None}}
    return {"id": q.SUMMARY_ID, "issue_url": q.API + "/issues/3",
            "user": {"id": q.BOT_ID, "type": "Bot", "login": q.BOT_LOGIN},
            "performed_via_github_app": {"id": q.BOT_APP_ID, "slug": "chatgpt-codex-connector"},
            "body": "<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 " +
                    json.dumps(state) + " -->\n", "updated_at": "2026-01-01T00:00:00Z"}

def run():
    return {"id": 99, "workflow_id": q.WORKFLOW_ID, "head_sha": COMMIT, "head_branch": q.BRANCH,
            "path": q.WORKFLOW_PATH, "event": "push", "repository": {"id": q.REPO_ID},
            "head_repository": {"id": q.REPO_ID}, "status": "completed", "conclusion": "success",
            "run_attempt": 1, "updated_at": "2026-01-01T00:00:00Z"}

def jobs():
    return {"total_count": 4, "jobs": [
        {"name": name, "head_sha": COMMIT, "run_attempt": 1, "status": "completed", "conclusion": "success",
         "steps": [{"name": step, "status": "completed", "conclusion": "success"}
                   for step in sorted(q.REQUIRED_STEPS | (q.WINDOWS_STEPS if name ==
                   "offline-tests (windows-latest, 3.11)" else set()))]}
        for name in sorted(q.JOBS)]}

class PublicQATests(unittest.TestCase):
    def test_pr_exact_identity_and_base(self):
        q.check_pr(pr(), COMMIT)
        for mutate in ("sha", "ref", "repo"):
            data = pr()
            data["head"][mutate] = "wrong" if mutate != "repo" else {"id": 1}
            with self.assertRaises(Blocked):
                q.check_pr(data, COMMIT)
        with self.assertRaises(Blocked):
            q.check_pr(dict(pr(), draft=False), COMMIT)

    def test_authentic_bot_and_exact_clean_review(self):
        self.assertEqual(q.check_review(review(), COMMIT)["review"], "COMPLETED_NO_FINDINGS")
        for key, value in (("id", 0), ("user", {"id": q.BOT_ID, "type": "User", "login": q.BOT_LOGIN}),
                           ("performed_via_github_app", {"id": 0}), ("issue_url", q.API + "/issues/4")):
            with self.subTest(key=key), self.assertRaises(Blocked):
                q.check_review(dict(review(), **{key: value}), COMMIT)
        for source, replacement in ((COMMIT, "3"*40), ('"completed"', '"running"'),
                                     ('"has_any_findings": false', '"has_any_findings": true'),
                                     ('"has_unresolved_findings": false', '"has_unresolved_findings": null')):
            data = review()
            data["body"] = data["body"].replace(source, replacement, 1)
            with self.assertRaises(Blocked):
                q.check_review(data, COMMIT)
        with self.assertRaises(Blocked):
            q.check_review(dict(review(), body=review()["body"] * 2), COMMIT)

    def test_ci_latest_not_older_green(self):
        self.assertEqual(q.select_run({"total_count":1,"workflow_runs":[run()]}, COMMIT)["id"], 99)
        newer = dict(run(), id=100, status="in_progress", conclusion=None)
        with self.assertRaisesRegex(Blocked, "CI_NOT_GREEN"):
            q.select_run({"total_count":2,"workflow_runs":[newer, run()]}, COMMIT)
        with self.assertRaises(Blocked):
            q.select_run({"total_count":11,"workflow_runs":[run()]}, COMMIT)

    def test_ci_matrix_and_required_steps(self):
        self.assertEqual(q.check_jobs(jobs(),run(),COMMIT)["status"], "SUCCESS")
        for key, value in (("run_attempt",2),("head_sha","3"*40),("conclusion","failure"),
                           ("name","fake")):
            data = jobs()
            data["jobs"][0][key] = value
            with self.assertRaises(Blocked):
                q.check_jobs(data,run(),COMMIT)
        data = jobs()
        data["jobs"][0]["steps"][0]["conclusion"] = "skipped"
        with self.assertRaises(Blocked):
            q.check_jobs(data,run(),COMMIT)
        data = jobs()
        data["jobs"][0]["steps"].pop()
        with self.assertRaises(Blocked):
            q.check_jobs(data,run(),COMMIT)

    def test_workflow_pinned_and_tree_complete(self):
        c = {"sha":COMMIT,"commit":{"tree":{"sha":TREE}}}
        t = {"sha":TREE,"truncated":False,"tree":[{"path":q.WORKFLOW_PATH,"type":"blob","mode":"100644",
             "sha":q.WORKFLOW_BLOB,"size":12}]}
        self.assertEqual(q.remote_files(c,t,COMMIT)[0], TREE)
        for change in ({"truncated":True},{"sha":"3"*40}):
            with self.assertRaises(Blocked):
                q.remote_files(c,dict(t,**change),COMMIT)
        for change in ({"sha":"3"*40},{"mode":"120000"},{"path":"../escape"}):
            data = copy.deepcopy(t)
            data["tree"][0].update(change)
            with self.assertRaises(Blocked):
                q.remote_files(c,data,COMMIT)

    def test_source_exact_bytes_and_no_untracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/".git").mkdir()
            (root/".git"/"HEAD").write_text(COMMIT,encoding="ascii")
            data = b"print('fixture')\n"
            (root/"fixture.py").write_bytes(data)
            files={"fixture.py":(q.git_blob(data),len(data))}
            self.assertEqual(q.check_source(root,COMMIT,files)["files"],1)
            (root/"fixture.py").write_bytes(data.replace(b"\n",b"\r\n"))
            with self.assertRaises(Blocked):
                q.check_source(root,COMMIT,files)
            (root/"fixture.py").write_bytes(data)
            (root/"extra.py").touch()
            with self.assertRaisesRegex(Blocked,"UNTRACKED_SOURCE"):
                q.check_source(root,COMMIT,files)
            (root/"extra.py").unlink()
            (root/"extra").mkdir()
            with self.assertRaisesRegex(Blocked,"UNTRACKED_SOURCE"):
                q.check_source(root,COMMIT,files)
            (root/"extra").rmdir()
            (root/"fixture.py").unlink()
            with self.assertRaisesRegex(Blocked,"SOURCE_MISSING"):
                q.check_source(root,COMMIT,files)

    def test_preflight_independent_review_blocked_even_if_ci_passes(self):
        class Fixture:
            def get(self,path):
                if path=="/pulls/3": return pr()
                if path.startswith("/commits/"): return {"sha":COMMIT,"commit":{"tree":{"sha":TREE}}}
                if path.startswith("/git/trees/"): return {"sha":TREE}
                if path.startswith("/actions/runs?"): return {"total_count":1,"workflow_runs":[run()]}
                if "/jobs?" in path: return jobs()
                if path.startswith("/actions/runs/"): return run()
                if path.startswith("/issues/comments/"):
                    data=review()
                    data["body"]=data["body"].replace('"completed"','"running"')
                    return data
                raise AssertionError(path)
        with patch.object(q,"remote_files",return_value=(TREE,{})), patch.object(q,"check_source",return_value={"files":120}):
            r=q.inspect(COMMIT,api=Fixture())
        self.assertEqual(r["ci"],"PASS")
        self.assertEqual(r["code_review"],"BLOCKED")
        self.assertEqual(r["automated_code_qa"],"BLOCKED")
        self.assertEqual(r["technical_release"],"BLOCKED")

    def test_consent_cannot_substitute_for_review_or_live_release(self):
        with self.assertRaisesRegex(Blocked,"OWNER_QA_NOT_CLEAR"):
            q.consent_snapshot(Path("unused"),COMMIT,{"commit":COMMIT,"automated_code_qa":"BLOCKED"})
        with patch.object(pilot,"owner_terminal_ready",return_value=False), patch.object(q,"inspect") as read:
            with self.assertRaisesRegex(Blocked,"INTERACTIVE_WINDOWS_TERMINAL_REQUIRED"):
                q.confirm_owner(Path("unused"),COMMIT)
            read.assert_not_called()
        self.assertFalse(pilot.CURRENT_PROFILE_GA4_RELEASED)
        self.assertIsNone(q.guard.TRUSTED_REVIEWER_KEY)
