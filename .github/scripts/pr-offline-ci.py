#!/usr/bin/env python3
"""Bind the main-branch offline signer to one approved GitHub PR artifact."""

import argparse
from datetime import datetime
import io
import json
import os
import re
import subprocess
import sys
import zipfile

REPOSITORY = "ArmadaOS-Freedom/armadaos-freedom"
APPROVAL_WORKFLOW = ".github/workflows/pr-offline-approval.yml"
WRITE_PERMISSIONS = frozenset(("write", "maintain", "admin"))
CANDIDATE = re.compile(r"armada-offline-candidate-pr([1-9][0-9]{0,9})-attempt([1-9][0-9]*)\.zip")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
MAX_ARTIFACT_BYTES = 12 * 1024**3


class PreviewError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise PreviewError(message)


def _timestamp(value):
    require(isinstance(value, str), "missing GitHub timestamp")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def _repo(repository):
    return repository.get("full_name", "").lower()


def select_artifact(artifacts, attempt):
    matches = [(item, CANDIDATE.fullmatch(item.get("name", ""))) for item in artifacts]
    matches = [(item, match) for item, match in matches if match and int(match[2]) == attempt]
    require(len(matches) <= 1, "PR run has more than one offline candidate")
    return matches[0] if matches else (None, None)


def bind_candidate(run, pr, artifacts, *, run_id, attempt):
    require(run.get("id") == run_id and run.get("run_attempt") == attempt,
            "PR run attempt changed; approve the current build instead")
    require(run.get("event") == "pull_request" and run.get("path") == ".github/workflows/pr.yml"
            and run.get("status") == "completed" and run.get("conclusion") == "success",
            "expected a completed, successful PR workflow")
    repo, fork = run.get("repository") or {}, run.get("head_repository") or {}
    require(_repo(repo) == REPOSITORY.lower() and repo.get("id") and fork.get("id"),
            "workflow repository mismatch")
    artifact, match = select_artifact(artifacts, attempt)
    require(artifact is not None, "PR run has no offline candidate for this attempt")
    number = int(match[1])
    require(pr.get("number") == number and pr.get("state") == "open", "PR is not open")
    base = pr.get("base") or {}
    head = pr.get("head") or {}
    head_sha, merge = run.get("head_sha"), pr.get("merge_commit_sha")
    require(base.get("ref") == "main" and (base.get("repo") or {}).get("id") == repo["id"],
            "PR must target this repository's main branch")
    require(SHA.fullmatch(head_sha or "") and head_sha == head.get("sha")
            and head.get("ref") == run.get("head_branch")
            and (head.get("repo") or {}).get("id") == fork["id"],
            "PR head does not match the workflow")
    require(SHA.fullmatch(merge or ""), "GitHub has not prepared the current PR merge commit")
    related = run.get("pull_requests")
    if related:
        require(number in {item.get("number") for item in related},
                "artifact names a PR unrelated to the workflow")
    origin = artifact.get("workflow_run") or {}
    require(origin.get("id") == run_id and origin.get("repository_id") == repo["id"]
            and origin.get("head_repository_id") == fork["id"] and origin.get("head_sha") == head_sha,
            "artifact does not belong to the selected workflow")
    size, digest, artifact_id = artifact.get("size_in_bytes"), artifact.get("digest"), artifact.get("id")
    require(type(artifact_id) is int and artifact_id > 0 and artifact.get("expired") is False
            and type(size) is int and 0 < size <= MAX_ARTIFACT_BYTES
            and isinstance(digest, str) and DIGEST.fullmatch(digest),
            "candidate artifact is expired or has invalid metadata")
    require(_timestamp(artifact.get("created_at")) >= _timestamp(run.get("run_started_at")),
            "artifact was not uploaded by this attempt")
    return {"run": run_id, "attempt": attempt, "pr": number, "head": head_sha, "merge": merge,
            "artifact": artifact_id, "bytes": size, "digest": digest}


def require_same_candidate(expected, current):
    require(expected == current, "PR or artifact changed after selection; approve the current build")


def require_pr_approval(reviews, *, head, permission):
    """Return the maintainer whose latest verdict approves this exact PR head."""
    latest = {}
    for review in reviews:
        user = review.get("user") or {}
        login = user.get("login")
        state = review.get("state")
        if user.get("type") != "User" or not login:
            continue
        # GitHub returns submitted reviews in chronological order. Comments do
        # not retract an approval; a later verdict from the same reviewer does.
        if state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login.casefold()] = (login, state, review.get("commit_id"))
    for login, state, commit in latest.values():
        if state == "APPROVED" and commit == head and permission(login) in WRITE_PERMISSIONS:
            return login
    raise PreviewError("a maintainer must approve the current PR head in a normal PR review")


def require_approval_run(run):
    require(run.get("event") == "pull_request_review"
            and run.get("path") == APPROVAL_WORKFLOW
            and run.get("status") == "completed" and run.get("conclusion") == "success",
            "expected a completed PR review notification")
    repo, fork = run.get("repository") or {}, run.get("head_repository") or {}
    require(type(run.get("id")) is int and run["id"] > 0
            and _repo(repo) == REPOSITORY.lower() and repo.get("id") and fork.get("id")
            and isinstance(run.get("head_branch"), str) and run["head_branch"]
            and SHA.fullmatch(run.get("head_sha") or ""),
            "PR review notification repository or head is invalid")


def api(path, *args):
    output = subprocess.check_output(["gh", "api", *args, f"repos/{REPOSITORY}/{path}"])
    return json.loads(output)


def current_candidate(run_id, attempt):
    run = api(f"actions/runs/{run_id}")
    require(run.get("run_attempt") == attempt, "PR run was rerun; select the current attempt")
    pages = api(f"actions/runs/{run_id}/artifacts?per_page=100", "--paginate", "--slurp")
    artifacts = [item for page in pages for item in page["artifacts"]]
    artifact, match = select_artifact(artifacts, attempt)
    if artifact is None:
        return None, None
    pr = api(f"pulls/{int(match[1])}")
    return bind_candidate(run, pr, artifacts, run_id=run_id, attempt=attempt), pr


def approval_identity(run, document):
    require_approval_run(run)
    require(isinstance(document, dict)
            and type(document.get("pr")) is int and document["pr"] > 0
            and isinstance(document.get("head"), str) and SHA.fullmatch(document["head"]),
            "PR review notification is not bound to a PR and commit")
    return document["pr"], document["head"]


def approval_document(run):
    pages = api(f"actions/runs/{run['id']}/artifacts?per_page=100", "--paginate", "--slurp")
    artifacts = [item for page in pages for item in page["artifacts"]
                 if item.get("name") == "armada-offline-pr-approval"]
    require(len(artifacts) == 1, "PR review notification has no unique identity artifact")
    artifact = artifacts[0]
    origin = artifact.get("workflow_run") or {}
    require(artifact.get("expired") is False and origin.get("id") == run["id"]
            and type(artifact.get("size_in_bytes")) is int
            and 0 < artifact["size_in_bytes"] <= 65536,
            "PR review notification artifact is invalid")
    data = subprocess.check_output(
        ["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact['id']}/zip"], timeout=30)
    require(len(data) <= 65536, "PR review notification download is too large")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            require(archive.namelist() == ["approval.json"],
                    "PR review notification archive has unexpected content")
            document = json.loads(archive.read("approval.json"))
    except (zipfile.BadZipFile, UnicodeDecodeError) as error:
        raise PreviewError("PR review notification archive is invalid") from error
    return document


def pr_for_run(run):
    number, approved_head = approval_identity(run, approval_document(run))
    pr = api(f"pulls/{number}")
    head = pr.get("head") or {}
    require(pr.get("number") == number and pr.get("state") == "open"
            and head.get("sha") == approved_head
            and head.get("ref") == run["head_branch"]
            and (head.get("repo") or {}).get("id") == run["head_repository"]["id"],
            "approved PR head is no longer current")
    return pr


def latest_successful_build(pr):
    head = (pr.get("head") or {}).get("sha")
    require(isinstance(head, str) and SHA.fullmatch(head), "PR head is invalid")
    response = api("actions/workflows/pr.yml/runs", "--method", "GET",
                   "-f", "event=pull_request", "-f", f"head_sha={head}", "-f", "per_page=1")
    runs = response.get("workflow_runs")
    require(isinstance(runs, list), "GitHub did not return PR workflow runs")
    if not runs or runs[0].get("status") != "completed" or runs[0].get("conclusion") != "success":
        return None
    return runs[0]


def maintainer_permission(login):
    answer = api(f"collaborators/{login}/permission")
    permission = answer.get("permission")
    require(isinstance(permission, str), "GitHub did not return the reviewer's repository permission")
    return permission


def approved_candidate(run_id, attempt, *, required=True):
    candidate, pr = current_candidate(run_id, attempt)
    if candidate is None:
        return None, pr
    pages = api(f"pulls/{candidate['pr']}/reviews?per_page=100", "--paginate", "--slurp")
    reviews = [review for page in pages for review in page]
    try:
        require_pr_approval(reviews, head=candidate["head"], permission=maintainer_permission)
    except PreviewError:
        if required:
            raise
        print(f"PR #{candidate['pr']} is waiting for a maintainer to approve its current head.")
        return None, pr
    return candidate, pr


def candidate_link(candidate):
    return (f"https://github.com/{REPOSITORY}/actions/runs/{candidate['run']}"
            f"/artifacts/{candidate['artifact']}")


def step_output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        print(f"{name}={value}", file=stream)


def _positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive number")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("select", "approved", "recheck", "comment"):
        command = modes.add_parser(mode)
        if mode == "approved":
            command.add_argument("--approval-run", type=_positive, required=True)
        else:
            command.add_argument("--run", type=_positive, required=True)
            command.add_argument("--attempt", type=_positive, required=True)
        if mode not in ("select", "approved"):
            command.add_argument("--expected", required=True)
        if mode == "comment":
            command.add_argument("--signing-run", type=_positive, required=True)
            command.add_argument("--artifact", type=_positive, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "approved":
            approval_run = api(f"actions/runs/{args.approval_run}")
            require(approval_run.get("id") == args.approval_run, "approval run changed")
            pr = pr_for_run(approval_run)
            build = latest_successful_build(pr)
            if build is None:
                print("The current PR head has no completed, successful build yet.")
                return 0
            args.run, args.attempt = build["id"], build["run_attempt"]
            args.mode = "select"
        candidate, pr = approved_candidate(args.run, args.attempt,
                                           required=args.mode != "select")
        if args.mode == "select":
            if candidate is None:
                print("No offline candidate for this PR run attempt.")
                return 0
            step_output("candidate", json.dumps(candidate, separators=(",", ":")))
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
                print(f"### Approved offline test package for PR #{candidate['pr']}\n\n"
                      f"- PR head: `{candidate['head']}`\n"
                      f"- Built merge: `{candidate['merge']}`\n"
                      f"- [Unsigned CI artifact]({candidate_link(candidate)}) (attempt {args.attempt})\n"
                      f"- Artifact digest: `{candidate['digest']}`", file=stream)
            return 0
        expected = json.loads(args.expected)
        if args.mode == "comment" and candidate != expected:
            print("The approved build is no longer current; not posting its link.")
            return 0
        require_same_candidate(expected, candidate)
        if args.mode == "comment":
            marker = "<!-- armada-pr-offline-preview -->"
            prefix = f"https://github.com/{REPOSITORY}/actions/runs/{args.signing_run}"
            body = (f"{marker}\n### Signed PR offline test package / PR 离线测试包\n\n"
                    f"[Download ZIP / 下载升级包]({prefix}/artifacts/{args.artifact})\n\n"
                    f"PR head: `{candidate['head']}` · Built merge: `{candidate['merge']}`\n\n"
                    "Sign in to GitHub to download. Open the ZIP in the Freedom Installer's "
                    "Offline upgrade page, on a compatible ARMADA_BOOT test device. "
                    "This is not a release or a first-install image.\n\n"
                    "登录 GitHub 下载。请用 Freedom 安装助手的「离线升级」打开 ZIP，"
                    "仅在匹配的 ARMADA_BOOT 测试设备上使用；不是正式发行版或首次安装包。")
            path = f"issues/{candidate['pr']}/comments"
            pages = api(f"{path}?per_page=100", "--paginate", "--slurp")
            existing = next((comment for page in pages for comment in page
                             if (comment.get("user") or {}).get("login") == "github-actions[bot]"
                             and (comment.get("body") or "").startswith(marker)), None)
            if existing:
                run_ids = re.findall(r"/actions/runs/([1-9][0-9]*)/artifacts/", existing["body"])
                if run_ids and int(run_ids[0]) > args.signing_run:
                    return 0
                api(f"issues/comments/{existing['id']}", "-X", "PATCH", "-f", f"body={body}")
            else:
                api(path, "-X", "POST", "-f", f"body={body}")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"PR offline preview: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
