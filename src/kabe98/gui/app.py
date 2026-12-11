"""Qt6 GUI application bootstrap for kabe98."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from kabe98.core.config import AppConfig
from kabe98.gui.main_window import MainWindow
from kabe98.gui.theme import apply_neo_win98_theme


def run_gui(argv: list[str] | None = None, *, theme_mode: str = "auto") -> int:
    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("kabe98")
    app.setOrganizationName("NeoWin98")
    apply_neo_win98_theme(app, mode=theme_mode)

    config = AppConfig.load()
    window = MainWindow(config)
    window.show()
    return app.exec()
