import json

from mygit import config


def test_default_branch_is_main(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_default_branch() == "main"


def test_set_default_branch_persists(tmp_path, monkeypatch):
    path = tmp_path / "sub" / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    config.set_default_branch("trunk")
    assert config.get_default_branch() == "trunk"
    data = json.loads(path.read_text())
    assert data["default_branch"] == "trunk"
    # survives a fresh load
    monkeypatch.delenv("MYGIT_CONFIG")
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    assert config.load_config()["default_branch"] == "trunk"


def test_corrupt_config_falls_back_to_main(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text("{not json")
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    assert config.get_default_branch() == "main"


def test_project_config_missing_file(tmp_path):
    assert config.load_project_config(str(tmp_path)) == {}


def test_project_config_toml(tmp_path):
    (tmp_path / "mygit.toml").write_text('first_panel = "branches"\n')
    assert config.load_project_config(str(tmp_path)) == {"first_panel": "branches"}


def test_project_config_invalid_toml_is_ignored(tmp_path):
    (tmp_path / "mygit.toml").write_text("first_panel = [not valid")
    assert config.load_project_config(str(tmp_path)) == {}


def test_project_config_invalid_panel_is_dropped(tmp_path):
    (tmp_path / "mygit.toml").write_text('first_panel = "stash"\n')
    assert config.load_project_config(str(tmp_path)) == {}


def test_project_config_diff_panel_not_allowed_as_first(tmp_path):
    # first_panel may only reorder the three diff-selection panels, never Diff
    (tmp_path / "mygit.toml").write_text('first_panel = "diff"\n')
    assert config.load_project_config(str(tmp_path)) == {}


def test_set_project_default_branch_writes_and_preserves(tmp_path):
    (tmp_path / "mygit.toml").write_text('first_panel = "branches"\n')
    config.set_project_default_branch(str(tmp_path), "master")
    assert config.load_project_config(str(tmp_path)) == {
        "first_panel": "branches",
        "default_branch": "master",
    }
    # a second call replaces the value in place
    config.set_project_default_branch(str(tmp_path), "trunk")
    assert config.load_project_config(str(tmp_path)) == {
        "first_panel": "branches",
        "default_branch": "trunk",
    }


def test_effective_config_project_overrides_user(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "user.json"))
    config.set_default_branch("trunk")
    assert config.load_effective_config(str(tmp_path))["first_panel"] == "files"
    (tmp_path / "mygit.toml").write_text('first_panel = "branches"\ndefault_branch = "develop"\n')
    eff = config.load_effective_config(str(tmp_path))
    assert eff["first_panel"] == "branches"
    assert eff["default_branch"] == "develop"


def test_diff_colors_defaults_to_theme(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_diff_colors() == "theme"


def test_set_diff_colors_user_level_only(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(cfg))
    config.set_diff_colors("git")
    assert config.get_diff_colors() == "git"
    # project mygit.toml must NOT be able to override it
    (tmp_path / "mygit.toml").write_text('diff_colors = "theme"\n')
    assert config.load_project_config(str(tmp_path)) == {}
    assert config.load_effective_config(str(tmp_path))["diff_colors"] == "git"
    with __import__("pytest").raises(ValueError):
        config.set_diff_colors("neon")


def test_invalid_diff_colors_falls_back_to_theme(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"diff_colors": "neon"}')
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    assert config.get_diff_colors() == "theme"


def test_merge_no_ff_user_and_project(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_merge_no_ff() is False
    config.set_merge_no_ff(True)
    assert config.get_merge_no_ff() is True
    # project may override (unlike diff_colors)
    (tmp_path / "mygit.toml").write_text("merge_no_ff = false\n")
    assert config.load_effective_config(str(tmp_path))["merge_no_ff"] is False
    (tmp_path / "mygit.toml").write_text("merge_no_ff = true\n")
    assert config.load_effective_config(str(tmp_path))["merge_no_ff"] is True


def test_title_defaults_to_mygit(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_title() == "mygit"


def test_set_title_user_level_only(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(cfg))
    config.set_title("mygit: {folder}")
    assert config.get_title() == "mygit: {folder}"
    data = json.loads(cfg.read_text())
    assert data["title"] == "mygit: {folder}"
    # project mygit.toml must NOT override it (user-level only)
    (tmp_path / "mygit.toml").write_text('title = "evil"\n')
    assert config.load_project_config(str(tmp_path)) == {}
    assert config.load_effective_config(str(tmp_path))["title"] == "mygit: {folder}"
    with __import__("pytest").raises(ValueError):
        config.set_title("   ")


def test_invalid_title_falls_back_to_mygit(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    path.write_text('{"title": ""}')
    assert config.get_title() == "mygit"
    path.write_text('{"title": 42}')
    assert config.get_title() == "mygit"


def test_switch_on_create_user_level_only(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_switch_on_create() is True  # default: switch after create
    config.set_switch_on_create(False)
    assert config.get_switch_on_create() is False
    # project mygit.toml must NOT override it (user-level only)
    (tmp_path / "mygit.toml").write_text("switch_on_create = true\n")
    assert config.load_project_config(str(tmp_path)) == {}
    assert config.load_effective_config(str(tmp_path))["switch_on_create"] is False


def test_file_icons_defaults_to_nerd(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_file_icons() == "nerd"


def test_set_file_icons_user_level_only(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(cfg))
    config.set_file_icons("ascii")
    assert config.get_file_icons() == "ascii"
    data = json.loads(cfg.read_text())
    assert data["file_icons"] == "ascii"
    # project mygit.toml must NOT override it (user-level only)
    (tmp_path / "mygit.toml").write_text('file_icons = "off"\n')
    assert config.load_project_config(str(tmp_path)) == {}
    assert config.load_effective_config(str(tmp_path))["file_icons"] == "ascii"
    with __import__("pytest").raises(ValueError):
        config.set_file_icons("emoji")


def test_invalid_file_icons_falls_back_to_nerd(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    path.write_text('{"file_icons": "emoji"}')
    assert config.get_file_icons() == "nerd"


def test_theme_defaults_to_unset(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    assert config.get_theme() == ""


def test_set_theme_persists(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    config.set_theme("nord")
    assert config.get_theme() == "nord"
    assert json.loads(path.read_text())["theme"] == "nord"


def test_set_theme_rejects_empty(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    with pytest.raises(ValueError):
        config.set_theme("  ")


def test_invalid_theme_type_falls_back_to_unset(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"theme": 123}')
    monkeypatch.setenv("MYGIT_CONFIG", str(path))
    assert config.load_config()["theme"] == ""


def test_project_theme_created_updated_and_preserved(tmp_path):
    toml = tmp_path / "mygit.toml"
    # creates the file when missing
    config.set_project_theme(str(tmp_path), "nord")
    assert toml.read_text() == 'theme = "nord"\n'
    # updates the existing theme line, preserving other keys
    toml.write_text('default_branch = "main"\ntheme = "nord"\n')
    config.set_project_theme(str(tmp_path), "gruvbox")
    text = toml.read_text()
    assert 'default_branch = "main"' in text
    assert 'theme = "gruvbox"' in text
    assert 'theme = "nord"' not in text
    # does not clobber similarly-prefixed keys
    toml.write_text('theme_colors = "x"\n')
    config.set_project_theme(str(tmp_path), "nord")
    text = toml.read_text()
    assert 'theme_colors = "x"' in text
    assert 'theme = "nord"' in text


def test_project_theme_overrides_user(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "config.json"))
    config.set_theme("nord")
    (tmp_path / "mygit.toml").write_text('theme = "gruvbox"\n')
    assert config.load_effective_config(str(tmp_path))["theme"] == "gruvbox"
    # user level applies when the project sets no theme
    (tmp_path / "mygit.toml").write_text('default_branch = "main"\n')
    assert config.load_effective_config(str(tmp_path))["theme"] == "nord"


def test_clear_project_theme(tmp_path):
    toml = tmp_path / "mygit.toml"
    # no file: nothing to do
    assert config.clear_project_theme(str(tmp_path)) is False
    # removes only the theme line, preserving other keys
    toml.write_text('default_branch = "main"\ntheme = "gruvbox"\n')
    assert config.clear_project_theme(str(tmp_path)) is True
    assert toml.read_text() == 'default_branch = "main"\n'
    # commented-out theme lines are left alone
    toml.write_text('# theme = "gruvbox"\ndefault_branch = "main"\n')
    assert config.clear_project_theme(str(tmp_path)) is False
    assert toml.exists()
    # a file containing only the theme key is deleted
    toml.write_text('theme = "gruvbox"\n')
    assert config.clear_project_theme(str(tmp_path)) is True
    assert not toml.exists()
    # trailing separator blank lines are tidied up
    toml.write_text('default_branch = "main"\n\ntheme = "gruvbox"\n')
    assert config.clear_project_theme(str(tmp_path)) is True
    assert toml.read_text() == 'default_branch = "main"\n'
