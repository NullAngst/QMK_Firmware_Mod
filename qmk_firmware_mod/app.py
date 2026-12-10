# SPDX-License-Identifier: GPL-3.0-only
"""Application start-up."""

from __future__ import annotations

import logging
import logging.handlers
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from . import APP_ID, APP_NAME, paths, themes
from .settings import Settings


def setup_logging(debug: bool) -> None:
    handler = logging.handlers.RotatingFileHandler(paths.log_file(), maxBytes=2_000_000, backupCount=2)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.addHandler(logging.StreamHandler(sys.stderr))
    root.setLevel(logging.DEBUG if debug else logging.INFO)


def main(argv: list[str]) -> int:
    settings = Settings.load()
    setup_logging(settings.debug_log or "--debug" in argv)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    icon = paths.share_dir().parent.parent / "share" / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    themes.apply(app, settings.theme)

    from .ui.context import AppContext
    from .ui.main_window import MainWindow

    ctx = AppContext(settings)
    ctx.worker.debug_traffic = settings.debug_log
    window = MainWindow(ctx)
    window.show()
    return app.exec()
