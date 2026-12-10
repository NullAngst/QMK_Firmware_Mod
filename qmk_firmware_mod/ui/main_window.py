# SPDX-License-Identifier: GPL-3.0-only
"""Main window: page sidebar, board header, status bar."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, VERSION, themes
from ..device.hotplug import HotplugWatcher
from .context import AppContext
from .pages.backups import BackupsPage, ProfilesPage
from .pages.console import RawConsolePage
from .pages.devices import DevicesPage
from .pages.firmware import FirmwarePage
from .pages.flash import FlashPage
from .pages.keymap import KeymapPage, KnobPage
from .pages.lighting import LightingPage
from .pages.macros import MacrosPage
from .pages.performance import PerformancePage
from .pages.settings_page import SettingsPage
from .pages.tester import KeyTesterPage
from .udev_dialog import UdevDialog


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.resize(1280, 860)
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QFrame()
        header.setObjectName("header")
        hl = QHBoxLayout(header)
        self.board_name = QLabel("No keyboard connected")
        self.board_name.setObjectName("boardName")
        self.board_info = QLabel("")
        self.board_info.setObjectName("muted")
        self.unsaved = QLabel("")
        self.unsaved.setObjectName("warning")
        hl.addWidget(self.board_name)
        hl.addWidget(self.board_info)
        hl.addStretch()
        hl.addWidget(self.unsaved)
        outer.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(190)
        self.sidebar.currentRowChanged.connect(self._sidebar_changed)
        body.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        page_holder = QWidget()
        pl = QVBoxLayout(page_holder)
        pl.setContentsMargins(16, 12, 16, 12)
        pl.addWidget(self.stack)
        body.addWidget(page_holder, 1)
        outer.addLayout(body, 1)
        self.setCentralWidget(central)

        self.devices = DevicesPage(ctx)
        self.keymap = KeymapPage(ctx)
        self.knob = KnobPage(ctx)
        self.macros = MacrosPage(ctx)
        self.lighting = LightingPage(ctx)
        self.performance = PerformancePage(ctx)
        self.tester = KeyTesterPage(ctx)
        self.firmware = FirmwarePage(ctx)
        self.flash = FlashPage(ctx)
        self.backups = BackupsPage(ctx)
        self.profiles = ProfilesPage(ctx)
        self.console = RawConsolePage(ctx)
        self.settings_page = SettingsPage(ctx)
        self.pages = [
            self.devices, self.keymap, self.knob, self.macros, self.lighting, self.performance,
            self.tester, self.firmware, self.flash, self.backups, self.profiles, self.console, self.settings_page,
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        self._current = None

        self.devices.open_flash.connect(lambda: self.show_page(self.flash))
        self.devices.show_udev.connect(self.show_udev)
        self.firmware.flash_requested.connect(self._flash_build)
        self.settings_page.theme_changed.connect(self._theme)
        self.settings_page.pages_changed.connect(self.rebuild_sidebar)
        ctx.board_loaded.connect(self._board_loaded)
        ctx.board_lost.connect(self._board_lost)
        ctx.message.connect(lambda t: self.statusBar().showMessage(t, 6000))
        ctx.error.connect(self._error)
        ctx.writes_changed.connect(lambda n: self.writes.setText(f"Storage writes this session: {n}"))
        ctx.busy_changed.connect(lambda busy: self.busy.setText("Working..." if busy else ""))
        ctx.permission_problem.connect(self.show_udev)
        ctx.factory_reset_event.connect(lambda: self._error("The keyboard reports a factory reset. Reconnecting to re-read it."))
        ctx.factory_reset_event.connect(ctx.reload)
        ctx.state_changed.connect(lambda _k: self._update_unsaved())

        self.busy = QLabel("")
        self.writes = QLabel("Storage writes this session: 0")
        self.statusBar().addPermanentWidget(self.busy)
        self.statusBar().addPermanentWidget(self.writes)

        self.hotplug = HotplugWatcher(self)
        self.hotplug.changed.connect(self.devices.refresh)

        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        self.addAction(quit_action)
        self.rebuild_sidebar()

    # --- navigation ----------------------------------------------------
    def rebuild_sidebar(self) -> None:
        current = self._current
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        for p in self.pages:
            if p.available():
                item = QListWidgetItem(p.title)
                item.setData(Qt.ItemDataRole.UserRole, self.pages.index(p))
                self.sidebar.addItem(item)
        self.sidebar.blockSignals(False)
        target = current if current is not None and current.available() else self.devices
        self.show_page(target)

    def show_page(self, page) -> None:
        for row in range(self.sidebar.count()):
            if self.sidebar.item(row).data(Qt.ItemDataRole.UserRole) == self.pages.index(page):
                self.sidebar.setCurrentRow(row)
                return

    def _sidebar_changed(self, row: int) -> None:
        if row < 0:
            return
        page = self.pages[self.sidebar.item(row).data(Qt.ItemDataRole.UserRole)]
        if page is self._current:
            return
        if self._current is not None and self._current.has_unsaved():
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved changes")
            box.setText(f"{self._current.title} has changes that are not saved to the keyboard yet. Leave anyway?")
            box.addButton("Leave", QMessageBox.ButtonRole.AcceptRole)
            stay = box.addButton("Stay", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is stay:
                self.show_page(self._current)
                return
        if self._current is not None:
            self._current.on_hidden()
        self._current = page
        self.stack.setCurrentWidget(page)
        page.on_shown()
        self._update_unsaved()

    def _update_unsaved(self) -> None:
        dirty = [p.title for p in self.pages if p.has_unsaved()]
        self.unsaved.setText("Unsaved: " + ", ".join(dirty) if dirty else "")

    # --- board ---------------------------------------------------------
    def _board_loaded(self) -> None:
        st, defn = self.ctx.state, self.ctx.defn
        self.board_name.setText(defn.name)
        parts = [f"{st.vid:04X}:{st.pid:04X}"]
        if st.keychron_info is not None and st.keychron_info.firmware:
            parts.append(f"firmware {st.keychron_info.firmware}")
        parts.append(f"VIA protocol {st.via_protocol:04X}")
        if defn.source == "grid":
            parts.append("no layout definition, showing a grid")
        self.board_info.setText("   ".join(parts))
        was_devices = self._current is self.devices
        self.rebuild_sidebar()
        if was_devices:
            self.show_page(self.keymap)

    def _board_lost(self, reason: str) -> None:
        self.board_name.setText("No keyboard connected")
        self.board_info.setText(reason)
        self.rebuild_sidebar()

    def _flash_build(self, path) -> None:
        if path is not None:
            self.flash.set_custom_build(path)
            self.show_page(self.flash)

    def show_udev(self, info=None) -> None:
        UdevDialog(info, self).exec()

    def _theme(self, name: str) -> None:
        themes.apply(QApplication.instance(), name)
        for p in self.pages:
            p.update()
        if self.ctx.state is not None:
            self.keymap.refresh()

    def _error(self, text: str) -> None:
        self.statusBar().showMessage(text, 10000)
        if "disconnected" not in text:
            QMessageBox.warning(self, APP_NAME, text)

    def closeEvent(self, event) -> None:  # noqa: N802
        dirty = [p.title for p in self.pages if p.has_unsaved()]
        if dirty:
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved changes")
            box.setText(f"Not saved to the keyboard yet: {', '.join(dirty)}. Quit anyway?")
            box.addButton("Quit", QMessageBox.ButtonRole.AcceptRole)
            stay = box.addButton("Stay", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is stay:
                event.ignore()
                return
        self.ctx.worker.stop()
        event.accept()
