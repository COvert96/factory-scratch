"""`factory init`: install the minimal template into a git repository.

It never overwrites a file the project already has, so it is safe to re-run.
"""

import shutil
import sys
from pathlib import Path

from factory.git import FactoryError, toplevel
from factory.policy import POLICY_PATH

PACKAGE = Path(__file__).resolve().parent
TEMPLATES = PACKAGE.parent / "templates"
IGNORED = ".factory/state/"


def init(target: Path) -> int:
    root = toplevel(target)
    if not TEMPLATES.is_dir():
        raise FactoryError("templates not found: run `factory init` from a factory checkout")

    bin_dir = root / ".factory" / "bin"
    lib = bin_dir / "lib" / "factory"
    if lib.resolve() != PACKAGE:
        shutil.rmtree(lib, ignore_errors=True)
        shutil.copytree(PACKAGE, lib, ignore=shutil.ignore_patterns("__pycache__"))
    _install(TEMPLATES / "factory-launcher", bin_dir / "factory", executable=True, replace=True)
    _install(TEMPLATES / "policy.toml", root / POLICY_PATH)
    _install(TEMPLATES / "check", root / "scripts" / "check", executable=True)
    _install(TEMPLATES / "github" / "gate.yml", root / ".github" / "workflows" / "gate.yml")
    _install(TEMPLATES / "settings.json", root / ".claude" / "settings.json")

    gitignore = root / ".gitignore"
    lines = gitignore.read_text().splitlines() if gitignore.exists() else []
    if IGNORED not in lines:
        gitignore.write_text("\n".join([*lines, IGNORED]) + "\n")
    print(f"factory init: installed into {root}; review and commit the changes", file=sys.stderr)
    return 0


def _install(src: Path, dest: Path, executable: bool = False, replace: bool = False) -> None:
    if dest.exists() and not replace:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    if executable:
        dest.chmod(0o755)
