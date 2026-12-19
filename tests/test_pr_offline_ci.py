"""Trust boundary for handing a fork PR build to the default-branch signer."""

import importlib.util
from pathlib import Path
import unittest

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

    def test_requires_recorded_approval_for_the_signing_environment(self):
        ci = load_ci()
        def review(state, environment):
            return {"state": state, "environments": [{"name": environment, "id": 55}],
                    "user": {"id": 37, "login": "maintainer", "type": "User"}}
        approval = [review("approved", "pr-offline-signing")]
        ci.require_approval(approval)
        for who in ({"author": "MAINTAINER"}, {"trigger_actor": "maintainer"}):
            with self.assertRaises(ci.PreviewError):
                ci.require_approval(approval, **who)
        for reviews in ([], [review("approved", "production")],
                        [review("rejected", "pr-offline-signing")],
                        [review("approved", "pr-offline-signing"),
                         review("rejected", "pr-offline-signing")]):
            with self.assertRaises(ci.PreviewError):
                ci.require_approval(reviews)
