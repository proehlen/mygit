"""User-level configuration for lazytui.

Config lives in ``$XDG_CONFIG_HOME/lazytui/config.json`` (default
``~/.config/lazytui/config.json``).  ``LAZYTUI_CONFIG`` overrides the file
location (useful for tests), ``LAZYTUI_CONFIG_DIR`` overrides the directory.
"""

from __future__ import annotations

import json
import os

DEFAULT_BRANCH = "main"

DEFAULTS = {"default_branch": DEFAULT_BRANCH}


def config_dir() -> str:
    override = os.environ.get("LAZYTUI_CONFIG_DIR")
    if override:
        return override
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(xdg, "lazytui")


def config_file() -> str:
    override = os.environ.get("LAZYTUI_CONFIG")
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
    return cfg


def save_config(cfg: dict) -> None:
    path = config_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")


def get_default_branch() -> str:
    return str(load_config().get("default_branch") or DEFAULT_BRANCH)


def set_default_branch(name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("default branch name must not be empty")
    cfg = load_config()
    cfg["default_branch"] = name
    save_config(cfg)
