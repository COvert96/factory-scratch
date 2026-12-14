"""`factory doctor identity`: sample the agent's credential boundary (PROPOSAL §8.3, S20).

It checks access only: whether a variable is set (never its value), whether a path exists or can
be opened, and which GitHub login gh uses and its permission on this repository. It never reads a
secret, never runs a credential helper, never prints a token and changes no setting. It samples
the boundary the human configured; it cannot prove that nothing else is reachable.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

SECRET_NAME = re.compile(r"(^|_)(TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?|API_KEY|ACCESS_KEY|"
                         r"PRIVATE_KEY|PAT|ASKPASS|AUTH_SOCK|AGENT_INFO)(_|$)|^OP_SESSION", re.I)
HOME_FILES = [".git-credentials", ".netrc", ".aws/credentials", ".docker/config.json",
              ".config/op", ".password-store", ".gnupg/private-keys-v1.d",
              ".local/share/keyrings", ".config/git/credentials"]
SOCKETS = ["/var/run/docker.sock", "/run/docker.sock", "{runtime}/gnupg/S.gpg-agent",
           "{runtime}/keyring/control", "{home}/.gnupg/S.gpg-agent"]
WINDOWS_TOOLS = ["cmd.exe", "powershell.exe", "gh.exe", "git.exe", "git-credential-manager.exe",
                 "op.exe", "wsl.exe"]
HOMES = Path("/home")
MOUNTS = Path("/proc/mounts")
INTEROP = Path("/proc/sys/fs/binfmt_misc/WSLInterop")
WSL_CONF = Path("/etc/wsl.conf")
WSL_STARTED = Path("/run/WSL/2_interop")   # made by WSL's init at start, interop on or off


def identity(login: str, canaries: list[str]) -> int:
    home = Path.home()
    found: list[str] = []
    found += [f"environment variable {n} is set" for n in sorted(os.environ)
              if SECRET_NAME.search(n)]
    found += [f"{home / f} exists" for f in HOME_FILES if os.path.lexists(home / f)]
    found += [f"private key {p}" for p in sorted((home / ".ssh").glob("id_*"))
              if p.suffix != ".pub"]
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    for path in (s.format(runtime=runtime, home=home) for s in SOCKETS):
        if os.path.lexists(path) and os.access(path, os.W_OK):
            found.append(f"socket {path} is writable")
    if HOMES.is_dir():
        found += [f"another home directory is readable: {d}" for d in sorted(HOMES.iterdir())
                  if d != home and os.access(d, os.R_OK | os.X_OK)]
    found += _windows()
    found += _git_helpers()
    found += _github(login)
    for c in canaries:
        reachable = c[4:] in os.environ if c.startswith("env:") else os.path.lexists(c)
        if reachable:
            found.append(f"CANARY REACHABLE: {c}")
        else:
            print(f"ok     canary unreachable: {c}")

    for line in found:
        print(f"FOUND  {line}")
    print(f"{'ok' if not found else 'NOT OK'}: {len(found)} finding(s). This samples the "
          "configured paths; it does not prove that nothing else is reachable.")
    return 0 if not found else 1


def _windows() -> list[str]:
    found = []
    try:
        mounts = MOUNTS.read_text().splitlines()
        try:
            interop = INTEROP.read_text().startswith("enabled")
        except FileNotFoundError:
            interop = False   # WSL registered no handler
        # The handler is kernel-wide, so another distribution's shows here too. It cannot start a
        # Windows program in a distribution whose wsl.conf turned interop off when it started.
        if interop and _interop_off():
            # WSL reads wsl.conf at start. Change times, which no user can set back, both stamped
            # by the wall clock at the time, stay ordered when that clock is corrected later.
            if WSL_CONF.stat().st_ctime >= WSL_STARTED.lstat().st_ctime:
                found.append("Windows interop is enabled until this distribution restarts: "
                             "wsl.conf changed after it started")
            interop = False
    except OSError as exc:
        return [f"cannot read {exc.filename}, so Windows access was not checked"]
    if interop:
        found.append("Windows interop is enabled")
    for fields in (line.split() for line in mounts):
        # Windows file systems reach WSL as 9p, drvfs or virtiofs, wherever they are mounted.
        # WSL's own read-only GPU driver share is the one expected such mount.
        if len(fields) > 3 and fields[2] in ("9p", "drvfs", "virtiofs") and not (
                fields[:2] == ["drivers", "/usr/lib/wsl/drivers"]
                and "ro" in fields[3].split(",")):
            found.append(f"Windows file system mounted at {fields[1]}")
    found += [f"Windows program on PATH: {t}" for t in WINDOWS_TOOLS if shutil.which(t)]
    return found


def _interop_off() -> bool:
    """Whether wsl.conf sets `enabled=false` under `[interop]`. Only that documented spelling
    counts, and the last value wins; a missing, undecodable or symlinked file leaves interop on,
    because a link made after start would carry its target's change time."""
    if WSL_CONF.is_symlink():
        return False
    try:
        lines = WSL_CONF.read_bytes().decode().splitlines()
    except (FileNotFoundError, UnicodeDecodeError):
        return False
    section, off = "", False
    for line in (raw.strip() for raw in lines):
        if line.startswith("["):
            section = line
        key, sep, value = line.partition("=")
        if section == "[interop]" and sep and key.strip() == "enabled":
            off = value.strip() == "false"
    return off


def _git_helpers() -> list[str]:
    """Whether a credential helper other than exactly gh's own is configured. Git matches the
    values itself, with a negated pattern, and only its exit status is used: no key or value
    reaches the probe."""
    paths = ("gh", "/usr/bin/gh", "/usr/local/bin/gh", shutil.which("gh") or "gh")
    ghs = "|".join(re.sub(r"[^A-Za-z0-9/_-]", lambda m: f"[{m[0]}]", p) for p in paths)
    gh_line = f"^(!({ghs}) auth git-credential)?$"   # what `gh auth setup-git` writes
    other = subprocess.run(["git", "config", "--get-regexp", r"^credential\..*helper$",
                            f"!{gh_line}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if other.returncode == 1:   # git config: no match
        return []
    if other.returncode == 0:
        return ["a git credential helper other than gh's is configured"]
    return [f"cannot inspect git's credential helpers (git config exit {other.returncode})"]


def _github(login: str) -> list[str]:
    if not shutil.which("gh"):
        return ["gh is not installed, so the agent's login was not checked"]
    status = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
    logins = sorted(set(re.findall(r"account (\S+)", status.stdout + status.stderr)))
    found = [f"another GitHub login is configured: {name}" for name in logins if name != login]
    if status.returncode != 0:
        found.append(f"gh auth status failed (exit {status.returncode}); logins not all checked")
    user = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True)
    if user.stdout.strip() != login:
        found.append(f"gh acts as {user.stdout.strip() or 'nobody'}, not {login}")
        return found
    repo = subprocess.run(["gh", "api", "repos/{owner}/{repo}", "--jq", ".permissions"],
                          capture_output=True, text=True)
    if repo.returncode != 0:
        return found + ["cannot read this repository's permissions as the agent"]
    perms = json.loads(repo.stdout)
    found += [f"{login} has {p} rights on this repository" for p in ("admin", "maintain")
              if perms.get(p)]
    return found
