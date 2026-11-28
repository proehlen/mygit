import json

from lazytui import config


def test_default_branch_is_main(tmp_path, monkeypatch):
    monkeypatch.setenv("LAZYTUI_CONFIG", str(tmp_path / "config.json"))
    assert config.get_default_branch() == "main"


def test_set_default_branch_persists(tmp_path, monkeypatch):
    path = tmp_path / "sub" / "config.json"
    monkeypatch.setenv("LAZYTUI_CONFIG", str(path))
    config.set_default_branch("trunk")
    assert config.get_default_branch() == "trunk"
    data = json.loads(path.read_text())
    assert data["default_branch"] == "trunk"
    # survives a fresh load
    monkeypatch.delenv("LAZYTUI_CONFIG")
    monkeypatch.setenv("LAZYTUI_CONFIG", str(path))
    assert config.load_config()["default_branch"] == "trunk"


def test_corrupt_config_falls_back_to_main(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text("{not json")
    monkeypatch.setenv("LAZYTUI_CONFIG", str(path))
    assert config.get_default_branch() == "main"
