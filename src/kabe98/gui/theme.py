"""Neo-Win98 visual theme for Qt6/PySide6 matching KDE Plasma Win98Classic & Win98Dark."""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from kabe98.core import tsui


@dataclass(frozen=True)
class ThemeTokens:
    mode: str  # "light" | "dark"
    window: str
    view: str
    button: str
    text: str
    muted_text: str
    accent: str
    focus: str
    accent_text: str
    bevel_light: str
    bevel_dark: str
    bevel_deep: str
    tooltip_bg: str
    tooltip_fg: str
    teal: str


WIN98_LIGHT = ThemeTokens(
    mode="light",
    window="#c0c0c0",
    view="#ffffff",
    button="#c0c0c0",
    text="#000000",
    muted_text="#404040",
    accent="#000080",
    focus="#1084d0",
    accent_text="#ffffff",
    bevel_light="#ffffff",
    bevel_dark="#808080",
    bevel_deep="#404040",
    tooltip_bg="#ffffe1",
    tooltip_fg="#000000",
    teal="#008080",
)

WIN98_DARK = ThemeTokens(
    mode="dark",
    window="#2b2b2b",
    view="#1c1c1c",
    button="#383838",
    text="#e6e6e6",
    muted_text="#888888",
    accent="#000080",
    focus="#1084d0",
    accent_text="#ffffff",
    bevel_light="#585858",
    bevel_dark="#161616",
    bevel_deep="#0d0d0d",
    tooltip_bg="#303026",
    tooltip_fg="#ffffe1",
    teal="#008080",
)


def detect_plasma_mode() -> str:
    """Inspect ~/.config/kdeglobals to detect Win98Classic (light) vs Win98Dark (dark)."""
    kdeglobals = Path.home() / ".config" / "kdeglobals"
    if not kdeglobals.is_file():
        return "light"
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(kdeglobals, encoding="utf-8")
        scheme = parser.get("General", "ColorScheme", fallback="").lower()
        if "dark" in scheme:
            return "dark"
        if "classic" in scheme or "light" in scheme:
            return "light"
        bg = parser.get("Colors:Window", "BackgroundNormal", fallback="")
        parts = [int(x.strip()) for x in bg.split(",") if x.strip().isdigit()]
        if len(parts) >= 3:
            luma = 0.299 * parts[0] + 0.587 * parts[1] + 0.114 * parts[2]
            return "dark" if luma < 128 else "light"
    except Exception:
        pass
    return "light"


def mono_font(size: int = 10) -> QFont:
    font = QFont("DepartureMono Nerd Font", size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def build_palette(t: ThemeTokens) -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t.window))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Base, QColor(t.view))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t.window))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t.tooltip_bg))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t.tooltip_fg))
    pal.setColor(QPalette.ColorRole.Text, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Button, QColor(t.button))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(t.accent_text))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(t.accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(t.accent_text))
    pal.setColor(QPalette.ColorRole.Link, QColor(t.focus))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t.muted_text))
    pal.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t.muted_text)
    )
    return pal


def build_stylesheet(t: ThemeTokens) -> str:
    return f"""
    * {{
        border-radius: 0px;
    }}
    QMainWindow, QDialog, QWidget {{
        background-color: {t.window};
        color: {t.text};
    }}
    QMenuBar {{
        background-color: {t.window};
        border-bottom: 1px solid {t.bevel_dark};
    }}
    QMenuBar::item:selected, QMenu::item:selected {{
        background-color: {t.accent};
        color: {t.accent_text};
    }}
    QMenu {{
        background-color: {t.window};
        border-top: 2px solid {t.bevel_light};
        border-left: 2px solid {t.bevel_light};
        border-right: 2px solid {t.bevel_deep};
        border-bottom: 2px solid {t.bevel_deep};
    }}
    QPushButton {{
        background-color: {t.button};
        color: {t.text};
        padding: 4px 10px;
        border-top: 2px solid {t.bevel_light};
        border-left: 2px solid {t.bevel_light};
        border-right: 2px solid {t.bevel_deep};
        border-bottom: 2px solid {t.bevel_deep};
    }}
    QPushButton:hover {{
        border-color: {t.focus};
    }}
    QPushButton:pressed {{
        border-top: 2px solid {t.bevel_deep};
        border-left: 2px solid {t.bevel_deep};
        border-right: 2px solid {t.bevel_light};
        border-bottom: 2px solid {t.bevel_light};
        padding: 5px 9px 3px 11px;
    }}
    QPushButton:disabled {{
        color: {t.muted_text};
    }}
    QPushButton[primary="true"] {{
        background-color: {t.accent};
        color: {t.accent_text};
        font-weight: bold;
    }}
    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget {{
        background-color: {t.view};
        color: {t.text};
        border-top: 2px solid {t.bevel_dark};
        border-left: 2px solid {t.bevel_dark};
        border-right: 2px solid {t.bevel_light};
        border-bottom: 2px solid {t.bevel_light};
        selection-background-color: {t.accent};
        selection-color: {t.accent_text};
    }}
    QComboBox {{
        padding: 2px 6px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t.view};
        color: {t.text};
        border: 1px solid {t.bevel_deep if t.mode == "light" else t.bevel_light};
        selection-background-color: {t.accent};
        selection-color: {t.accent_text};
        outline: 0px;
    }}
    QComboBox QAbstractItemView::item {{
        padding: 3px 6px;
        background-color: {t.view};
        color: {t.text};
    }}
    QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover {{
        background-color: {t.accent};
        color: {t.accent_text};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 2px solid {t.focus};
    }}
    QPlainTextEdit[console="true"] {{
        background-color: #000000;
        color: #c0c0c0;
    }}
    QGroupBox {{
        border-top: 1px solid {t.bevel_dark};
        border-left: 1px solid {t.bevel_dark};
        border-right: 1px solid {t.bevel_light};
        border-bottom: 1px solid {t.bevel_light};
        margin-top: 10px;
        padding-top: 8px;
        font-weight: bold;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 8px;
        padding: 0 4px;
    }}
    QTabWidget::pane {{
        border-top: 2px solid {t.bevel_light};
        border-left: 2px solid {t.bevel_light};
        border-right: 2px solid {t.bevel_deep};
        border-bottom: 2px solid {t.bevel_deep};
        top: -1px;
    }}
    QTabBar::tab {{
        background-color: {t.button};
        color: {t.text};
        padding: 5px 12px;
        margin-right: 2px;
        border-top: 2px solid {t.bevel_light};
        border-left: 2px solid {t.bevel_light};
        border-right: 2px solid {t.bevel_deep};
        border-bottom: 1px solid {t.bevel_dark};
    }}
    QTabBar::tab:selected {{
        background-color: {t.accent};
        color: {t.accent_text};
        font-weight: bold;
    }}
    QProgressBar {{
        background-color: {t.view};
        color: {t.text};
        text-align: center;
        border-top: 2px solid {t.bevel_dark};
        border-left: 2px solid {t.bevel_dark};
        border-right: 2px solid {t.bevel_light};
        border-bottom: 2px solid {t.bevel_light};
        height: 18px;
    }}
    QProgressBar::chunk {{
        background-color: {t.accent};
        width: 10px;
        margin: 1px;
    }}
    QStatusBar {{
        background-color: {t.window};
        border-top: 1px solid {t.bevel_dark};
    }}
    QStatusBar::item {{
        border-top: 1px solid {t.bevel_dark};
        border-left: 1px solid {t.bevel_dark};
        border-right: 1px solid {t.bevel_light};
        border-bottom: 1px solid {t.bevel_light};
    }}
    QHeaderView::section {{
        background-color: {t.button};
        color: {t.text};
        padding: 4px 6px;
        border-top: 1px solid {t.bevel_light};
        border-left: 1px solid {t.bevel_light};
        border-right: 1px solid {t.bevel_deep};
        border-bottom: 1px solid {t.bevel_deep};
    }}
    QToolTip {{
        background-color: {t.tooltip_bg};
        color: {t.tooltip_fg};
        border: 1px solid {t.text};
    }}
    QFrame[sunken="true"] {{
        background-color: {t.view};
        border-top: 2px solid {t.bevel_dark};
        border-left: 2px solid {t.bevel_dark};
        border-right: 2px solid {t.bevel_light};
        border-bottom: 2px solid {t.bevel_light};
    }}
    """


def use_tsui_theme() -> bool:
    """Tsui palette if its socket exists, or its config exists and KDE is not running."""
    if tsui.socket_exists():
        return True
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    return tsui.config_path().is_file() and not kde


def tsui_tokens() -> ThemeTokens:
    p = tsui.read_palette()
    return ThemeTokens(
        mode="dark",
        window=p["bg"],
        view=p["surface"],
        button=p["surface_active"],
        text=p["text"],
        muted_text=p["text_dim"],
        accent=p["accent"],
        focus=p["accent"],
        accent_text=p["bg"],
        bevel_light=p["highlight"],
        bevel_dark=p["shadow"],
        bevel_deep=p["shadow"],
        tooltip_bg=p["surface_active"],
        tooltip_fg=p["text"],
        teal=p["accent"],
    )


def apply_neo_win98_theme(app: QApplication, mode: str = "auto") -> ThemeTokens:
    if mode == "auto" and use_tsui_theme():
        tokens = tsui_tokens()
    else:
        resolved = detect_plasma_mode() if mode == "auto" else mode
        tokens = WIN98_DARK if resolved == "dark" else WIN98_LIGHT
    app.setStyle("Fusion")
    app.setFont(QFont("Iosevka Aile", 10))
    app.setPalette(build_palette(tokens))
    app.setStyleSheet(build_stylesheet(tokens))
    return tokens
