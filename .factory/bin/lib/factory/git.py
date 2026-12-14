"""Thin helpers around the git command line."""

import os
import signal
import subprocess
from pathlib import Path


class FactoryError(Exception):
    """A refusal or failure to report to the user, without a traceback."""


def git(*args: str, cwd: Path, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise FactoryError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def git_ok(*args: str, cwd: Path) -> bool:
    """True when the git command exits 0; for yes/no questions such as `merge-base --is-ancestor`."""
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True).returncode == 0


def toplevel(cwd: Path) -> Path:
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise FactoryError(f"{cwd} is not inside a git repository")
    return Path(proc.stdout.strip())


def factory_dir(cwd: Path) -> Path:
    """Execution state shared by every worktree: <git-common-dir>/factory."""
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)
    return Path(common) / "factory"


def is_clean(cwd: Path) -> bool:
    """True when there are no uncommitted or untracked files (ignored files do not count), and
    no tracked file is hidden from `git status` by the assume-unchanged or skip-worktree flags."""
    hidden = [l for l in git("ls-files", "-v", cwd=cwd).splitlines() if l[:1] in "hsS"]
    return not hidden and git("status", "--porcelain", cwd=cwd) == ""


def rev(ref: str, cwd: Path) -> str:
    return git("rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=cwd)


def fault(point: str) -> None:
    """Test-only fault injection: die abruptly at a named point when FACTORY_FAULT names it."""
    if os.environ.get("FACTORY_FAULT") == point:
        os.kill(os.getpid(), signal.SIGKILL)
