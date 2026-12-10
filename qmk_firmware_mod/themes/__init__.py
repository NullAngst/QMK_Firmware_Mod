# SPDX-License-Identifier: GPL-3.0-only
"""Light and Dark themes: a QPalette plus a stylesheet each."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtGui import QColor, QGuiApplication, QPalette
from PyQt6.QtWidgets import QApplication

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    surface: str
    accent: str
    text: str
    muted: str
    border: str
    keycap: str
    keycap_text: str
    keycap_border: str
    selected: str
    pressed: str
    warning: str


THEMES = {
    "light": Theme(
        name="light",
        background="#f6f6f6",
        surface="#ffffff",
        accent="#2f6fdf",
        text="#1b1b1b",
        muted="#5f6368",
        border="#d0d0d0",
        keycap="#fafafa",
        keycap_text="#1b1b1b",
        keycap_border="#9a9a9a",
        selected="#2f6fdf",
        pressed="#2e9d5b",
        warning="#b3261e",
    ),
    "dark": Theme(
        name="dark",
        background="#1c1c1e",
        surface="#2a2a2d",
        accent="#5b9bff",
        text="#ececec",
        muted="#a5a5aa",
        border="#3d3d42",
        keycap="#323236",
        keycap_text="#ececec",
        keycap_border="#5a5a60",
        selected="#5b9bff",
        pressed="#4cc27a",
        warning="#ff8a80",
    ),
}

_current = THEMES["light"]


def current() -> Theme:
    return _current


def resolve(name: str) -> str:
    if name in THEMES:
        return name
    hints = QGuiApplication.styleHints()
    try:
        from PyQt6.QtCore import Qt

        if hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
    except AttributeError:
        pass
    return "light"


def apply(app: QApplication, name: str) -> Theme:
    global _current
    theme = THEMES[resolve(name)]
    _current = theme
    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: theme.background,
        QPalette.ColorRole.WindowText: theme.text,
        QPalette.ColorRole.Base: theme.surface,
        QPalette.ColorRole.AlternateBase: theme.background,
        QPalette.ColorRole.Text: theme.text,
        QPalette.ColorRole.Button: theme.surface,
        QPalette.ColorRole.ButtonText: theme.text,
        QPalette.ColorRole.Highlight: theme.accent,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: theme.surface,
        QPalette.ColorRole.ToolTipText: theme.text,
        QPalette.ColorRole.PlaceholderText: theme.muted,
        QPalette.ColorRole.Link: theme.accent,
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(theme.muted))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(theme.muted))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(theme.muted))
    app.setPalette(pal)
    qss = (HERE / f"{theme.name}.qss").read_text()
    for key in sorted(theme.__dict__, key=len, reverse=True):
        qss = qss.replace("@" + key, str(theme.__dict__[key]))
    app.setStyleSheet(qss)
    return theme
