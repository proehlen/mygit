"""Command line entry point for mygit."""

from __future__ import annotations

import argparse
import subprocess
import sys

from . import __version__
from .config import (
    DIFF_COLOR_MODES,
    FILE_ICON_MODES,
    get_default_branch,
    get_file_icons,
    get_theme,
    get_title,
    load_effective_config,
    set_default_branch,
    set_diff_colors,
    set_default_remote,
    set_fetch_interval,
    set_file_icons,
    set_merge_no_ff,
    set_switch_on_create,
    set_theme,
    set_title,
)
from .git import GitError, GitRepo

_COMMIT_LIST_CAP = 20


def _print_commit_list(repo: GitRepo, base: str, total: int) -> None:
    """Print up to _COMMIT_LIST_CAP commits in ``<base>..HEAD`` as
    ``<short-sha> <subject>`` lines, with a truncation note when capped."""
    proc = repo._run(
        "log",
        f"-n{_COMMIT_LIST_CAP + 1}",
        "--pretty=format:%h %s",
        f"{base}..HEAD",
        check=False,
    )
    if proc.returncode != 0:
        return
    lines = [l for l in proc.stdout.splitlines() if l.strip()]
    for line in lines[:_COMMIT_LIST_CAP]:
        print(line)
    remaining = total - _COMMIT_LIST_CAP
    if remaining > 0:
        print(f"… and {remaining} more")


def _branch_status(path: str) -> int:
    """Print a compact branch status for the repo at ``path`` and exit.

    Read-only: no fetch/pull/push, no network access. Prints nothing and
    returns 0 when ``path`` is not inside a git repository.
    """
    proc = subprocess.run(
        ["git", "-C", path, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return 0  # not a repo: empty output, exit 0
    repo_root = proc.stdout.strip()

    cfg = load_effective_config(repo_root)
    default_branch = str(cfg.get("default_branch") or "main")
    default_remote = str(cfg.get("default_remote") or "origin")

    try:
        repo = GitRepo(repo_root)
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    branch = repo.current_branch

    # Detached HEAD (or unborn): current_branch returns "detached@<short>"
    if branch.startswith("detached@"):
        print(branch)
        print("Detached HEAD; not on any branch.")
        return 0

    def _count(range_spec: str) -> int:
        p = repo._run("rev-list", "--count", range_spec, check=False)
        if p.returncode != 0:
            return 0
        try:
            return int(p.stdout.strip() or 0)
        except ValueError:
            return 0

    # (a) upstream configured and fetched
    upstream = repo.upstream_ref(branch)
    if upstream:
        n = _count(f"{upstream}..HEAD")
        if n > 0:
            print(f"{branch} ↑{n}")
            print(f"Unpushed vs {upstream} ({n}):")
            _print_commit_list(repo, upstream, n)
        else:
            print(branch)
            print(f"Up to date with {upstream}.")
        return 0

    # (b/c) no upstream: fall back to the default branch ref
    remotes = repo.remotes()
    default_ref = repo.resolve_default_ref(default_branch, default_remote)
    if default_ref:
        n = _count(f"{default_ref}..HEAD")
        if n > 0:
            print(f"{branch} +{n} vs {default_branch}")
            print(f"Ahead of {default_branch} by {n} commits (no upstream configured):")
            _print_commit_list(repo, default_ref, n)
        else:
            print(branch)
            if not remotes:
                print(f"On {default_branch}; no remote configured.")
            else:
                print(f"Up to date with {default_branch}.")
        return 0

    # remotes exist but neither upstream nor default ref resolves: just branch
    print(branch)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mygit",
        description="A lazygit-like terminal UI for git.",
    )
    parser.add_argument("path", nargs="?", default=".", help="path to the git repository")
    parser.add_argument(
        "--set-default-branch",
        metavar="NAME",
        help="set the user-level default branch (e.g. main) and exit",
    )
    parser.add_argument(
        "--set-diff-colors",
        choices=DIFF_COLOR_MODES,
        metavar="MODE",
        help="set user-level diff colors: 'theme' (syntax highlighting built "
        "from the Textual theme) or 'git' (git emits the ANSI colors, with its "
        "color.* slots overridden to the theme's colors) and exit",
    )
    parser.add_argument(
        "--set-merge-no-ff",
        choices=("true", "false"),
        metavar="BOOL",
        help="set user-level merge_no_ff: 'true' always creates a merge commit "
        "instead of fast-forwarding, and exit",
    )
    parser.add_argument(
        "--set-switch-on-create",
        choices=("true", "false"),
        metavar="BOOL",
        help="set user-level switch_on_create: 'true' (default) switches to a "
        "newly created branch immediately, and exit",
    )
    parser.add_argument(
        "--set-default-remote",
        metavar="NAME",
        help="set the default remote (default: origin) in the user config and exit",
    )
    parser.add_argument(
        "--set-fetch-interval",
        type=int,
        metavar="SECONDS",
        help="set the periodic background fetch interval in seconds "
        "(default: 180, 0 disables) and exit",
    )
    parser.add_argument(
        "--set-title",
        metavar="TITLE",
        help="set the terminal window title (default: mygit) in the user config "
        "and exit; use {folder} for the repository folder name, "
        "e.g. --set-title 'mygit: {folder}'",
    )
    parser.add_argument(
        "--set-file-icons",
        choices=FILE_ICON_MODES,
        metavar="MODE",
        help="set how the Files panel shows git status: 'nerd' (Nerd Font "
        "glyphs, default), 'ascii' (plain letters), or 'off' (no prefix), "
        "in the user config and exit",
    )
    parser.add_argument(
        "--set-theme",
        metavar="NAME",
        help="set the user-level startup theme (e.g. nord, gruvbox; see "
        "Ctrl+P -> Theme in the app for available names) in the user config "
        "and exit; unknown names are ignored with a warning at startup",
    )
    parser.add_argument(
        "--branch-status",
        action="store_true",
        help="print a compact branch status for the repository at PATH "
        "(read-only, no network) and exit without launching the TUI",
    )
    parser.add_argument("--version", action="version", version=f"mygit {__version__}")
    args = parser.parse_args(argv)

    if args.branch_status:
        return _branch_status(args.path)

    if args.set_default_branch:
        try:
            set_default_branch(args.set_default_branch)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"default branch set to {get_default_branch()}")
        return 0

    if args.set_diff_colors:
        set_diff_colors(args.set_diff_colors)
        print(f"diff_colors set to {args.set_diff_colors}")
        return 0

    if args.set_merge_no_ff:
        set_merge_no_ff(args.set_merge_no_ff == "true")
        print(f"merge_no_ff set to {args.set_merge_no_ff == 'true'}")
        return 0

    if args.set_switch_on_create:
        set_switch_on_create(args.set_switch_on_create == "true")
        print(f"switch_on_create set to {args.set_switch_on_create == 'true'}")
        return 0

    if args.set_default_remote:
        set_default_remote(args.set_default_remote)
        print(f"default_remote set to {args.set_default_remote}")
        return 0

    if args.set_fetch_interval is not None:
        set_fetch_interval(args.set_fetch_interval)
        print(f"fetch_interval set to {max(0, args.set_fetch_interval)}")
        return 0

    if args.set_title:
        try:
            set_title(args.set_title)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"title set to {get_title()}")
        return 0

    if args.set_file_icons:
        set_file_icons(args.set_file_icons)
        print(f"file_icons set to {get_file_icons()}")
        return 0

    if args.set_theme:
        try:
            set_theme(args.set_theme)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"theme set to {get_theme()}")
        return 0

    from .app import MygitApp

    try:
        app = MygitApp(args.path)
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
