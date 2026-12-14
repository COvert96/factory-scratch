"""`factory merge` in hosted mode (PROPOSAL §8.2, §8.4 item 4).

GitHub is the authority: the ruleset requires the `gate` check from GitHub Actions, in strict mode.
This command only keeps the agent on that path. It updates first and checks last:
1. stop the line: the latest `gate` on `main` must be green;
2. if the pull request's head is behind `main`, update it and wait for CI on the new head;
3. wait for `gate` on the head, from the GitHub Actions app only;
4. `gh pr merge --merge --match-head-commit <head>`, so only the checked head can merge.
If the head or `main` moved meanwhile, it starts again at step 1.

Residual race: `--match-head-commit` fences the head, but nothing fences `main`. If `main` moves
after the last check and the head already contains the new tip, GitHub can merge without this run
having checked that tip's own `gate`. The head's `gate` then tested code that includes it, and
the next run's stop-the-line sees a red `main`.
"""

import json
import os
import subprocess
import sys
import time

from factory.git import FactoryError

MAIN = "main"
CHECK = "gate"
CHECK_APP = "github-actions"   # the source the ruleset pins the required check to
ATTEMPTS = 3
WAIT_S = float(os.environ.get("FACTORY_WAIT_S", 30 * 60))
POLL_S = float(os.environ.get("FACTORY_POLL_S", 15))


def merge_hosted(branch: str, message: str | None) -> int:
    for _ in range(ATTEMPTS):
        pr = _pr(branch)
        main = _api(f"repos/{{owner}}/{{repo}}/branches/{MAIN}")["commit"]["sha"]
        head = pr["headRefOid"]
        try:
            _wait_green(main, f"{MAIN} ({main[:12]}): stop the line until it is fixed")
            if _api(f"repos/{{owner}}/{{repo}}/compare/{main}...{head}")["behind_by"]:
                head = _update_branch(pr, head)
            _wait_green(head, f"the head of {branch} ({head[:12]})")
        except FactoryError:
            if _moved(branch, head, main):
                continue  # the failure belongs to a commit that is no longer current
            raise
        if _moved(branch, head, main):
            continue
        args = ["pr", "merge", str(pr["number"]), "--merge", "--match-head-commit", head]
        if message:
            subject, _, body = message.strip().partition("\n")
            args += ["--subject", subject, "--body", body.strip()]
        proc = _gh(*args, check=False)
        if proc.returncode == 0:
            print(f"factory merge: merged pull request #{pr['number']} at {head[:12]}",
                  file=sys.stderr)
            return 0
        if not _moved(branch, head, main):
            raise FactoryError(f"GitHub refused the merge: {proc.stderr.strip()}")
    raise FactoryError(f"the head or {MAIN} kept moving; nothing was merged by this run")


def _moved(branch: str, head: str, main: str) -> bool:
    """Whether the head or main changed since they were checked. A move between this check and
    the merge call remains possible; the strict required check then decides on GitHub."""
    moved = (_pr(branch)["headRefOid"] != head
             or _api(f"repos/{{owner}}/{{repo}}/branches/{MAIN}")["commit"]["sha"] != main)
    if moved:
        print("factory merge: the head or main moved; starting again", file=sys.stderr)
    return moved


def _pr(branch: str) -> dict:
    pr = json.loads(_gh("pr", "view", branch, "--json",
                        "number,state,headRefOid,baseRefName").stdout)
    if pr["state"] != "OPEN" or pr["baseRefName"] != MAIN:
        raise FactoryError(f"no open pull request from {branch} into {MAIN} "
                           f"(#{pr['number']} is {pr['state']}, into {pr['baseRefName']})")
    return pr


def _update_branch(pr: dict, head: str) -> str:
    """Merge main into the branch on GitHub (the strict check requires it); return the new head."""
    _gh("api", "-X", "PUT", f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/update-branch",
        "-f", f"expected_head_sha={head}")
    print(f"factory merge: updated #{pr['number']} with {MAIN}; waiting for its new head",
          file=sys.stderr)
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        new = json.loads(_gh("pr", "view", str(pr["number"]), "--json",
                             "headRefOid").stdout)["headRefOid"]
        if new != head:
            return new
        time.sleep(POLL_S)
    raise FactoryError(f"#{pr['number']} was not updated within {WAIT_S / 60:.0f} minutes")


def _wait_green(sha: str, what: str) -> None:
    """Wait for the latest `gate` check run from GitHub Actions on `sha`; refuse unless it passed.
    A check of the same name from any other source is ignored, as the ruleset ignores it."""
    deadline = time.monotonic() + WAIT_S
    while True:
        runs = _api(f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs"
                    f"?check_name={CHECK}&filter=latest")["check_runs"]
        runs = [r for r in runs if (r.get("app") or {}).get("slug") == CHECK_APP]
        done = [r for r in runs if r["status"] == "completed"]
        if runs and len(done) == len(runs):
            failed = [r["conclusion"] for r in done if r["conclusion"] != "success"]
            if failed:
                raise FactoryError(f"{CHECK} is {failed[0]} on {what}")
            return
        if time.monotonic() >= deadline:
            raise FactoryError(f"no completed {CHECK} check from GitHub Actions on {what} "
                               f"within {WAIT_S / 60:.0f} minutes")
        time.sleep(POLL_S)


def _api(path: str) -> dict:
    return json.loads(_gh("api", path).stdout)


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(["gh", *args], capture_output=True, text=True)
    except OSError as exc:
        raise FactoryError(f"cannot run gh: {exc}") from exc
    if check and proc.returncode != 0:
        raise FactoryError(f"gh {' '.join(args[:3])} failed: {proc.stderr.strip()}")
    return proc
