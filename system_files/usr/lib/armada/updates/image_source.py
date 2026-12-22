"""Authenticated online acquisition of an update image into an existing repo."""
import logging
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

from .boot_context import _read_regular
from .channel_source import fetch_update
from .deployment_store import (
    DeploymentError,
    _binding_of,
    _gi,
    _initialize_writable_sysroot,
    _new_sysroot,
    _require_nonsymlink_dir,
    _validate_commit_metadata,
)
from .signature import DEFAULT_TRUSTED_KEY

_PULL_TIMEOUT = 7200
# A pull that exits with an error (for example a dropped connection while a
# 6+ GB image streams in) is retried in the same staging repository, where the
# layers already committed by an earlier attempt are reused instead of being
# downloaded again.  Timeouts, signals and spawn failures are not retried.
_PULL_RETRY_DELAYS = (15, 60)
_sleep = time.sleep
_ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "LC_ALL": "C",
    "HOME": "/root",
}

_log = logging.getLogger("armada.image_source")


class ImageSourceError(RuntimeError):
    pass


class CommandFailedError(ImageSourceError):
    """A command ran to completion but returned a non-zero status."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def _paths(sysroot_path, work_dir):
    if not isinstance(sysroot_path, (str, Path)) or not isinstance(work_dir, (str, Path)):
        raise ImageSourceError("sysroot_path and work_dir must be paths")
    root, work = Path(sysroot_path), Path(work_dir)
    if not root.is_absolute() or not work.is_absolute():
        raise ImageSourceError("sysroot_path and work_dir must be absolute")
    _require_nonsymlink_dir(root)
    _require_nonsymlink_dir(root, "ostree", "repo")
    if work.is_symlink() or work.exists():
        raise ImageSourceError(f"work_dir must be a new leaf: {work}")
    _require_nonsymlink_dir(work.parent)
    for protected in (root / "ostree", root / "boot"):
        if work == protected or protected in work.parents:
            raise ImageSourceError(f"work_dir may not be inside {protected}")
    try:
        work.mkdir(mode=0o700)
    except OSError as exc:
        raise ImageSourceError(f"cannot create work_dir {work}: {exc}") from exc
    return root, work


def _kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _run_command(command, log_path):
    log_path = Path(log_path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(log_path, flags, 0o600)
    except OSError as exc:
        raise ImageSourceError(f"cannot create log {log_path}: {exc}") from exc
    with os.fdopen(fd, "wb") as log:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, env=_ENV, shell=False,
                start_new_session=True,
            )
        except OSError as exc:
            raise ImageSourceError(f"cannot start command; log {log_path}: {exc}") from exc
        try:
            status = process.wait(timeout=_PULL_TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            _kill_group(process)
            raise ImageSourceError(f"command timed out; log retained at {log_path}") from exc
        except BaseException:
            _kill_group(process)
            raise
    if status != 0:
        raise CommandFailedError(
            f"command failed with status {status}; log {log_path}", status
        )
    return log_path


def _pull(repo, pull_ref, work):
    work = Path(work)
    command = [
        "/usr/bin/bootc", "internals", "ostree-ext", "container", "image",
        "pull", "--auth-anonymous", "--ostree-digestfile", str(work / "commit"),
        str(repo), pull_ref,
    ]
    return _run_command(command, work / "pull.log")


_LAYER_REF_PREFIX = "ostree/container/blob/"
_LAYER_IN_ERROR = re.compile(rb"layer blob (sha256:[0-9a-f]{64})")


def _layer_refs(repo):
    """Return the container layer refs present in a staging repository."""
    try:
        result = subprocess.run(
            ["/usr/bin/ostree", "refs", f"--repo={repo}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=_ENV, shell=False,
            timeout=300, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ImageSourceError(f"cannot list staging refs in {repo}: {exc}") from exc
    if result.returncode != 0:
        raise ImageSourceError(
            f"cannot list staging refs in {repo}: status {result.returncode}"
        )
    return {
        line.strip() for line in result.stdout.decode("utf-8", "replace").splitlines()
        if line.strip().startswith(_LAYER_REF_PREFIX)
    }


def _layer_ref(digest):
    return _LAYER_REF_PREFIX + digest.decode("ascii").replace(":", "_3A_")


def _drop_failed_layers(repo, before, log_path):
    """Forget layers the failed attempt may have committed unverified.

    The importer commits a layer before its blob digest is confirmed, so a
    layer that failed verification can already be present under its declared
    digest and would be skipped by the next attempt.  Refs created by the
    failed attempt for layers named in its error are deleted; when the error
    names no layer, every ref the attempt created is deleted.  Layers that
    completed in earlier attempts are kept.
    """
    added = _layer_refs(repo) - before
    if not added:
        return []
    try:
        with open(log_path, "rb") as log:
            text = log.read()
    except OSError as exc:
        raise ImageSourceError(f"cannot read pull log {log_path}: {exc}") from exc
    named = {_layer_ref(m.group(1)) for m in _LAYER_IN_ERROR.finditer(text)}
    doomed = sorted(added & named) if named else sorted(added)
    for ref in doomed:
        try:
            result = subprocess.run(
                ["/usr/bin/ostree", "refs", f"--repo={repo}", "--delete", ref],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, env=_ENV, shell=False,
                timeout=300, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ImageSourceError(f"cannot delete staging ref {ref}: {exc}") from exc
        if result.returncode != 0:
            raise ImageSourceError(
                f"cannot delete staging ref {ref}: status {result.returncode}"
            )
    return doomed


def _pull_with_retry(repo, pull_ref, work):
    """Run ``_pull`` into one staging repo, retrying ordinary failures.

    Only a pull that exited by itself with a positive status is retried.  The
    previous attempt's log is kept as ``pull-<n>.log``, layers it may have
    committed without verification are forgotten, and any digest file is
    removed so that only a completed attempt can report a commit.
    """
    work = Path(work)
    attempts = len(_PULL_RETRY_DELAYS) + 1
    for attempt in range(1, attempts + 1):
        before = _layer_refs(repo)
        try:
            return _pull(repo, pull_ref, work)
        except CommandFailedError as exc:
            if exc.status <= 0 or attempt == attempts:
                raise
            delay = _PULL_RETRY_DELAYS[attempt - 1]
            kept = work / f"pull-{attempt}.log"
            try:
                os.rename(work / "pull.log", kept)
                (work / "commit").unlink(missing_ok=True)
            except OSError as move_exc:
                raise ImageSourceError(
                    f"cannot prepare pull retry after {exc}: {move_exc}"
                ) from exc
            dropped = _drop_failed_layers(repo, before, kept)
            _log.warning(
                "image pull attempt %d/%d failed (%s); dropped %d unverified "
                "layer ref(s); retrying in %ds with the same staging repository",
                attempt, attempts, exc, len(dropped), delay,
            )
            _sleep(delay)
    raise AssertionError("unreachable")


def _read_commit(work):
    path = Path(work) / "commit"
    try:
        raw = _read_regular(path, 256)
        digest = raw.decode("ascii").strip()
    except Exception as exc:
        raise ImageSourceError(f"invalid pull digest file {path}: {exc}") from exc
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ImageSourceError(f"non-canonical commit digest in {path}")
    return digest


def _commit_digest(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ImageSourceError(f"{field} must be 64 lowercase hexadecimal characters")
    return value


def _validate_repo_commit(repo, digest, package):
    ok, variant, state = repo.load_commit(digest)
    if not ok or variant is None or int(state) != 0:
        raise ImageSourceError(f"pulled commit is unavailable or partial: {digest}")
    try:
        _validate_commit_metadata(
            variant, package["ociDigest"], package["sourceRevision"], package["version"]
        )
    except DeploymentError as exc:
        raise ImageSourceError(str(exc)) from exc


def _remove_stage(stage):
    """Drop a disposable staging repo without replacing the live error."""
    try:
        shutil.rmtree(stage)
    except Exception as exc:
        _log.warning("cannot remove staging repo %s: %s", stage, exc)
        return exc
    return None


def _import_verified(destination_repo, pull_ref, work, expected_commit, validate):
    work = Path(work)
    stage = work / "staging-repo"
    try:
        stage.mkdir(mode=0o700, exist_ok=False)
    except OSError as exc:
        raise ImageSourceError(f"cannot create staging repo {stage}: {exc}") from exc
    try:
        _run_command(
            ["/usr/bin/ostree", "init", f"--repo={stage}", "--mode=bare"],
            work / "init.log",
        )
        pull_log = _pull_with_retry(stage, pull_ref, work)
        digest = _read_commit(work)
        if digest != expected_commit:
            raise ImageSourceError(f"pulled commit does not match channel; log {pull_log}")
        validate(stage, digest)
        _run_command(
            [
                "/usr/bin/ostree", "pull-local", f"--repo={destination_repo}",
                "--untrusted", "--disable-verify-bindings", str(stage), digest,
            ],
            work / "import.log",
        )
    except BaseException:
        # The staging repo is disposable; only it is removed.  The command
        # logs beside it stay for diagnosis and the original error wins even
        # when the cleanup itself fails.
        _remove_stage(stage)
        raise
    cleanup_error = _remove_stage(stage)
    if cleanup_error is not None:
        raise ImageSourceError(
            f"cannot remove staging repo {stage}: {cleanup_error}"
        ) from cleanup_error
    return pull_log


def fetch_online_image(*, channel_url, signature_url, expected_channel, model,
                       updater_version, sysroot_path, work_dir,
                       current_commit=None, trusted_key=DEFAULT_TRUSTED_KEY):
    """Authenticate and download an image; never deploy or activate it.

    ``current_commit`` is the commit the running deployment boots.  It is
    compared with the signed package metadata before any staging work is
    prepared, so an unchanged commit skips the pull and reports ``up_to_date``
    only from authenticated material.
    """
    if current_commit is not None:
        _commit_digest(current_commit, "current_commit")
    acquired = fetch_update(
        channel_url, signature_url, expected_channel=expected_channel,
        model=model, updater_version=updater_version, trusted_key=trusted_key,
    )
    channel, package = acquired["channel"], acquired["package"]
    digest = package["ostreeCommit"]
    if current_commit is not None and current_commit == digest:
        return {
            "channel": channel, "package": package,
            "commit": digest, "phase": "up_to_date",
        }
    oci_digest = package["ociDigest"]
    origin_ref = (
        "ostree-image-signed:docker://ghcr.io/armadaos-freedom/"
        f"armadaos-freedom:{expected_channel}@{oci_digest}"
    )
    pull_ref = (
        "ostree-image-signed:docker://ghcr.io/armadaos-freedom/"
        f"armadaos-freedom@{oci_digest}"
    )
    try:
        root, work = _paths(sysroot_path, work_dir)
    except DeploymentError as exc:
        raise ImageSourceError(str(exc)) from exc
    Gio, GLib, OSTree = _gi()
    try:
        sysroot = _new_sysroot(Gio, OSTree, root)
    except DeploymentError as exc:
        raise ImageSourceError(str(exc)) from exc
    try:
        _initialize_writable_sysroot(sysroot, root)
    except DeploymentError as exc:
        raise ImageSourceError(str(exc)) from exc
    ok, locked = sysroot.try_lock()
    if not (ok and locked):
        raise ImageSourceError("sysroot busy: try_lock not acquired")
    try:
        if not sysroot.load(None):
            raise ImageSourceError("sysroot load failed")
        before = [_binding_of(dep) for dep in (sysroot.get_deployments() or [])]
        ok, repo = sysroot.get_repo(None)
        if not ok or repo is None:
            raise ImageSourceError("no repo in sysroot")
        repo_file = repo.get_path()
        raw_repo = repo_file.get_path() if repo_file is not None else None
        expected_repo = root / "ostree" / "repo"
        if not raw_repo:
            raise ImageSourceError(f"unexpected sysroot repository path: {raw_repo!r}")
        try:
            same_repo = os.path.samefile(raw_repo, expected_repo)
        except OSError as exc:
            raise ImageSourceError(
                f"cannot verify sysroot repository identity {raw_repo!r}: {exc}"
            ) from exc
        if not same_repo:
            raise ImageSourceError(f"unexpected sysroot repository path: {raw_repo!r}")

        def _validate_stage(stage_path, stage_digest):
            stage_repo = OSTree.Repo.new(Gio.File.new_for_path(str(stage_path)))
            if not stage_repo.open(None):
                raise ImageSourceError(f"cannot open staging repository {stage_path}")
            _validate_repo_commit(stage_repo, stage_digest, package)

        log_path = _import_verified(expected_repo, pull_ref, work, digest, _validate_stage)
        if not sysroot.load(None):
            raise ImageSourceError("sysroot reload after pull failed")
        after = [_binding_of(dep) for dep in (sysroot.get_deployments() or [])]
        if after != before:
            raise ImageSourceError("deployment bindings changed during image pull")
        ok, repo = sysroot.get_repo(None)
        if not ok or repo is None:
            raise ImageSourceError("no repo in sysroot")
        _validate_repo_commit(repo, digest, package)
        return {
            "channel": channel, "package": package, "originRef": origin_ref,
            "repo": str(expected_repo), "commit": digest,
            "pullLog": str(log_path), "phase": "downloaded",
        }
    finally:
        sysroot.unlock()
