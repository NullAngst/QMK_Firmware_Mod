# SPDX-License-Identifier: GPL-3.0-only
"""Firmware page: features VIA cannot set live, generated into keymap source and built offline."""

from __future__ import annotations

import json
from pathlib import Path

from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...firmware import build, generator, workspace
from ...model.keycodes import KeycodeError
from ..widgets import ColorButton, confirm, page_title
from .base import KeycodeDialog, Page
from .keymap import layer_names

MOD_SETS = [
    ("Shift", ["SHIFT"]),
    ("Ctrl", ["CTRL"]),
    ("Alt", ["ALT"]),
    ("GUI", ["GUI"]),
    ("Ctrl + Shift", ["CTRL", "SHIFT"]),
    ("Ctrl + Alt", ["CTRL", "ALT"]),
    ("Alt + Shift", ["ALT", "SHIFT"]),
]


class BuildThread(QThread):
    line = pyqtSignal(str)
    done = pyqtSignal(object)

    def __init__(self, target: str, keymap: str, processor: str):
        super().__init__()
        self.target, self.keymap, self.processor = target, keymap, processor
        self.cancelled = False

    def run(self) -> None:
        try:
            result = build.run(
                self.target, self.keymap, self.processor,
                on_line=self.line.emit, should_stop=lambda: self.cancelled,
            )
        except OSError as exc:
            result = build.BuildResult(ok=False, firmware=None, log=str(exc))
        self.done.emit(result)


class KeyButton(QPushButton):
    def __init__(self, page: Page, code: int = 0):
        super().__init__()
        self.page = page
        self.code = code
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self) -> None:
        self.setText(" ".join(self.page.ctx.table.legend(self.code)) if self.code else "(none)")
        self.setToolTip(self.page.ctx.table.describe(self.code) if self.code else "")

    def _pick(self) -> None:
        code = KeycodeDialog.ask(self.page.ctx, self.page)
        if code is not None:
            self.code = code
            self._refresh()


class FirmwarePage(Page):
    title = "Firmware"
    flash_requested = pyqtSignal(object)  # Path

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.thread: BuildThread | None = None
        self.last_build: Path | None = None
        self.diags: list[build.Diagnostic] = []
        lay = QVBoxLayout(self)
        lay.addWidget(page_title(
            "Firmware",
            "Add features VIA cannot change live, then build firmware from your current keymap. "
            "Everything needed ships with the app and runs offline.",
        ))
        top = QFormLayout()
        self.target_label = QLabel("")
        self.keymap_name = QLineEdit("mine")
        self.keymap_name.setMaxLength(40)
        self.keymap_name.editingFinished.connect(self._load_features)
        self.tools_label = QLabel("")
        self.tools_label.setObjectName("warning")
        top.addRow("Build target", self.target_label)
        top.addRow("Keymap name", self.keymap_name)
        top.addRow("", self.tools_label)
        lay.addLayout(top)
        split = QSplitter()
        split.setOrientation(split.orientation().Vertical)
        self.tabs = QTabWidget()
        split.addWidget(self.tabs)
        out = QWidget()
        ol = QVBoxLayout(out)
        ol.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.build_btn = QPushButton("Generate and build")
        self.build_btn.setObjectName("primary")
        self.build_btn.clicked.connect(self.generate_and_build)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self._cancel)
        self.cancel_btn.setEnabled(False)
        folder = QPushButton("Open folder")
        folder.clicked.connect(self._open_folder)
        export = QPushButton("Export source bundle")
        export.clicked.connect(self._export)
        self.flash_btn = QPushButton("Flash this build")
        self.flash_btn.setEnabled(False)
        self.flash_btn.clicked.connect(lambda: self.flash_requested.emit(self.last_build))
        for b in (self.build_btn, self.cancel_btn, folder, export, self.flash_btn):
            row.addWidget(b)
        row.addStretch()
        self.size_label = QLabel("")
        row.addWidget(self.size_label)
        ol.addLayout(row)
        self.diag_list = QListWidget()
        self.diag_list.setMaximumHeight(90)
        self.diag_list.itemActivated.connect(self._show_diag)
        self.diag_list.itemClicked.connect(self._show_diag)
        ol.addWidget(self.diag_list)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        ol.addWidget(self.log, 1)
        split.addWidget(out)
        split.setSizes([360, 260])
        lay.addWidget(split, 1)
        self._build_tabs()

    def available(self) -> bool:
        return self.ctx.state is not None and self.ctx.defn is not None and bool(self.ctx.defn.layouts)

    # --- forms ----------------------------------------------------------
    def _build_tabs(self) -> None:
        self.tabs.clear()
        # Typing
        w = QWidget()
        f = QFormLayout(w)
        self.caps_word = QCheckBox("Caps Word (CW_TOGG): capitalise until a non-letter")
        self.both_shifts = QCheckBox("Both Shifts together turn on Caps Word")
        self.auto_shift = QCheckBox("Auto Shift: hold a key slightly longer for its shifted version")
        self.auto_shift_timeout = QSpinBox()
        self.auto_shift_timeout.setRange(50, 1000)
        self.auto_shift_timeout.setSuffix(" ms")
        self.repeat_key = QCheckBox("Repeat Key (QK_REP)")
        self.tapping_term = QSpinBox()
        self.tapping_term.setRange(50, 1000)
        self.tapping_term.setSuffix(" ms")
        self.quick_tap_on = QCheckBox("Set quick tap term")
        self.quick_tap = QSpinBox()
        self.quick_tap.setRange(0, 1000)
        self.quick_tap.setSuffix(" ms")
        self.permissive = QCheckBox("Permissive hold: a key tapped inside a held tap-hold key counts as hold")
        self.hold_other = QCheckBox("Hold on other key press: any other key press makes it a hold")
        f.addRow(self.caps_word)
        f.addRow(self.both_shifts)
        f.addRow(self.auto_shift)
        f.addRow("Auto Shift timeout", self.auto_shift_timeout)
        f.addRow(self.repeat_key)
        f.addRow("Tapping term", self.tapping_term)
        qrow = QHBoxLayout()
        qrow.addWidget(self.quick_tap_on)
        qrow.addWidget(self.quick_tap)
        f.addRow(qrow)
        f.addRow(self.permissive)
        f.addRow(self.hold_other)
        self.tabs.addTab(w, "Typing")
        # Tap dance
        self.td_table = QTableWidget(0, 3)
        self.td_table.setHorizontalHeaderLabels(["Tap", "Double tap", "Hold"])
        self.tabs.addTab(self._table_tab(
            self.td_table, self._add_td,
            "Assign TD(n) keys from the picker's Any tab, for example TD(0). Hold accepts MO(n) for a layer.",
        ), "Tap dance")
        # Combos
        self.combo_table = QTableWidget(0, 2)
        self.combo_table.setHorizontalHeaderLabels(["Keys pressed together (comma separated)", "Sends"])
        self.combo_term = QSpinBox()
        self.combo_term.setRange(10, 500)
        self.combo_term.setSuffix(" ms")
        ct = self._table_tab(self.combo_table, self._add_combo, "Example keys: KC_J, KC_K")
        ct.layout().insertWidget(0, self._labeled("Combo term", self.combo_term))
        self.tabs.addTab(ct, "Combos")
        # Key overrides
        self.ko_table = QTableWidget(0, 3)
        self.ko_table.setHorizontalHeaderLabels(["With modifier", "Key", "Sends instead"])
        self.tabs.addTab(self._table_tab(self.ko_table, self._add_ko, "Example: Shift + Backspace sends Delete."), "Key overrides")
        # Layer lighting
        w = QWidget()
        v = QVBoxLayout(w)
        note = QLabel("A color per layer, drawn over whatever lighting effect is running.")
        note.setObjectName("muted")
        v.addWidget(note)
        self.layer_rows = QFormLayout()
        v.addLayout(self.layer_rows)
        self.only_mapped = QCheckBox("Only light keys that do something on that layer")
        self.ll_toggle = QCheckBox("Add a keycode that turns layer lighting on and off (saved in EEPROM)")
        v.addWidget(self.only_mapped)
        v.addWidget(self.ll_toggle)
        v.addStretch()
        self.tabs.addTab(w, "Layer lighting")
        # Toggles
        self.toggle_table = QTableWidget(0, 3)
        self.toggle_table.setHorizontalHeaderLabels(["Name", "On by default", "Description"])
        self.tabs.addTab(self._table_tab(
            self.toggle_table, self._add_toggle,
            "Each toggle gets a keycode (TOG_NAME) that flips a bit stored in EEPROM, one write per press. "
            "Read it in custom code as user_config.name.",
        ), "Settings toggles")
        # Code
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.slot_pick = QComboBox()
        for slot in generator.HOOK_SLOTS:
            self.slot_pick.addItem(slot)
        self.slot_pick.currentTextChanged.connect(self._slot_changed)
        row.addWidget(self.slot_pick)
        self.deferred = QCheckBox("Enable deferred execution (defer_exec)")
        row.addWidget(self.deferred)
        row.addStretch()
        v.addLayout(row)
        self.slot_help = QLabel("")
        self.slot_help.setObjectName("muted")
        self.slot_help.setWordWrap(True)
        v.addWidget(self.slot_help)
        self.code_edit = QPlainTextEdit()
        self.code_edit.setPlaceholderText("C code for this function body")
        self.code_edit.textChanged.connect(self._code_edited)
        v.addWidget(self.code_edit, 1)
        self.tabs.addTab(w, "Custom code")
        self.code: dict[str, str] = {}
        self._current_slot = "globals"
        self._set_features(generator.Features())

    def _labeled(self, text: str, widget: QWidget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel(text))
        h.addWidget(widget)
        h.addStretch()
        return w

    def _table_tab(self, table: QTableWidget, add_fn, note: str) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        table.horizontalHeader().setStretchLastSection(True)
        v.addWidget(table, 1)
        row = QHBoxLayout()
        lbl = QLabel(note)
        lbl.setObjectName("muted")
        lbl.setWordWrap(True)
        row.addWidget(lbl, 1)
        add = QPushButton("Add")
        add.clicked.connect(lambda: add_fn())
        rem = QPushButton("Remove selected")
        rem.clicked.connect(lambda: table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None)
        row.addWidget(add)
        row.addWidget(rem)
        v.addLayout(row)
        return w

    def _add_td(self, td: generator.TapDance | None = None) -> None:
        td = td or generator.TapDance()
        r = self.td_table.rowCount()
        self.td_table.insertRow(r)
        for col, code in enumerate((td.tap, td.double_tap, td.hold)):
            self.td_table.setCellWidget(r, col, KeyButton(self, code))

    def _add_combo(self, combo: generator.Combo | None = None) -> None:
        combo = combo or generator.Combo()
        r = self.combo_table.rowCount()
        self.combo_table.insertRow(r)
        self.combo_table.setCellWidget(r, 0, QLineEdit(", ".join(self.ctx.table.to_c(k) for k in combo.keys)))
        self.combo_table.setCellWidget(r, 1, KeyButton(self, combo.result))

    def _add_ko(self, ko: generator.KeyOverride | None = None) -> None:
        ko = ko or generator.KeyOverride()
        r = self.ko_table.rowCount()
        self.ko_table.insertRow(r)
        mods = QComboBox()
        for label, value in MOD_SETS:
            mods.addItem(label, value)
        for i, (_l, value) in enumerate(MOD_SETS):
            if sorted(value) == sorted(ko.mods):
                mods.setCurrentIndex(i)
        self.ko_table.setCellWidget(r, 0, mods)
        self.ko_table.setCellWidget(r, 1, KeyButton(self, ko.trigger))
        self.ko_table.setCellWidget(r, 2, KeyButton(self, ko.replacement))

    def _add_toggle(self, t: generator.Toggle | None = None) -> None:
        t = t or generator.Toggle(f"setting_{self.toggle_table.rowCount() + 1}")
        r = self.toggle_table.rowCount()
        self.toggle_table.insertRow(r)
        self.toggle_table.setCellWidget(r, 0, QLineEdit(t.name))
        cb = QCheckBox()
        cb.setChecked(t.default)
        self.toggle_table.setCellWidget(r, 1, cb)
        self.toggle_table.setCellWidget(r, 2, QLineEdit(t.description))

    def _slot_changed(self, slot: str) -> None:
        self.code[self._current_slot] = self.code_edit.toPlainText()
        self._current_slot = slot
        self.slot_help.setText(generator.HOOK_SLOTS.get(slot, ""))
        self.code_edit.blockSignals(True)
        self.code_edit.setPlainText(self.code.get(slot, ""))
        self.code_edit.blockSignals(False)

    def _code_edited(self) -> None:
        self.code[self._current_slot] = self.code_edit.toPlainText()

    def _rebuild_layer_rows(self, colors: dict[str, list[int]]) -> None:
        while self.layer_rows.rowCount():
            self.layer_rows.removeRow(0)
        self.layer_widgets = []
        for i, name in enumerate(layer_names(self.ctx)):
            on = QCheckBox("Color")
            hsv = colors.get(str(i))
            on.setChecked(hsv is not None)
            btn = ColorButton(tuple(hsv) if hsv else (170, 255, 200))
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(on)
            h.addWidget(btn)
            h.addStretch()
            self.layer_rows.addRow(name, row)
            self.layer_widgets.append((on, btn))

    def _set_features(self, f: generator.Features) -> None:
        self.caps_word.setChecked(f.caps_word)
        self.both_shifts.setChecked(f.both_shifts_caps_word)
        self.auto_shift.setChecked(f.auto_shift)
        self.auto_shift_timeout.setValue(f.auto_shift_timeout)
        self.repeat_key.setChecked(f.repeat_key)
        self.tapping_term.setValue(f.tapping_term)
        self.quick_tap_on.setChecked(f.quick_tap_term is not None)
        self.quick_tap.setValue(f.quick_tap_term or 100)
        self.permissive.setChecked(f.permissive_hold)
        self.hold_other.setChecked(f.hold_on_other_key_press)
        for table in (self.td_table, self.combo_table, self.ko_table, self.toggle_table):
            table.setRowCount(0)
        for td in f.tap_dances:
            self._add_td(td)
        for combo in f.combos:
            self._add_combo(combo)
        self.combo_term.setValue(f.combo_term)
        for ko in f.key_overrides:
            self._add_ko(ko)
        for t in f.toggles:
            self._add_toggle(t)
        self._rebuild_layer_rows(f.layer_colors)
        self.only_mapped.setChecked(f.layer_lighting_only_mapped)
        self.ll_toggle.setChecked(f.layer_lighting_toggle)
        self.deferred.setChecked(f.deferred_exec)
        self.code = dict(f.code)
        self._current_slot = self.slot_pick.currentText()
        self.code_edit.blockSignals(True)
        self.code_edit.setPlainText(self.code.get(self._current_slot, ""))
        self.code_edit.blockSignals(False)
        self.slot_help.setText(generator.HOOK_SLOTS.get(self._current_slot, ""))

    def features(self) -> generator.Features:
        f = generator.Features()
        f.caps_word = self.caps_word.isChecked()
        f.both_shifts_caps_word = self.both_shifts.isChecked()
        f.auto_shift = self.auto_shift.isChecked()
        f.auto_shift_timeout = self.auto_shift_timeout.value()
        f.repeat_key = self.repeat_key.isChecked()
        f.tapping_term = self.tapping_term.value()
        f.quick_tap_term = self.quick_tap.value() if self.quick_tap_on.isChecked() else None
        f.permissive_hold = self.permissive.isChecked()
        f.hold_on_other_key_press = self.hold_other.isChecked()
        for r in range(self.td_table.rowCount()):
            codes = [self.td_table.cellWidget(r, c).code for c in range(3)]
            f.tap_dances.append(generator.TapDance(*codes))
        for r in range(self.combo_table.rowCount()):
            text = self.combo_table.cellWidget(r, 0).text()
            keys = []
            for part in text.split(","):
                if part.strip():
                    try:
                        keys.append(self.ctx.table.parse(part))
                    except KeycodeError as exc:
                        raise generator.GeneratorError(f"combo {r + 1}: {exc}") from exc
            f.combos.append(generator.Combo(keys, self.combo_table.cellWidget(r, 1).code))
        f.combo_term = self.combo_term.value()
        for r in range(self.ko_table.rowCount()):
            f.key_overrides.append(generator.KeyOverride(
                list(self.ko_table.cellWidget(r, 0).currentData()),
                self.ko_table.cellWidget(r, 1).code,
                self.ko_table.cellWidget(r, 2).code,
            ))
        for r in range(self.toggle_table.rowCount()):
            name = self.toggle_table.cellWidget(r, 0).text().strip()
            if name:
                f.toggles.append(generator.Toggle(
                    name, self.toggle_table.cellWidget(r, 1).isChecked(), self.toggle_table.cellWidget(r, 2).text()
                ))
        for i, (on, btn) in enumerate(getattr(self, "layer_widgets", [])):
            if on.isChecked():
                f.layer_colors[str(i)] = list(btn.hsv)
        f.layer_lighting_only_mapped = self.only_mapped.isChecked()
        f.layer_lighting_toggle = self.ll_toggle.isChecked()
        f.deferred_exec = self.deferred.isChecked()
        self.code[self._current_slot] = self.code_edit.toPlainText()
        f.code = {k: v for k, v in self.code.items() if v.strip()}
        return f

    # --- board -------------------------------------------------------------
    def on_board(self) -> None:
        defn = self.ctx.defn
        if defn is None:
            return
        self.target_label.setText(f"{defn.target}   ({defn.processor}, {defn.bootloader})" if defn.target else "none")
        missing = workspace.missing_tools() if workspace.tree_available() else ["bundled QMK tree"]
        self.tools_label.setText(f"Missing: {', '.join(missing)}. Building needs the AppImage's bundled tools." if missing else "")
        self.build_btn.setEnabled(not missing and bool(defn.target))
        self._load_features()

    def _folder(self) -> Path | None:
        defn = self.ctx.defn
        name = self.keymap_name.text().strip()
        if defn is None or not defn.target or not workspace.valid_keymap_name(name):
            return None
        return workspace.keymap_dir(defn.target, name)

    def _load_features(self) -> None:
        folder = self._folder()
        if folder is None:
            return
        f = generator.load_features(folder)
        self._set_features(f or generator.Features())

    # --- build ---------------------------------------------------------------
    def generate_and_build(self) -> None:
        st, defn = self.ctx.state, self.ctx.defn
        name = self.keymap_name.text().strip()
        if st is None or defn is None:
            return
        if not workspace.valid_keymap_name(name):
            QMessageBox.warning(self, "Keymap name", "Use 1-40 lowercase letters, digits or underscores, "
                                "and not default, keychron or via.")
            return
        try:
            features = self.features()
            gen = generator.generate(st, defn, self.ctx.table, features, name)
        except generator.GeneratorError as exc:
            QMessageBox.warning(self, "Cannot generate", str(exc))
            return
        folder = workspace.keymap_dir(defn.target, name)
        edited = generator.hand_edited(folder)
        if edited and not confirm(self, "Hand-edited files",
                                  f"These files were changed outside the app: {', '.join(edited)}. Overwrite them?",
                                  "Overwrite"):
            return
        generator.write(folder, gen, force=True)
        for entry in gen.sidecar["custom_keycodes"]:
            self.ctx.table.custom_names[entry["code"]] = (entry["name"], entry["title"])
        self.log.clear()
        self.diag_list.clear()
        self.size_label.setText("")
        self.flash_btn.setEnabled(False)
        self.log.appendPlainText(" ".join(build.build_command(defn.target, name)))
        self.thread = BuildThread(defn.target, name, defn.processor)
        self.thread.line.connect(self.log.appendPlainText)
        self.thread.done.connect(self._built)
        self.build_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.thread.start()

    def _cancel(self) -> None:
        if self.thread is not None:
            self.thread.cancelled = True

    def _built(self, result: build.BuildResult) -> None:
        self.build_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.diags = [d for d in result.diagnostics if d.kind != "warning"] + [
            d for d in result.diagnostics if d.kind == "warning"
        ]
        for d in self.diags:
            item = QListWidgetItem(f"{d.kind}: {d.file}:{d.line}: {d.message}")
            self.diag_list.addItem(item)
        if result.ok and result.firmware is not None:
            self.last_build = result.firmware
            self.flash_btn.setEnabled(True)
            if result.flash_size:
                pct = 100 * result.size / result.flash_size
                self.size_label.setText(f"{result.size:,} of {result.flash_size:,} bytes ({pct:.0f}%)")
            else:
                self.size_label.setText(f"{result.size:,} bytes")
            self.ctx.message.emit(f"Built {result.firmware.name}")
        else:
            self.size_label.setText("Build failed")

    def _show_diag(self, item: QListWidgetItem) -> None:
        idx = self.diag_list.row(item)
        if 0 <= idx < len(self.diags):
            d = self.diags[idx]
            snippet = build.source_snippet(d) or "(source not found)"
            QMessageBox.information(self, f"{d.file}:{d.line}", f"{d.message}\n\n{snippet}")

    def _open_folder(self) -> None:
        folder = self._folder()
        if folder is None:
            return
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _export(self) -> None:
        folder = self._folder()
        if folder is None or not folder.is_dir():
            QMessageBox.information(self, "Nothing to export", "Generate a keymap first.")
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Export source bundle", str(Path.home() / f"{folder.name}_source.tar.gz"),
                                              "Tar archives (*.tar.gz)")
        if dest:
            sources = paths.share_dir() / "sources.json"
            generator.export_source_bundle(folder, Path(dest), sources)
            self.ctx.message.emit(f"Exported {dest}")


def sources_text() -> str:
    path = paths.share_dir() / "sources.json"
    try:
        return json.dumps(json.loads(path.read_text()), indent=1)
    except (OSError, ValueError):
        return "(no sources.json in this build)"
