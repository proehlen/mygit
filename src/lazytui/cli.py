"""Command line entry point for lazytui."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .config import get_default_branch, set_default_branch
from .git import GitError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lazytui",
        description="A lazygit-like terminal UI for git.",
    )
    parser.add_argument("path", nargs="?", default=".", help="path to the git repository")
    parser.add_argument(
        "--set-default-branch",
        metavar="NAME",
        help="set the user-level default branch (e.g. main) and exit",
    )
    parser.add_argument("--version", action="version", version=f"lazytui {__version__}")
    args = parser.parse_args(argv)

    if args.set_default_branch:
        try:
            set_default_branch(args.set_default_branch)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"default branch set to {get_default_branch()}")
        return 0

    from .app import LazytuiApp

    try:
        app = LazytuiApp(args.path)
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
