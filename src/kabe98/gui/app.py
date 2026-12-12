"""Qt6 GUI application bootstrap for kabe98."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from kabe98.core.config import AppConfig
from kabe98.gui.main_window import MainWindow
from kabe98.gui.theme import apply_neo_win98_theme


def _resolve_app_icon() -> QIcon:
    candidates = (
        Path(__file__).resolve().parents[3] / "assets" / "kabe98.svg",
        Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "kabe98.svg",
    )
    for path in candidates:
        if path.is_file():
            return QIcon(str(path))
    return QIcon.fromTheme("kabe98")


def run_gui(argv: list[str] | None = None, *, theme_mode: str | None = None) -> int:
    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("kabe98")
    app.setOrganizationName("NeoWin98")
    app.setDesktopFileName("kabe98")
    icon = _resolve_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    config = AppConfig.load()
    config.cleanup_upscaled_cache()
    config.cleanup_staging_packs()
    config.evict_thumbs_cache()

    effective_theme = theme_mode if theme_mode is not None else config.theme_mode
    apply_neo_win98_theme(app, mode=effective_theme)

    window = MainWindow(config)
    window.show()
    return app.exec()
