"""Shutter integration: pause its slideshow so a static wallpaper stays (stdlib only)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(base) if base else Path.home() / ".config") / "shutter" / "config.json"


def pause_slideshow() -> bool:
    """Set `paused: true` in Shutter's config.json; True only if it was written.

    Missing file -> silent no-op. Unreadable/invalid JSON -> warn, never overwrite.
    """
    cfg = config_path()
    if not cfg.is_file():
        return False
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("top-level JSON value is not an object")
    except (OSError, ValueError) as exc:
        log.warning("Shutter config not updated (%s): %s", cfg, exc)
        return False
    if data.get("paused") is True:
        return True
    data["paused"] = True
    tmp = cfg.with_name(cfg.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, cfg)
    except OSError as exc:
        log.warning("Could not write Shutter config %s: %s", cfg, exc)
        tmp.unlink(missing_ok=True)
        return False
    return True
