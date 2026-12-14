"""Reads the project's policy file, `.factory/policy.toml`."""

import shlex
import tomllib
from pathlib import Path

from factory.git import FactoryError, git

POLICY_PATH = ".factory/policy.toml"
LEVELS = ("fast", "pr", "full")


def load(root: Path) -> dict:
    """The policy as committed at HEAD: the tree being checked, not the working directory."""
    text = git("show", f"HEAD:{POLICY_PATH}", cwd=root, check=False)
    if not text:
        raise FactoryError(f"no {POLICY_PATH} committed at HEAD in {root}; "
                           "run `factory init` and commit")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FactoryError(f"{POLICY_PATH} is not valid TOML: {exc}") from exc


def gate_command(policy: dict, level: str) -> list[str]:
    command = policy.get("gate", {}).get(level)
    if not command:
        raise FactoryError(f"the policy defines no gate command for level {level!r}")
    return shlex.split(command)
