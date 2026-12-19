"""Tsui (Labwc shell) integration: wallpaper IPC, config persistence, palette (stdlib only)."""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path

PALETTE_DEFAULTS = {
    "bg": "#0F1115",
    "surface": "#161920",
    "surface_active": "#1E222B",
    "accent": "#7AA2F7",
    "text": "#E6E9EF",
    "text_dim": "#8B92A5",
    "highlight": "#3A4152",
    "shadow": "#0A0C10",
}

_SECTION_RE = re.compile(r"^\s*\[")
_WALLPAPER_RE = re.compile(r"^\s*wallpaper\s*=")
_COLOR_RE = re.compile(r"""^\s*(\w+)\s*=\s*["']?(#[0-9a-fA-F]{6})["']?\s*(?:#.*)?$""")


def sock_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    base = Path(runtime) if runtime else Path(f"/run/user/{os.getuid()}")
    return base / "tsui.sock"


def config_path() -> Path:
    return Path.home() / ".config" / "tsui" / "config.toml"


def socket_exists() -> bool:
    return sock_path().exists()


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def persist_wallpaper(path: Path) -> None:
    """Set `wallpaper = "<path>"` in config.toml, leaving every other line untouched."""
    cfg = config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    new_line = f"wallpaper = {_toml_str(str(path))}"
    lines = cfg.read_text(encoding="utf-8").splitlines() if cfg.is_file() else []
    for i, line in enumerate(lines):
        if _WALLPAPER_RE.match(line):
            lines[i] = new_line
            break
    else:
        # A new top-level key must precede the first [section] header.
        idx = next((i for i, ln in enumerate(lines) if _SECTION_RE.match(ln)), len(lines))
        lines.insert(idx, new_line)
        if idx < len(lines) - 1:
            lines.insert(idx + 1, "")
    tmp = cfg.with_name(cfg.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, cfg)


def send_wallpaper(path: Path) -> tuple[bool, str]:
    """Send `wallpaper all <abs path>` to tsui.sock; expect a one-line `OK`."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(str(sock_path()))
            s.sendall(f"wallpaper all {path}\n".encode("utf-8"))
            reply = s.makefile("rb").readline().decode("utf-8", "replace").strip()
    except OSError as exc:
        return False, f"Tsui IPC error: {exc}"
    return (reply == "OK"), reply or "empty reply from Tsui"


def apply_wallpaper(path: Path) -> tuple[bool, str]:
    """Live-apply via IPC, then persist to config.toml so it survives restarts."""
    abs_path = path.resolve()
    ok, msg = send_wallpaper(abs_path)
    try:
        persist_wallpaper(abs_path)
    except OSError as exc:
        return False, f"{msg}; could not update {config_path()}: {exc}"
    if ok:
        return True, f"Wallpaper applied in Tsui: {path.name}"
    return False, msg


def read_palette() -> dict[str, str]:
    """Palette from config.toml (any section, `#RRGGBB` only); defaults fill the gaps."""
    palette = dict(PALETTE_DEFAULTS)
    try:
        text = config_path().read_text(encoding="utf-8")
    except OSError:
        return palette
    for line in text.splitlines():
        m = _COLOR_RE.match(line)
        if m and m.group(1) in palette:
            palette[m.group(1)] = m.group(2)
    return palette
