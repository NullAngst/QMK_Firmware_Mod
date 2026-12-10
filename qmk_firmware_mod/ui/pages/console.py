# SPDX-License-Identifier: GPL-3.0-only
"""Raw console: send hand-typed reports and watch traffic."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout

from ...device.session import DENY_LIST, Denied
from ..widgets import page_title
from .base import Page


def parse_hex(text: str) -> bytes:
    cleaned = text.replace(",", " ").replace("0x", " ").split()
    data = bytes(int(x, 16) for x in cleaned)
    if not data or len(data) > 32:
        raise ValueError("enter 1 to 32 hex bytes")
    return data


class RawConsolePage(Page):
    title = "Raw console"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title(
            "Raw console",
            "Send 32-byte raw HID reports by hand. Commands "
            + ", ".join(f"0x{c:02X}" for c in sorted(DENY_LIST))
            + " are refused. Writes made here bypass the app's change tracking.",
        ))
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("e.g. 01  or  A7 0D")
        self.input.returnPressed.connect(self.send)
        send = QPushButton("Send")
        send.clicked.connect(self.send)
        row.addWidget(self.input)
        row.addWidget(send)
        lay.addLayout(row)
        self.error = QLabel("")
        self.error.setObjectName("warning")
        lay.addWidget(self.error)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        lay.addWidget(self.log, 1)
        ctx.traffic.connect(self._traffic)

    def available(self) -> bool:
        return self.ctx.state is not None and self.ctx.settings.show_raw_console

    def on_shown(self) -> None:
        self.ctx.worker.debug_traffic = True

    def on_hidden(self) -> None:
        self.ctx.worker.debug_traffic = self.ctx.settings.debug_log

    def _traffic(self, direction: str, data: bytes) -> None:
        arrow = ">>" if direction == "out" else "<<"
        self.log.appendPlainText(f"{arrow} {data.hex(' ')}")

    def send(self) -> None:
        self.error.setText("")
        try:
            data = parse_hex(self.input.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            return

        def failed(exc):
            if isinstance(exc, Denied):
                self.error.setText(str(exc))
            else:
                self.error.setText(f"{type(exc).__name__}: {exc}")

        self.ctx.run_on_board(lambda conn: conn.session.request(data), lambda r: None, failed)
