"""Command-line entry point: `factory <command>`."""

import argparse
import sys
from pathlib import Path

from factory.git import FactoryError
from factory.policy import LEVELS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="install the minimal template into a git repository")
    p.add_argument("path", nargs="?", default=".")

    p = sub.add_parser("gate", help="run the gate and write an evidence record")
    p.add_argument("--level", choices=LEVELS, default="fast")

    p = sub.add_parser("merge", help="merge a branch into main (the policy's integration mode)")
    p.add_argument("branch")
    msg = p.add_mutually_exclusive_group()
    msg.add_argument("-m", "--message")
    msg.add_argument("-F", "--file", type=Path, help="read the merge message from a file")

    p = sub.add_parser("codeowners", help="generate .github/CODEOWNERS from the policy")
    p.add_argument("--check", action="store_true", help="fail if the file differs from the policy")

    p = sub.add_parser("doctor", help="check the environment")
    p.add_argument("topic", choices=["identity"])
    p.add_argument("--login", required=True, help="the agent's GitHub login")
    p.add_argument("--canary", action="append", default=[],
                   help="a path, or env:NAME, that must be unreachable (repeatable)")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            from factory.initialize import init
            return init(Path(args.path))
        if args.command == "gate":
            from factory.gate import run_gate
            from factory.git import toplevel
            return run_gate(toplevel(Path.cwd()), args.level)[0]
        if args.command == "merge":
            from factory.merge import merge
            message = args.file.read_text() if args.file else args.message
            return merge(Path.cwd(), args.branch, message)
        if args.command == "codeowners":
            from factory.codeowners import codeowners
            return codeowners(Path.cwd(), args.check)
        if args.command == "doctor":
            from factory.doctor import identity
            return identity(args.login, args.canary)
    except FactoryError as exc:
        print(f"factory {args.command}: {exc}", file=sys.stderr)
        return 2
    return 2
