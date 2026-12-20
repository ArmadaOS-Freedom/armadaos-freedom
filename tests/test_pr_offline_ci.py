"""Trust boundary for handing a fork PR build to the default-branch signer."""

import importlib.util
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "ArmadaOS-Freedom/armadaos-freedom"
HEAD = "a" * 40
MERGE = "b" * 40
DIGEST = "sha256:" + "c" * 64
SCRIPT = ROOT / ".github/scripts/pr-offline-ci.py"


def load_ci():
    spec = importlib.util.spec_from_file_location("pr_offline_ci", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture():
    repo = {"id": 11, "full_name": REPOSITORY}
    fork = {"id": 12, "full_name": "contributor/armadaos-freedom"}
    run = {"id": 900, "repository": repo, "head_repository": fork,
           "head_sha": HEAD, "head_branch": "tablet-fix", "event": "pull_request",
           "status": "completed", "conclusion": "success", "run_attempt": 2,
           "run_started_at": "2026-12-19T10:00:00Z", "path": ".github/workflows/pr.yml",
           "pull_requests": []}
    pr = {"number": 45, "state": "open", "merge_commit_sha": MERGE,
          "head": {"sha": HEAD, "ref": "tablet-fix", "repo": fork},
          "base": {"ref": "main", "repo": repo}}
    artifact = {"id": 123, "name": "armada-offline-candidate-pr45-attempt2.zip",
                "expired": False, "size_in_bytes": 65536, "digest": DIGEST,
                "created_at": "2026-12-19T11:00:00Z",
                "workflow_run": {"id": 900, "repository_id": 11,
                                 "head_repository_id": 12, "head_sha": HEAD}}
    return run, pr, [artifact]


class PreviewCiTests(unittest.TestCase):
    def test_public_fork_run_binds_sha_attempt_and_artifact(self):
        ci = load_ci()
        run, pr, artifacts = fixture()
        self.assertEqual(ci.bind_candidate(run, pr, artifacts, run_id=900, attempt=2), {
            "run": 900, "attempt": 2, "pr": 45, "head": HEAD, "merge": MERGE,
            "artifact": 123, "bytes": 65536, "digest": DIGEST,
        })

    def test_old_build_another_workflow_or_mismatched_artifact_cannot_sign(self):
        ci = load_ci()
        for mutate in (
            lambda run, pr, art: run.update(run_attempt=3),
            lambda run, pr, art: run.update(path=".github/workflows/other.yml"),
            lambda run, pr, art: run.update(conclusion="failure"),
            lambda run, pr, art: pr["head"].update(sha="d" * 40),
            lambda run, pr, art: pr["head"]["repo"].update(id=22),
            lambda run, pr, art: pr.update(state="closed"),
            lambda run, pr, art: art[0].update(expired=True),
            lambda run, pr, art: art[0].update(created_at="2026-12-18T23:59:00Z"),
            lambda run, pr, art: art[0]["workflow_run"].update(id=901),
            lambda run, pr, art: art.append(dict(art[0], id=124)),
        ):
            run, pr, artifacts = fixture()
            mutate(run, pr, artifacts)
            with self.subTest(run=run, pr=pr, artifacts=artifacts):
                with self.assertRaises(ci.PreviewError):
                    ci.bind_candidate(run, pr, artifacts, run_id=900, attempt=2)

    def test_recheck_rejects_changed_merge_or_artifact(self):
        ci = load_ci()
        run, pr, artifacts = fixture()
        selected = ci.bind_candidate(run, pr, artifacts, run_id=900, attempt=2)
        for changed in (dict(selected, merge="e" * 40), dict(selected, artifact=124),
                        dict(selected, digest="sha256:" + "f" * 64)):
            with self.assertRaises(ci.PreviewError):
                ci.require_same_candidate(selected, changed)

    def test_current_head_requires_a_maintainer_pr_approval(self):
        ci = load_ci()

        def review(state="APPROVED", *, commit=HEAD, login="maintainer", kind="User"):
            return {"state": state, "commit_id": commit,
                    "user": {"id": 37, "login": login, "type": kind}}

        for permission in ("write", "maintain", "admin"):
            with self.subTest(permission=permission):
                self.assertEqual("maintainer", ci.require_pr_approval(
                    [review()], head=HEAD, permission=lambda _: permission))
        self.assertEqual("maintainer", ci.require_pr_approval(
            [review(), review("COMMENTED")], head=HEAD, permission=lambda _: "write"))
        for reviews, permission in (
            ([], "write"),
            ([review(commit="e" * 40)], "write"),
            ([review(kind="Bot")], "write"),
            ([review()], "read"),
            ([review()], "triage"),
            ([review(), review("CHANGES_REQUESTED")], "write"),
            ([review(), review("DISMISSED")], "write"),
        ):
            with self.subTest(reviews=reviews, permission=permission):
                with self.assertRaises(ci.PreviewError):
                    ci.require_pr_approval(reviews, head=HEAD, permission=lambda _: permission)

    def test_only_a_completed_pr_review_notification_can_start_the_signer(self):
        ci = load_ci()
        run, _, _ = fixture()
        run.update(event="pull_request_review", path=".github/workflows/pr-offline-approval.yml")
        ci.require_approval_run(run)
        self.assertEqual((45, HEAD), ci.approval_identity(run, {"pr": 45, "head": HEAD}))
        for document in (None, {}, {"pr": "45", "head": HEAD},
                         {"pr": 45, "head": "not-a-sha"}):
            with self.subTest(document=document):
                with self.assertRaises(ci.PreviewError):
                    ci.approval_identity(run, document)
        for mutate in (
            lambda: run.update(event="pull_request"),
            lambda: run.update(path=".github/workflows/pr.yml"),
            lambda: run.update(conclusion="failure"),
            lambda: run.update(status="in_progress"),
            lambda: run["repository"].update(full_name="other/repository"),
            lambda: run.update(head_repository=None),
        ):
            original = run.copy()
            original["repository"] = run["repository"].copy()
            mutate()
            with self.subTest(run=run):
                with self.assertRaises(ci.PreviewError):
                    ci.require_approval_run(run)
            run.clear()
            run.update(original)

        _, pr, _ = fixture()
        with mock.patch.object(ci, "approval_document", return_value={"pr": 45, "head": HEAD}), \
                mock.patch.object(ci, "api", return_value=pr):
            self.assertIs(pr, ci.pr_for_run(run))
            pr["head"]["sha"] = "e" * 40
            with self.assertRaises(ci.PreviewError):
                ci.pr_for_run(run)
