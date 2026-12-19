"""Tsui integration: socket IPC roundtrip, config.toml persistence, palette parsing."""

from __future__ import annotations

import socket
import threading
from pathlib import Path

import pytest

from kabe98.core import library, tsui


@pytest.fixture
def env(tmp_path, monkeypatch):
    # AF_UNIX paths are limited to ~108 bytes, so keep the runtime dir short.
    runtime = Path(tempfile_dir())
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    yield runtime


def tempfile_dir() -> str:
    import tempfile

    return tempfile.mkdtemp(prefix="ts")


def _serve(sock_file: Path, reply: bytes, got: list[bytes]) -> threading.Thread:
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_file))
    srv.listen(1)

    def run() -> None:
        conn, _ = srv.accept()
        with conn:
            got.append(conn.makefile("rb").readline())
            conn.sendall(reply)
        srv.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def test_ipc_roundtrip_and_config_persist(env, tmp_path):
    cfg = tsui.config_path()
    cfg.parent.mkdir(parents=True)
    cfg.write_text('# keep me\nbar = 1\n\n[theme]\naccent = "#112233"\n', encoding="utf-8")
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    got: list[bytes] = []
    t = _serve(env / "tsui.sock", b"OK\n", got)

    ok, _ = library.apply_plasma_wallpaper(img)
    t.join(2)

    assert ok
    assert got == [f"wallpaper all {img.resolve()}\n".encode()]
    text = cfg.read_text(encoding="utf-8")
    assert text.index("wallpaper =") < text.index("[theme]")  # top-level, not in a table
    assert f'wallpaper = "{img.resolve()}"' in text
    assert "# keep me" in text and "bar = 1" in text and 'accent = "#112233"' in text


def test_persist_replaces_existing_and_creates_dir(env, tmp_path):
    tsui.persist_wallpaper(tmp_path / "a.png")
    tsui.persist_wallpaper(tmp_path / "b.png")
    text = tsui.config_path().read_text(encoding="utf-8")
    assert text.count("wallpaper") == 1 and "b.png" in text


def test_ipc_error_reply(env, tmp_path):
    got: list[bytes] = []
    t = _serve(env / "tsui.sock", b"ERR no output\n", got)
    ok, msg = tsui.send_wallpaper(tmp_path / "w.png")
    t.join(2)
    assert not ok and msg == "ERR no output"


def test_no_socket_uses_kde_backend(env, monkeypatch, tmp_path):
    monkeypatch.setattr(library.shutil, "which", lambda _: None)
    ok, msg = library.apply_plasma_wallpaper(tmp_path / "w.png")
    assert not ok and "plasma-apply-wallpaperimage" in msg
    assert not tsui.config_path().exists()


def test_palette_parsing_and_defaults(env):
    assert tsui.read_palette() == tsui.PALETTE_DEFAULTS  # no config file
    cfg = tsui.config_path()
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        '# bg = "#FFFFFF"\n[colors]\nbg = "#010203"  # trailing\naccent = #AABBCC\n'
        'text = "red"\n',
        encoding="utf-8",
    )
    p = tsui.read_palette()
    assert p["bg"] == "#010203" and p["accent"] == "#AABBCC"
    assert p["text"] == tsui.PALETTE_DEFAULTS["text"]  # invalid value ignored
