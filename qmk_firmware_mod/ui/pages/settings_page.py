# SPDX-License-Identifier: GPL-3.0-only
"""Settings and About."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel, QPlainTextEdit, QSpinBox, QVBoxLayout

from ... import APP_NAME, VERSION, paths
from ..widgets import page_title
from .base import Page
from .firmware import sources_text


class SettingsPage(Page):
    title = "Settings"
    needs_board = False
    theme_changed = pyqtSignal(str)
    pages_changed = pyqtSignal()

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        s = ctx.settings
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Settings"))
        form = QFormLayout()
        self.theme = QComboBox()
        for label, key in (("Follow the desktop", "system"), ("Light", "light"), ("Dark", "dark")):
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))
        self.theme.currentIndexChanged.connect(self._theme)
        self.keep = QSpinBox()
        self.keep.setRange(5, 1000)
        self.keep.setValue(s.backups_kept)
        self.keep.valueChanged.connect(self._save)
        self.hz = QSpinBox()
        self.hz.setRange(5, 120)
        self.hz.setSuffix(" polls/s")
        self.hz.setValue(s.tester_hz)
        self.hz.valueChanged.connect(self._save)
        self.auto = QCheckBox("Connect automatically when exactly one keyboard is plugged in")
        self.auto.setChecked(s.auto_connect)
        self.auto.toggled.connect(self._save)
        self.raw = QCheckBox("Show the raw console page")
        self.raw.setChecked(s.show_raw_console)
        self.raw.toggled.connect(self._save)
        self.debug = QCheckBox("Debug logging (includes HID traffic)")
        self.debug.setChecked(s.debug_log)
        self.debug.toggled.connect(self._save)
        form.addRow("Theme", self.theme)
        form.addRow("Backups kept per board", self.keep)
        form.addRow("Key tester speed", self.hz)
        form.addRow(self.auto)
        form.addRow(self.raw)
        form.addRow(self.debug)
        lay.addLayout(form)
        about = QGroupBox("About")
        al = QVBoxLayout(about)
        text = QLabel(
            f"{APP_NAME} {VERSION}. GPL-3.0-only.\n"
            f"Data folder: {paths.data_dir()}\n"
            f"Log file: {paths.log_file()}\n"
            "Bundled: Keychron's QMK fork, the qmk CLI, QMK's ARM toolchain and flash tools, and keyboard "
            "definitions from the-via/keyboards (GPL-3.0). License texts are in the AppImage under "
            f"{paths.licenses_dir()}."
        )
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        al.addWidget(text)
        al.addWidget(QLabel("Sources this build was made from:"))
        src = QPlainTextEdit(sources_text())
        src.setReadOnly(True)
        al.addWidget(src, 1)
        lay.addWidget(about, 1)

    def _theme(self) -> None:
        self.ctx.settings.theme = self.theme.currentData()
        self.ctx.settings.save()
        self.theme_changed.emit(self.ctx.settings.theme)

    def _save(self) -> None:
        s = self.ctx.settings
        s.backups_kept = self.keep.value()
        s.tester_hz = self.hz.value()
        s.auto_connect = self.auto.isChecked()
        before = s.show_raw_console
        s.show_raw_console = self.raw.isChecked()
        s.debug_log = self.debug.isChecked()
        self.ctx.worker.debug_traffic = s.debug_log
        s.save()
        if before != s.show_raw_console:
            self.pages_changed.emit()
