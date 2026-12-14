"""`factory gate`: run the policy's gate command and write an evidence record (PROPOSAL §8.2).

A record supports one narrow claim: the defined gate command exited with this code on this code,
with these recorded inputs. No record is written for a dirty tree.
"""

import hashlib
import json
import os
import platform
import shlex
import subprocess
import sys
import time
from pathlib import Path

import factory
from factory import policy as pol
from factory.git import FactoryError, factory_dir, git, git_ok, is_clean


def run_gate(root: Path, level: str, mode: str = "in-place") -> tuple[int, Path | None]:
    """Run the gate at `level` in `root`. Return the exit code and the record path, if any."""
    policy = pol.load(root)
    command = pol.gate_command(policy, level)
    if "/" in command[0] and not git_ok("cat-file", "-e", f"HEAD:{command[0]}", cwd=root):
        raise FactoryError(f"the gate command {command[0]} is not committed at HEAD")
    gate_cfg = policy.get("gate", {})
    env = {k: os.environ[k] for k in gate_cfg.get("env_allow", ["PATH"]) if k in os.environ}
    clean_before = is_clean(root)
    commit = git("rev-parse", "HEAD", cwd=root)
    tree = git("rev-parse", "HEAD^{tree}", cwd=root)

    evidence_dir = factory_dir(root) / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{commit[:12]}-{level}-{mode}-{time.time_ns()}"
    log_path = evidence_dir / f"{stem}.log"
    started = time.time()
    exit_code = _stream(command, root, env, log_path)
    duration = round(time.time() - started, 3)
    declared = "deps" in gate_cfg and "versions" in gate_cfg
    outputs = {c: _output(c, root, env) for c in _commands(gate_cfg.get("versions"))}
    deps = _sha(b"".join(_output(c, root, env) for c in _commands(gate_cfg.get("deps"))))

    # The record may name only the commit the gate started on, unchanged and clean throughout.
    problem = None
    if not declared:
        problem = "the policy does not declare gate.deps and gate.versions ([] declares none)"
    elif not clean_before or not is_clean(root):
        problem = "the tree is dirty (commit everything first)"
    elif git("rev-parse", "HEAD", cwd=root) != commit:
        problem = "the gate command moved HEAD"
    if problem:
        print(f"factory gate: exit {exit_code}; no evidence record, because {problem}",
              file=sys.stderr)
        return exit_code, None

    record = {
        "schema": 1,
        "commit": commit,
        "tree": tree,
        "mode": mode,
        "level": level,
        "command": command,
        "env_names": sorted(env),
        "env_sha256": _sha(json.dumps(env, sort_keys=True)),
        "deps_commands": _commands(gate_cfg["deps"]),
        "deps_sha256": deps,
        "tool_versions": {c: out.decode().strip() for c, out in outputs.items()},
        "platform": {
            "os": platform.system(),
            "arch": platform.machine(),
            "python": platform.python_version(),
            "factory": factory.__version__,
        },
        "exit_code": exit_code,
        "started": started,
        "duration_s": duration,
        "log": log_path.name,
    }
    record_path = evidence_dir / f"{stem}.json"
    tmp = record_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n")
    os.replace(tmp, record_path)
    print(f"factory gate: exit {exit_code}; evidence {record_path.stem}", file=sys.stderr)
    return exit_code, record_path


def _stream(command: list[str], cwd: Path, env: dict, log_path: Path) -> int:
    """Run `command`, copying its combined output to stdout and to the log file."""
    try:
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
    except OSError as exc:
        raise FactoryError(f"cannot run gate command {command}: {exc}") from exc
    with open(log_path, "wb") as log:
        for line in proc.stdout:
            sys.stdout.buffer.write(line)
            log.write(line)
    sys.stdout.flush()
    return proc.wait()


def _commands(value: str | list[str] | None) -> list[str]:
    return [value] if isinstance(value, str) else list(value or [])


def _output(command: str, cwd: Path, env: dict) -> bytes:
    """Run one of the policy's fingerprint commands (gate.deps, gate.versions)."""
    proc = subprocess.run(shlex.split(command), cwd=cwd, env=env, capture_output=True)
    if proc.returncode != 0:
        raise FactoryError(f"gate command {command!r} failed: {proc.stderr.decode().strip()}")
    return proc.stdout


def _sha(data: str | bytes) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()
