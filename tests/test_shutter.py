"""Shutter integration: pausing the slideshow via config.json."""

from __future__ import annotations

import json

import pytest

from kabe98.core import library, shutter


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return tmp_path / "shutter" / "config.json"


def test_sets_paused_and_keeps_keys(cfg):
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"paused": False, "interval_minutes": 5}, indent=2))
    assert shutter.pause_slideshow() is True
    assert json.loads(cfg.read_text()) == {"paused": True, "interval_minutes": 5}
    assert cfg.read_text().startswith('{\n  "paused"')
    assert [p.name for p in cfg.parent.iterdir()] == ["config.json"]  # no tmp left


def test_missing_file_creates_nothing(cfg):
    assert shutter.pause_slideshow() is False
    assert not cfg.parent.exists()


def test_invalid_json_untouched(cfg):
    cfg.parent.mkdir()
    cfg.write_text("{not json")
    assert shutter.pause_slideshow() is False
    assert cfg.read_text() == "{not json"


def test_apply_reports_success_and_pauses(cfg, monkeypatch, tmp_path):
    cfg.parent.mkdir()
    cfg.write_text('{"paused": false}')
    monkeypatch.setattr(library.tsui, "socket_exists", lambda: True)
    monkeypatch.setattr(library.tsui, "apply_wallpaper", lambda p: (True, "ok"))
    ok, msg = library.apply_plasma_wallpaper(tmp_path / "a.png")
    assert ok and "Shutter slideshow paused" in msg
    assert json.loads(cfg.read_text())["paused"] is True
