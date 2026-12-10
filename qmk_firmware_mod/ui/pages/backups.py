# SPDX-License-Identifier: GPL-3.0-only
"""Backups and Profiles pages."""

from __future__ import annotations

import json
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ... import backups
from ...device import mirror
from ...model import profile
from ..widgets import confirm, page_title
from .base import Page


def describe_diff(ctx, desired) -> str:
    st = ctx.state
    lines = []
    keys = sum(
        1
        for la in range(st.layers)
        for r in range(st.rows)
        for c in range(st.cols)
        if desired.keymap[la][r][c] != st.keymap[la][r][c]
    )
    if keys:
        lines.append(f"{keys} key(s) differ")
    enc = sum(1 for a, b in zip(desired.encoder_map, st.encoder_map, strict=False) for x, y in zip(a, b, strict=False) if x != y)
    if enc:
        lines.append(f"{enc} knob setting(s) differ")
    if desired.macro_buffer != st.macro_buffer:
        lines.append("macros differ")
    if desired.lighting != st.lighting:
        lines.append("lighting differs")
    if desired.keychron != st.keychron:
        lines.append("Keychron settings differ")
    return ", ".join(lines) or "same as the keyboard now"


class BackupsPage(Page):
    title = "Backups"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title(
            "Backups",
            "Taken automatically on the first connection, before every flash, before a keymap reset and before loading a profile.",
        ))
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show)
        lay.addWidget(self.list, 1)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        lay.addWidget(self.detail)
        row = QHBoxLayout()
        take = QPushButton("Back up now")
        take.clicked.connect(self._take)
        self.restore_btn = QPushButton("Restore selected")
        self.restore_btn.setObjectName("primary")
        self.restore_btn.clicked.connect(self._restore)
        row.addWidget(take)
        row.addStretch()
        row.addWidget(self.restore_btn)
        lay.addLayout(row)

    def on_board(self) -> None:
        self.refresh()

    def on_shown(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        st = self.ctx.state
        if st is None:
            return
        for b in backups.list_backups(st.device_key):
            label = f"{b.when}   {b.reason}"
            if b.first:
                label += "   (as first connected, never pruned)"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(b.path))
            self.list.addItem(item)

    def _desired(self, path: str):
        data = profile.load(Path(path))
        return profile.apply_profile(data, self.ctx.state)

    def _show(self, item, _prev=None) -> None:
        if item is None or self.ctx.state is None:
            self.detail.setText("")
            return
        try:
            self.detail.setText("Compared with the keyboard now: " + describe_diff(self.ctx, self._desired(item.data(Qt.ItemDataRole.UserRole))))
        except (OSError, ValueError, profile.ProfileError) as exc:
            self.detail.setText(f"Cannot read this backup: {exc}")

    def _take(self) -> None:
        self.ctx.backup("manual")
        self.refresh()

    def _restore(self) -> None:
        item = self.list.currentItem()
        if item is None or self.ctx.state is None:
            return
        try:
            desired = self._desired(item.data(Qt.ItemDataRole.UserRole))
        except (OSError, ValueError, profile.ProfileError) as exc:
            QMessageBox.warning(self, "Cannot restore", str(exc))
            return
        if not confirm(self, "Restore backup", "Write this backup to the keyboard? Only differences are written."):
            return
        self.ctx.run_on_board(lambda conn: mirror.apply_state(conn, desired), changed="all",
                              done=lambda n: (self.ctx.message.emit(f"Restored ({n} writes)"), self.on_board()))


class ProfilesPage(Page):
    title = "Profiles"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Profiles", "Save the whole live setup to a file and load it back, or move layouts between tools."))
        for text, fn in (
            ("Save profile...", self._save),
            ("Load profile...", self._load),
            ("Import VIA-style layout backup...", self._import_via),
            ("Export VIA-style layout backup...", self._export_via),
            ("Export QMK keymap.json...", self._export_keymap_json),
        ):
            b = QPushButton(text)
            b.clicked.connect(fn)
            lay.addWidget(b)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        lay.addWidget(self.out, 1)

    def _home(self, name: str) -> str:
        return str(Path.home() / name)

    def _save(self) -> None:
        st = self.ctx.state
        path, _ = QFileDialog.getSaveFileName(self, "Save profile", self._home(f"{st.name.replace(' ', '_')}.json"), "JSON (*.json)")
        if path:
            profile.save(profile.to_profile(st), Path(path))
            self.out.setPlainText(f"Saved {path}")

    def _load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load profile", self._home(""), "JSON (*.json)")
        if not path:
            return
        try:
            desired = profile.apply_profile(profile.load(Path(path)), self.ctx.state)
        except (OSError, ValueError, profile.ProfileError) as exc:
            QMessageBox.warning(self, "Cannot load", str(exc))
            return
        summary = describe_diff(self.ctx, desired)
        if not confirm(self, "Load profile", f"{summary}. Write the differences to the keyboard? A backup is taken first."):
            return
        self.ctx.backup("before loading a profile")
        self.ctx.run_on_board(lambda conn: mirror.apply_state(conn, desired), changed="all",
                              done=lambda n: self.out.setPlainText(f"Loaded {path}: {n} writes"))

    def _import_via(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import layout backup", self._home(""), "JSON (*.json *.layout.json)")
        if not path:
            return
        try:
            desired, warnings = profile.import_via_backup(json.loads(Path(path).read_text()), self.ctx.state, self.ctx.table)
        except (OSError, ValueError, profile.ProfileError) as exc:
            QMessageBox.warning(self, "Cannot import", str(exc))
            return
        if not confirm(self, "Import layout", describe_diff(self.ctx, desired) + ". Write it to the keyboard?"):
            return
        self.ctx.backup("before importing a layout")
        self.ctx.run_on_board(
            lambda conn: mirror.apply_state(conn, desired),
            changed="all",
            done=lambda n: self.out.setPlainText("\n".join([f"Imported {path}: {n} writes", *warnings])),
        )

    def _export_via(self) -> None:
        st = self.ctx.state
        path, _ = QFileDialog.getSaveFileName(self, "Export layout backup", self._home(f"{st.name.replace(' ', '_')}.layout.json"), "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(profile.export_via_backup(st, self.ctx.table), indent=1))
            self.out.setPlainText(f"Exported {path}. Macros are not included in this format.")

    def _export_keymap_json(self) -> None:
        st, defn = self.ctx.state, self.ctx.defn
        try:
            data = profile.export_keymap_json(st, defn, self.ctx.table, "exported")
        except profile.ProfileError as exc:
            QMessageBox.warning(self, "Cannot export", str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export keymap.json", self._home("keymap.json"), "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(data, indent=1))
            self.out.setPlainText(f"Exported {path}")
