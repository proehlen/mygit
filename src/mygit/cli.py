"""Command line entry point for mygit."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .config import (
    DIFF_COLOR_MODES,
    FILE_ICON_MODES,
    get_default_branch,
    get_file_icons,
    get_theme,
    get_title,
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
from .git import GitError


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
    parser.add_argument("--version", action="version", version=f"mygit {__version__}")
    args = parser.parse_args(argv)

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
