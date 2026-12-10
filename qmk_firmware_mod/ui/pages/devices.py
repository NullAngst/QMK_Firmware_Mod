# SPDX-License-Identifier: GPL-3.0-only
"""Device picker: connected QMK boards and boards waiting in a bootloader."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ... import udev
from ...device import hid_transport
from ...firmware import flash
from ..widgets import banner, page_title
from .base import Page


class DevicesPage(Page):
    title = "Devices"
    needs_board = False
    open_flash = pyqtSignal()
    show_udev = pyqtSignal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Devices", "Keyboards running QMK with raw HID, and boards waiting in a bootloader."))
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self.connect_selected())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setObjectName("primary")
        self.connect_btn.clicked.connect(self.connect_selected)
        self.identify_btn = QPushButton("Identify (flash lights)")
        self.identify_btn.clicked.connect(self.identify)
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.clicked.connect(ctx.disconnect_board)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        for b in (self.connect_btn, self.identify_btn, self.disconnect_btn, refresh):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.udev_banner = banner("")
        udev_row = QHBoxLayout()
        self.udev_btn = QPushButton("Show setup commands")
        self.udev_btn.clicked.connect(lambda: self.show_udev.emit(None))
        udev_row.addWidget(self.udev_btn)
        udev_row.addStretch()
        self.udev_banner.layout().addLayout(udev_row)
        lay.addWidget(self.udev_banner)
        self.udev_banner.hide()
        self._auto_tried = False
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        try:
            boards = hid_transport.enumerate_raw_hid()
        except hid_transport.TransportError as exc:
            self.status.setText(f"Cannot list devices: {exc}")
            boards = []
        blocked = []
        for info in boards:
            ok = hid_transport.can_open(info.path)
            name = info.product or "Unknown keyboard"
            text = f"{name}   {info.vid_pid}   {info.manufacturer}"
            if not ok:
                text += "   (no permission)"
                blocked.append(info)
            if self.ctx.info is not None and self.ctx.info.path == info.path:
                text += "   (connected)"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, ("board", info))
            self.list.addItem(item)
        for bl, vid, pid in flash.detect_bootloader_devices():
            item = QListWidgetItem(f"Board in bootloader: {flash.BOOTLOADERS[bl].name}   {vid:04X}:{pid:04X}")
            item.setData(Qt.ItemDataRole.UserRole, ("bootloader", (bl, vid, pid)))
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        if not boards and not self.list.count():
            self.status.setText("No QMK keyboards found. Plug one in; the list updates by itself.")
        else:
            self.status.setText(f"{len(boards)} keyboard(s) found.")
        for info in boards:
            udev.remember_board(info.vid, info.pid)
        if blocked or (not udev.rule_is_current() and boards and not all(hid_transport.can_open(b.path) for b in boards)):
            self.udev_banner.label.setText(
                "This user cannot open the keyboard's raw HID device. Install the udev rule once and replug the keyboard."
            )
            self.udev_banner.show()
        else:
            self.udev_banner.hide()
        self._update_buttons()
        if (
            self.ctx.settings.auto_connect
            and self.ctx.info is None
            and len(boards) == 1
            and not blocked
            and not self._auto_tried
        ):
            self._auto_tried = True
            self.ctx.connect_board(boards[0], self._ask_matrix(boards[0]))
        if not boards:
            self._auto_tried = False

    def _ask_matrix(self, info) -> tuple[int, int] | None:
        if self.ctx.library.lookup(info.vid, info.pid) is not None:
            return None
        text, ok = QInputDialog.getText(
            self, "No definition", "No layout is known for this keyboard. Enter its matrix size as rows x cols:", text="6x21"
        )
        if not ok:
            return None
        try:
            rows, cols = (int(x) for x in text.lower().replace(" ", "").split("x"))
        except ValueError:
            return None
        return rows, cols

    def _selected(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def connect_selected(self) -> None:
        sel = self._selected()
        if not sel:
            return
        kind, data = sel
        if kind == "bootloader":
            self.open_flash.emit()
            return
        if not hid_transport.can_open(data.path):
            self.show_udev.emit(data)
            return
        rc = self._ask_matrix(data)
        if rc is None and self.ctx.library.lookup(data.vid, data.pid) is None:
            return
        self.ctx.connect_board(data, rc)

    def identify(self) -> None:
        self.ctx.run_on_board(lambda c: c.via.identify())

    def _update_buttons(self) -> None:
        connected = self.ctx.info is not None
        self.identify_btn.setEnabled(connected)
        self.disconnect_btn.setEnabled(connected)

    def on_board(self) -> None:
        self.refresh()

    def on_lost(self) -> None:
        self.refresh()
