"""`factory merge` (PROPOSAL §8.2). Hosted mode is in `factory.hosted`; this module is local mode.

The merge commit is created without touching `main`, gated in a clean room (a fresh detached
worktree with an allowlisted environment), and `main` moves last, only if the gate passed. An
interruption at any step leaves `main` unchanged or fully merged, and a re-run completes the work.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from factory import policy as pol
from factory.gate import run_gate
from factory.git import FactoryError, factory_dir, fault, git, git_ok, rev, toplevel

MAIN = "main"
MODES = ("local", "github")


def merge(cwd: Path, branch: str, message: str | None) -> int:
    """Merge by the policy's integration mode, read from main: never from the branch merged."""
    root = toplevel(cwd)
    if git("symbolic-ref", "--quiet", "HEAD", cwd=root, check=False) != f"refs/heads/{MAIN}":
        raise FactoryError(f"run `factory merge` from a checkout of {MAIN}, "
                           "never from the branch being merged")
    mode = pol.load(root).get("autonomy", {}).get("integration", "local")
    if mode not in MODES:
        raise FactoryError(f"autonomy.integration must be one of {MODES}, not {mode!r}")
    if mode == "github":
        from factory.hosted import merge_hosted
        return merge_hosted(branch, message)
    return merge_local(root, branch, message)


def merge_local(root: Path, branch: str, message: str | None) -> int:
    pending = factory_dir(root) / "merge-pending.json"
    _finish_interrupted_sync(root, pending)
    if git("status", "--porcelain", "--untracked-files=no", cwd=root):
        raise FactoryError(f"the {MAIN} checkout has uncommitted changes")
    head = rev(f"refs/heads/{branch}", root)
    if not head:
        raise FactoryError(f"no branch named {branch!r}")
    main_before = rev(f"refs/heads/{MAIN}", root)
    cleanroom_root = factory_dir(root) / "cleanroom"
    _remove_cleanrooms(root, cleanroom_root)

    if git_ok("merge-base", "--is-ancestor", head, main_before, cwd=root):
        print(f"factory merge: {branch} is already in {MAIN}; nothing to do", file=sys.stderr)
        return 0

    merge_commit = _create_merge_commit(root, main_before, head, branch, message)
    fault("merge-commit-created")

    cleanroom = cleanroom_root / merge_commit[:12]
    cleanroom_root.mkdir(parents=True, exist_ok=True)
    try:
        git("worktree", "add", "--detach", str(cleanroom), merge_commit, cwd=root)
        fault("cleanroom-created")
        exit_code, record = run_gate(cleanroom, "pr", mode="clean-room")
        if exit_code != 0 or record is None:
            raise FactoryError(f"the merge result failed the pr gate (exit {exit_code}, "
                               f"evidence {'recorded' if record else 'not recorded'}); "
                               f"{MAIN} is unchanged")
        fault("gate-passed")
        # The commit point: an atomic compare-and-swap of the ref, so main moves only from
        # main_before. The checkout is updated afterwards; a re-run finishes an interrupted update.
        _write_json(pending, {"old": main_before, "new": merge_commit})
        fault("pending-recorded")
        if not git_ok("update-ref", f"refs/heads/{MAIN}", merge_commit, main_before, cwd=root):
            pending.unlink()
            raise FactoryError(f"{MAIN} moved during the merge, so this merge was not applied; "
                               "run it again")
        fault("ref-moved")
        _sync_checkout(root, pending)
    finally:
        _remove_cleanrooms(root, cleanroom_root)
    print(f"factory merge: {MAIN} is now {merge_commit[:12]} (evidence {record.stem})",
          file=sys.stderr)
    return 0


def _finish_interrupted_sync(root: Path, pending: Path) -> None:
    """A previous run may have moved main without updating the checkout: finish that update."""
    if not pending.exists():
        return
    if rev(f"refs/heads/{MAIN}", root) == json.loads(pending.read_text())["old"]:
        pending.unlink()  # main never moved, so the checkout was never touched
        return
    print("factory merge: finishing the checkout update of an interrupted merge", file=sys.stderr)
    _sync_checkout(root, pending)


def _sync_checkout(root: Path, pending: Path) -> None:
    """Move the main checkout's index and files from the old main to the current one. A two-way
    read-tree keeps unrelated local edits, and refuses rather than overwrite a conflicting one."""
    old = json.loads(pending.read_text())["old"]
    if not git_ok("read-tree", "-m", "-u", old, f"refs/heads/{MAIN}", cwd=root):
        raise FactoryError(f"{MAIN} is merged, but updating its checkout would overwrite local "
                           "changes. Save what you need (`git stash`), then run `git reset "
                           "--hard` to bring the checkout to the new main")
    fault("synced")
    pending.unlink()


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data) + "\n")
    os.replace(tmp, path)


def _create_merge_commit(root: Path, main: str, head: str, branch: str,
                         message: str | None) -> str:
    proc = subprocess.run(["git", "merge-tree", "--write-tree", main, head], cwd=root,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise FactoryError(f"{branch} does not merge cleanly into {MAIN}; "
                           f"{MAIN} is unchanged:\n{proc.stdout.strip()}")
    tree = proc.stdout.splitlines()[0]
    return git("commit-tree", tree, "-p", main, "-p", head,
               "-m", message or f"Merge branch '{branch}'", cwd=root)


def _remove_cleanrooms(root: Path, cleanroom_root: Path) -> None:
    """Remove clean-room worktrees left by this or an interrupted earlier run."""
    if cleanroom_root.is_dir():
        for path in cleanroom_root.iterdir():
            git("worktree", "remove", "--force", str(path), cwd=root, check=False)
            shutil.rmtree(path, ignore_errors=True)
    git("worktree", "prune", cwd=root)
