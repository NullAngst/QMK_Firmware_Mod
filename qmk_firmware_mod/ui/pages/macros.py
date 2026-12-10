# SPDX-License-Identifier: GPL-3.0-only
"""Macro editor and recorder."""

from __future__ import annotations

import time

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
)

from ...device import mirror
from ...model import macros as mac
from ...model.macros import Action
from ..widgets import page_title
from .base import KeycodeDialog, Page

# Linux evdev key code -> HID usage. Qt's nativeScanCode is evdev + 8 on X11 and Wayland.
EVDEV_TO_HID = {
    1: 0x29, 2: 0x1E, 3: 0x1F, 4: 0x20, 5: 0x21, 6: 0x22, 7: 0x23, 8: 0x24, 9: 0x25, 10: 0x26, 11: 0x27,
    12: 0x2D, 13: 0x2E, 14: 0x2A, 15: 0x2B, 16: 0x14, 17: 0x1A, 18: 0x08, 19: 0x15, 20: 0x17, 21: 0x1C,
    22: 0x18, 23: 0x0C, 24: 0x12, 25: 0x13, 26: 0x2F, 27: 0x30, 28: 0x28, 29: 0xE0, 30: 0x04, 31: 0x16,
    32: 0x07, 33: 0x09, 34: 0x0A, 35: 0x0B, 36: 0x0D, 37: 0x0E, 38: 0x0F, 39: 0x33, 40: 0x34, 41: 0x35,
    42: 0xE1, 43: 0x31, 44: 0x1D, 45: 0x1B, 46: 0x06, 47: 0x19, 48: 0x05, 49: 0x11, 50: 0x10, 51: 0x36,
    52: 0x37, 53: 0x38, 54: 0xE5, 55: 0x55, 56: 0xE2, 57: 0x2C, 58: 0x39, 59: 0x3A, 60: 0x3B, 61: 0x3C,
    62: 0x3D, 63: 0x3E, 64: 0x3F, 65: 0x40, 66: 0x41, 67: 0x42, 68: 0x43, 69: 0x53, 70: 0x47, 71: 0x5F,
    72: 0x60, 73: 0x61, 74: 0x56, 75: 0x5C, 76: 0x5D, 77: 0x5E, 78: 0x57, 79: 0x59, 80: 0x5A, 81: 0x5B,
    82: 0x62, 83: 0x63, 86: 0x64, 87: 0x44, 88: 0x45, 96: 0x58, 97: 0xE4, 98: 0x54, 99: 0x46, 100: 0xE6,
    102: 0x4A, 103: 0x52, 104: 0x4B, 105: 0x50, 106: 0x4F, 107: 0x4D, 108: 0x51, 109: 0x4E, 110: 0x49,
    111: 0x4C, 119: 0x48, 125: 0xE3, 126: 0xE7, 127: 0x65,
    **{183 + i: 0x68 + i for i in range(12)},
}

KINDS = [("text", "Type text"), ("tap", "Tap key"), ("down", "Press key"), ("up", "Release key"), ("delay", "Wait (ms)")]


class RecorderDialog(QDialog):
    """Captures key presses while focused."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Record a macro")
        self.resize(480, 260)
        self.actions: list[Action] = []
        self._last = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Type the keys to record while this window has focus. Click Stop when done."))
        self.keep_delays = QCheckBox("Record delays between keys (rounded to 10 ms)")
        lay.addWidget(self.keep_delays)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview, 1)
        buttons = QDialogButtonBox()
        buttons.addButton("Stop", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        for child in self.findChildren(QPushButton):
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.keep_delays.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and not event.isAutoRepeat():
            hid = EVDEV_TO_HID.get(event.nativeScanCode() - 8)
            if hid is not None:
                now = time.monotonic()
                if self.keep_delays.isChecked() and self._last is not None:
                    ms = int(round((now - self._last) * 100)) * 10
                    if ms > 0:
                        self.actions.append(Action("delay", min(ms, 65535)))
                self._last = now
                kind = "down" if event.type() == QEvent.Type.KeyPress else "up"
                self.actions.append(Action(kind, hid))
                self.preview.setText(f"{len(self.actions)} actions recorded")
            return True
        return super().eventFilter(obj, event)

    def simplified(self) -> list[Action]:
        """Turn press+release pairs of the same key into taps."""
        out: list[Action] = []
        i = 0
        acts = self.actions
        while i < len(acts):
            a = acts[i]
            if a.kind == "down" and i + 1 < len(acts) and acts[i + 1].kind == "up" and acts[i + 1].value == a.value:
                out.append(Action("tap", a.value))
                i += 2
                continue
            out.append(a)
            i += 1
        return out


class MacrosPage(Page):
    title = "Macros"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.macros: list[list[Action]] = []
        self.current = -1
        self.dirty = False
        lay = QVBoxLayout(self)
        lay.addWidget(page_title(
            "Macros",
            "Macros live in the keyboard in plain text. Do not store passwords in them. "
            "Assign a macro to a key from the Macros tab of the keycode picker.",
        ))
        usage = QHBoxLayout()
        self.usage = QProgressBar()
        self.usage.setFormat("%v of %m bytes used")
        usage.addWidget(self.usage)
        lay.addLayout(usage)
        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(220)
        self.list.currentRowChanged.connect(self._select)
        body.addWidget(self.list)
        right = QVBoxLayout()
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Action", "Value"])
        self.table.horizontalHeader().setStretchLastSection(True)
        right.addWidget(self.table, 1)
        row = QHBoxLayout()
        for kind, label in KINDS:
            b = QPushButton(f"+ {label}")
            b.clicked.connect(lambda _=False, k=kind: self._add(k))
            row.addWidget(b)
        rem = QPushButton("Remove row")
        rem.clicked.connect(self._remove_row)
        row.addWidget(rem)
        rec = QPushButton("Record")
        rec.clicked.connect(self._record)
        row.addWidget(rec)
        right.addLayout(row)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        save_row = QHBoxLayout()
        self.error = QLabel("")
        self.error.setObjectName("warning")
        save_row.addWidget(self.error)
        save_row.addStretch()
        clear = QPushButton("Clear macro")
        clear.clicked.connect(self._clear)
        save_row.addWidget(clear)
        self.save_btn = QPushButton("Save to keyboard")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        save_row.addWidget(self.save_btn)
        right.addLayout(save_row)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)

    def available(self) -> bool:
        return self.ctx.state is not None and self.ctx.state.macro_count > 0

    def on_board(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        self.macros = mac.decode_buffer(st.macro_buffer, st.macro_count)
        self.dirty = False
        self.list.clear()
        for i in range(st.macro_count):
            self.list.addItem(f"M{i}")
        self.list.setCurrentRow(0)
        self._update_usage()

    def has_unsaved(self) -> bool:
        return self.dirty

    def _legend(self, code: int) -> str:
        return " ".join(self.ctx.table.legend(code))

    def _select(self, index: int) -> None:
        self._read_table()
        self.current = index
        self._fill_table()

    def _fill_table(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        if 0 <= self.current < len(self.macros):
            for action in self.macros[self.current]:
                self._append_row(action)
        self.table.blockSignals(False)
        self._update_summary()

    def _append_row(self, action: Action) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        kind = QComboBox()
        for k, label in KINDS:
            kind.addItem(label, k)
        kind.setCurrentIndex([k for k, _ in KINDS].index(action.kind))
        kind.currentIndexChanged.connect(lambda _i: self._kind_changed())
        self.table.setCellWidget(r, 0, kind)
        if action.kind == "text":
            edit = QLineEdit(str(action.value))
            edit.textChanged.connect(lambda _t: self._value_changed())
            self.table.setCellWidget(r, 1, edit)
        elif action.kind == "delay":
            spin = QSpinBox()
            spin.setRange(0, 65535)
            spin.setValue(int(action.value))
            spin.valueChanged.connect(lambda _v: self._value_changed())
            self.table.setCellWidget(r, 1, spin)
        else:
            b = QPushButton(self._legend(int(action.value)))
            b.setProperty("code", int(action.value))
            b.clicked.connect(lambda _=False, btn=b: self._pick_key(btn))
            self.table.setCellWidget(r, 1, b)

    def _pick_key(self, button: QPushButton) -> None:
        code = KeycodeDialog.ask(self.ctx, self, "Key for this action")
        if code is None:
            return
        if code > 0xFF:
            self.error.setText("Tap, press and release only take basic keys.")
            return
        button.setProperty("code", code)
        button.setText(self._legend(code))
        self._value_changed()

    def _read_table(self) -> None:
        if not (0 <= self.current < len(self.macros)):
            return
        out = []
        for r in range(self.table.rowCount()):
            kind = self.table.cellWidget(r, 0).currentData()
            w = self.table.cellWidget(r, 1)
            if isinstance(w, QLineEdit):
                value = w.text() if kind == "text" else 0
            elif isinstance(w, QSpinBox):
                value = w.value()
            else:
                value = int(w.property("code") or 4)
            if kind == "text" and not isinstance(w, QLineEdit):
                value = ""
            if kind in ("tap", "down", "up") and not isinstance(w, QPushButton):
                value = 4
            if kind == "delay" and not isinstance(w, QSpinBox):
                value = 100
            out.append(Action(kind, value))
        self.macros[self.current] = out

    def _value_changed(self) -> None:
        self._read_table()
        self.dirty = True
        self._update_usage()

    def _kind_changed(self) -> None:
        self._read_table()
        self.dirty = True
        # Rebuild so the value widget matches the new action type.
        self._fill_table()
        self._update_usage()

    def _add(self, kind: str) -> None:
        if self.current < 0:
            return
        default = {"text": "", "delay": 100}.get(kind, 0x04)
        self._read_table()
        self.macros[self.current].append(Action(kind, default))
        self.dirty = True
        self._fill_table()
        self._update_usage()

    def _remove_row(self) -> None:
        r = self.table.currentRow()
        if r < 0 or self.current < 0:
            return
        self._read_table()
        del self.macros[self.current][r]
        self.dirty = True
        self._fill_table()
        self._update_usage()

    def _clear(self) -> None:
        if self.current >= 0:
            self.macros[self.current] = []
            self.dirty = True
            self._fill_table()
            self._update_usage()

    def _record(self) -> None:
        if self.current < 0:
            return
        d = RecorderDialog(self)
        if d.exec() == QDialog.DialogCode.Accepted and d.actions:
            self._read_table()
            self.macros[self.current] += d.simplified()
            self.dirty = True
            self._fill_table()
            self._update_usage()

    def _update_summary(self) -> None:
        if 0 <= self.current < len(self.macros):
            self.summary.setText(mac.to_text(self.macros[self.current], self._legend) or "(empty)")

    def _update_usage(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        self.error.setText("")
        try:
            used = mac.encoded_size(self.macros)
        except mac.MacroError as exc:
            self.error.setText(str(exc))
            used = 0
        self.usage.setMaximum(st.macro_size)
        self.usage.setValue(min(used, st.macro_size))
        if used > st.macro_size:
            self.error.setText(f"Macros need {used} bytes, the keyboard has {st.macro_size}.")
        self.save_btn.setEnabled(self.dirty and not self.error.text())
        self._update_summary()

    def save(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        self._read_table()
        try:
            buf = mac.encode_buffer(self.macros, st.macro_size)
        except mac.MacroError as exc:
            self.error.setText(str(exc))
            return

        def done(_):
            self.dirty = False
            self.save_btn.setEnabled(False)
            self.ctx.message.emit("Macros saved")

        self.ctx.run_on_board(lambda conn: mirror.apply_macros(conn, buf), done, changed="macros")
