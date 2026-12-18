"""Configuration for mygit.

Two levels, project overriding user:

- user-level: ``$XDG_CONFIG_HOME/mygit/config.json`` (default
  ``~/.config/mygit/config.json``).  ``MYGIT_CONFIG`` overrides the file
  location (useful for tests), ``MYGIT_CONFIG_DIR`` overrides the directory.
- project-level: ``mygit.toml`` in the repository root, read with tomllib.

Known keys:

- ``default_branch`` (str, default ``"main"``) — the GitHub-style default branch
- ``first_panel`` (str, default ``"files"``) — which of the three diff-selection
  panels (``files``, ``branches``, ``commits``) is focused on startup and bound
  to the ``1`` key; the other two follow in their default order, ``diff`` last
- ``diff_colors`` (str, default ``"theme"``) — how diffs are colored. Both
  modes follow the active Textual theme; they differ in pipeline:
  ``"theme"`` highlights the diff text with a syntax theme built from the
  theme's colors, ``"git"`` lets git emit the ANSI colors itself (its
  ``color.*`` slots overridden with the theme's colors via ``-c``).
  User-level only: ``mygit.toml`` may NOT set this, since colors are a
  per-machine preference.
- ``merge_no_ff`` (bool, default ``false``) — always create a merge commit
  (two parents) when merging instead of fast-forwarding when possible.
- ``switch_on_create`` (bool, default ``true``) — after creating a branch via
  `n`, switch to it immediately (like `git switch -c`). User-level only.
- ``default_remote`` (str, default ``"origin"``) — the remote used for
  fetch/push/pull and ahead/behind display.
- ``fetch_interval`` (int seconds, default ``180``) — periodic background
  fetch interval (VSCode's git.autofetchPeriod default); ``0`` disables the
  periodic fetch. Fetch always happens on startup and on manual refresh (r).
  On terminals with focus reporting, periodic fetches pause while the app is
  unfocused and resume on refocus.
- ``title`` (str, default ``"mygit"``) — terminal window/tab title, sent to
  the terminal via the OSC 0 escape sequence (respected by kitty, alacritty,
  wezterm, etc.). ``{folder}`` in the string is replaced with the repository
  folder name (basename of the repo root). User-level only.
- ``file_icons`` (str, default ``"nerd"``) — how the Files panel prefixes each
  file with its git status: ``"nerd"`` uses Nerd Font glyphs (requires a Nerd
  Font in the terminal), ``"ascii"`` uses plain letters, ``"off"`` shows no
  prefix. User-level only.
- ``unique_commit_color`` (str, default ``"success"``) — the color used in the
  Commits panel for commits that are not on the comparison base: the shown
  branch's upstream when it has one (unpushed commits), otherwise the default
  branch (the ``base..ref`` range). A semantic token (``success``, ``error``,
  ``warning``, ``accent``, ``primary``) resolved against the active Textual
  theme, or any Rich color name or hex value. User-level only.
- ``theme`` (str, default ``""`` = unset) — the Textual theme to start with
  (e.g. ``"nord"``). Empty means Textual's default (``textual-dark``, or the
  ``TEXTUAL_THEME`` environment variable if set). May be set at either level;
  the project value wins. Unknown names are ignored with a warning in the log
  panel. Can also be saved from within the app: quitting after a live theme
  change (Ctrl+P → Theme) prompts to save the selection here or to the
  project ``mygit.toml``.
"""

from __future__ import annotations

import json
import os
import re
import tomllib

DEFAULT_BRANCH = "main"

# the three diff-selection panels; `first_panel` may reorder only these
# (Diff/Log are viewers and always stay on the right)
SELECTION_PANEL_IDS = ("files", "branches", "commits")

DIFF_COLOR_MODES = ("theme", "git")

FILE_ICON_MODES = ("nerd", "ascii", "off")

PROJECT_CONFIG_NAME = "mygit.toml"

# keys a project-level mygit.toml is allowed to override (user-level only keys
# like diff_colors are deliberately excluded)
PROJECT_KEYS = ("default_branch", "first_panel", "merge_no_ff", "default_remote", "fetch_interval", "theme")

DEFAULTS = {
    "default_branch": DEFAULT_BRANCH,
    "first_panel": "files",
    "diff_colors": "theme",
    "merge_no_ff": False,
    "switch_on_create": True,
    "default_remote": "origin",
    "fetch_interval": 180,
    "title": "mygit",
    "file_icons": "nerd",
    "unique_commit_color": "success",
    "theme": "",
}


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


def config_dir() -> str:
    override = os.environ.get("MYGIT_CONFIG_DIR")
    if override:
        return override
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(xdg, "mygit")


def config_file() -> str:
    override = os.environ.get("MYGIT_CONFIG")
    if override:
        return override
    return os.path.join(config_dir(), "config.json")


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    path = config_file()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
    except (OSError, json.JSONDecodeError):
        pass
    if cfg.get("diff_colors") not in DIFF_COLOR_MODES:
        cfg["diff_colors"] = "theme"
    if cfg.get("file_icons") not in FILE_ICON_MODES:
        cfg["file_icons"] = "nerd"
    if not isinstance(cfg.get("title"), str) or not cfg["title"].strip():
        cfg["title"] = "mygit"
    if not isinstance(cfg.get("unique_commit_color"), str) or not cfg["unique_commit_color"].strip():
        cfg["unique_commit_color"] = "success"
    if not isinstance(cfg.get("theme"), str):
        cfg["theme"] = ""
    for bool_key in ("merge_no_ff", "switch_on_create"):
        if bool_key in cfg:
            cfg[bool_key] = _as_bool(cfg[bool_key])
    if "fetch_interval" in cfg:
        try:
            cfg["fetch_interval"] = max(0, int(cfg["fetch_interval"]))
        except (TypeError, ValueError):
            cfg["fetch_interval"] = 180
    return cfg


def save_config(cfg: dict) -> None:
    path = config_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")


def get_default_branch() -> str:
    return str(load_config().get("default_branch") or DEFAULT_BRANCH)


def get_diff_colors() -> str:
    return str(load_config().get("diff_colors") or "theme")


def set_diff_colors(mode: str) -> None:
    if mode not in DIFF_COLOR_MODES:
        raise ValueError(f"diff_colors must be one of {DIFF_COLOR_MODES}")
    cfg = load_config()
    cfg["diff_colors"] = mode
    save_config(cfg)


def get_merge_no_ff() -> bool:
    return _as_bool(load_config().get("merge_no_ff", False))


def set_merge_no_ff(enabled: bool) -> None:
    cfg = load_config()
    cfg["merge_no_ff"] = bool(enabled)
    save_config(cfg)


def get_switch_on_create() -> bool:
    return _as_bool(load_config().get("switch_on_create", True))


def set_switch_on_create(enabled: bool) -> None:
    cfg = load_config()
    cfg["switch_on_create"] = bool(enabled)
    save_config(cfg)


def get_default_remote() -> str:
    return str(load_config().get("default_remote") or "origin")


def set_default_remote(name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("remote name must not be empty")
    cfg = load_config()
    cfg["default_remote"] = name
    save_config(cfg)


def get_fetch_interval() -> int:
    try:
        return max(0, int(load_config().get("fetch_interval", 180)))
    except (TypeError, ValueError):
        return 180


def set_fetch_interval(seconds: int) -> None:
    cfg = load_config()
    cfg["fetch_interval"] = max(0, int(seconds))
    save_config(cfg)


def get_title() -> str:
    return str(load_config().get("title") or "mygit")


def set_title(title: str) -> None:
    title = title.strip()
    if not title:
        raise ValueError("title must not be empty")
    cfg = load_config()
    cfg["title"] = title
    save_config(cfg)


def get_theme() -> str:
    """The configured user-level theme name, or "" if unset."""
    return str(load_config().get("theme") or "")


def set_theme(name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("theme name must not be empty")
    cfg = load_config()
    cfg["theme"] = name
    save_config(cfg)


def get_file_icons() -> str:
    mode = load_config().get("file_icons")
    return mode if mode in FILE_ICON_MODES else "nerd"


def set_file_icons(mode: str) -> None:
    if mode not in FILE_ICON_MODES:
        raise ValueError(f"file_icons must be one of {FILE_ICON_MODES}")
    cfg = load_config()
    cfg["file_icons"] = mode
    save_config(cfg)


def set_default_branch(name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("default branch name must not be empty")
    cfg = load_config()
    cfg["default_branch"] = name
    save_config(cfg)


def project_config_path(repo_root: str) -> str:
    return os.path.join(repo_root, PROJECT_CONFIG_NAME)


def load_project_config(repo_root: str) -> dict:
    """Read ``mygit.toml`` from the repo root; missing/invalid files yield {}."""
    try:
        with open(project_config_path(repo_root), "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    cfg: dict = {}
    for key in PROJECT_KEYS:  # user-level-only keys (diff_colors) are not overridable
        value = data.get(key)
        if key == "merge_no_ff":
            if isinstance(value, (bool, str)):
                cfg[key] = _as_bool(value)
        elif key == "fetch_interval":
            if isinstance(value, (int, str)):
                try:
                    cfg[key] = max(0, int(value))
                except (TypeError, ValueError):
                    pass
        elif isinstance(value, str) and value.strip():
            cfg[key] = value.strip()
    if cfg.get("first_panel") not in SELECTION_PANEL_IDS:
        cfg.pop("first_panel", None)
    return cfg


def load_effective_config(repo_root: str) -> dict:
    """User-level config with project-level ``mygit.toml`` overrides applied."""
    cfg = load_config()
    cfg.update(load_project_config(repo_root))
    return cfg


def set_project_default_branch(repo_root: str, name: str) -> None:
    """Write ``default_branch = "<name>"`` into the project ``mygit.toml``,
    preserving any other keys already present in the file."""
    name = name.strip()
    if not name:
        raise ValueError("default branch name must not be empty")
    _set_project_str_key(repo_root, "default_branch", name)


def set_project_theme(repo_root: str, name: str) -> None:
    """Write ``theme = "<name>"`` into the project ``mygit.toml``, creating
    the file if needed and preserving any other keys already present."""
    name = name.strip()
    if not name:
        raise ValueError("theme name must not be empty")
    _set_project_str_key(repo_root, "theme", name)


def clear_project_theme(repo_root: str) -> bool:
    """Remove the ``theme`` key from the project ``mygit.toml``, preserving
    all other lines (commented-out theme lines are left alone). Deletes the
    file if no content remains. Returns True if a theme line was removed.

    Used when saving a theme at user level: a project-level theme would
    otherwise mask the user-level setting in this repository.
    """
    path = project_config_path(repo_root)
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    kept = [
        line
        for line in lines
        if not (
            re.match(r"theme\s*=", line.strip()) and not line.strip().startswith("#")
        )
    ]
    if len(kept) == len(lines):
        return False
    while kept and not kept[-1].strip():
        kept.pop()  # trailing blank lines (e.g. the separator before the key)
    if not any(line.strip() for line in kept):
        os.remove(path)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(kept) + "\n")
    return True


def _set_project_str_key(repo_root: str, key: str, value: str) -> None:
    """Set ``key = "<value>"`` in the project ``mygit.toml``: replace an
    existing uncommented line for the key, else append it (creating the file
    if needed), preserving all other lines."""
    path = project_config_path(repo_root)
    lines: list[str] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    new_line = f'{key} = "{value}"'
    for i, line in enumerate(lines):
        stripped = line.strip()
        if (
            re.match(rf"{re.escape(key)}\s*=", stripped)
            and not stripped.startswith("#")
        ):
            lines[i] = new_line
            break
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(new_line)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
