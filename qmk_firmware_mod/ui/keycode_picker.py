# SPDX-License-Identifier: GPL-3.0-only
"""Pick a keycode: categories, search, builders for layers and mod-tap, free text."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..model.keycodes import KeycodeError, KeycodeTable, mods_to_text
from .widgets import FlowLayout

MOD_CHOICES = [("Ctrl", 0x01), ("Shift", 0x02), ("Alt", 0x04), ("GUI", 0x08)]

CATEGORIES = [
    ("Basic", lambda kc: kc.group == "basic" and not kc.key.startswith(("KC_KP_", "KC_NUM"))),
    ("Modifiers", lambda kc: kc.group == "modifiers"),
    ("Media and system", lambda kc: kc.group in ("media", "system")),
    ("Mouse", lambda kc: kc.group == "mouse"),
    ("Numpad", lambda kc: kc.group == "basic" and kc.key.startswith(("KC_KP_", "KC_NUM"))),
    ("Lighting", lambda kc: kc.group in ("rgb_matrix", "rgb", "underglow", "backlight", "led_matrix")),
    ("QMK special", lambda kc: kc.group in ("quantum", "magic", "connection", "audio", "swap_hands")),
]


class KeycodePicker(QWidget):
    picked = pyqtSignal(int)

    def __init__(self, table: KeycodeTable, parent=None):
        super().__init__(parent)
        self.table = table
        self.layers = 4
        self.macro_count = 16
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search keycodes")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.buttons: list[QToolButton] = []
        self.rebuild()

    def set_board(self, layers: int, macro_count: int) -> None:
        self.layers = max(1, layers)
        self.macro_count = macro_count
        self.rebuild()

    def _button(self, code: int, parent_layout: FlowLayout) -> QToolButton:
        b = QToolButton()
        b.setText("\n".join(self.table.legend(code)))
        b.setToolTip(self.table.describe(code))
        b.setMinimumSize(58, 40)
        b.setProperty("search", (self.table.to_c(code) + " " + self.table.describe(code)).lower())
        b.clicked.connect(lambda _=False, c=code: self.picked.emit(c))
        parent_layout.addWidget(b)
        self.buttons.append(b)
        return b

    def _flow_tab(self, title: str, codes: list[int]) -> None:
        inner = QWidget()
        flow = FlowLayout(inner)
        for code in codes:
            self._button(code, flow)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        self.tabs.addTab(area, title)

    def rebuild(self) -> None:
        self.tabs.clear()
        self.buttons = []
        values = sorted(self.table.by_code.values(), key=lambda k: k.code)
        for title, test in CATEGORIES:
            codes = [kc.code for kc in values if test(kc)]
            if codes:
                self._flow_tab(title, codes)
        self.tabs.addTab(self._layers_tab(), "Layers")
        self.tabs.addTab(self._modtap_tab(), "Mod-Tap")
        osm = [self.table.range_start("QK_ONE_SHOT_MOD") | m for m in (1, 2, 4, 8, 0x11, 0x12, 0x14, 0x18, 7, 0xF)]
        self._flow_tab("One-shot mods", osm)
        macro_base = self.table.range_start("QK_MACRO")
        self._flow_tab("Macros", [macro_base + i for i in range(self.macro_count)])
        board = sorted(self.table.custom_names)
        if board:
            self._flow_tab("Board-specific", board)
        self.tabs.addTab(self._any_tab(), "Any")
        self._filter(self.search.text())

    def _layers_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        inner = QWidget()
        flow = FlowLayout(inner)
        for _func, rng in (("MO", "QK_MOMENTARY"), ("TG", "QK_TOGGLE_LAYER"), ("TT", "QK_LAYER_TAP_TOGGLE"),
                          ("OSL", "QK_ONE_SHOT_LAYER"), ("TO", "QK_TO"), ("DF", "QK_DEF_LAYER"),
                          ("PDF", "QK_PERSISTENT_DEF_LAYER")):
            if rng not in self.table.ranges:
                continue
            for layer in range(self.layers):
                self._button(self.table.range_start(rng) + layer, flow)
        v.addWidget(inner)
        row = QHBoxLayout()
        row.addWidget(QLabel("Layer-tap: hold for layer"))
        self.lt_layer = QSpinBox()
        self.lt_layer.setRange(0, min(15, self.layers - 1))
        row.addWidget(self.lt_layer)
        row.addWidget(QLabel("tap for"))
        self.lt_key = self._basic_combo()
        row.addWidget(self.lt_key)
        go = QPushButton("Use")
        go.clicked.connect(lambda: self.picked.emit(
            self.table.range_start("QK_LAYER_TAP") | (self.lt_layer.value() << 8) | self.lt_key.currentData()))
        row.addWidget(go)
        row.addStretch()
        v.addLayout(row)
        help_text = QLabel(
            "MO: on while held. TG: tap to toggle. TT: held = MO, tapped a few times = TG. "
            "OSL: on for the next key. TO: switch to only that layer. DF: change the base layer."
        )
        help_text.setObjectName("muted")
        help_text.setWordWrap(True)
        v.addWidget(help_text)
        v.addStretch()
        return w

    def _basic_combo(self) -> QComboBox:
        box = QComboBox()
        for kc in sorted(self.table.by_code.values(), key=lambda k: k.code):
            if kc.group in ("basic", "modifiers") and kc.code > 1:
                box.addItem(f"{kc.short}  ({kc.label})" if kc.label else kc.short, kc.code)
        return box

    def _modtap_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Hold for"))
        self.mt_checks = []
        for name, bit in MOD_CHOICES:
            cb = QCheckBox(name)
            cb.setProperty("bit", bit)
            self.mt_checks.append(cb)
            row.addWidget(cb)
        self.mt_right = QCheckBox("right-hand")
        row.addWidget(self.mt_right)
        v.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Tap for"))
        self.mt_key = self._basic_combo()
        row2.addWidget(self.mt_key)
        self.mt_wrap = QCheckBox("Send key with these mods instead (no tap/hold)")
        row2.addWidget(self.mt_wrap)
        go = QPushButton("Use")
        go.clicked.connect(self._emit_modtap)
        row2.addWidget(go)
        row2.addStretch()
        v.addLayout(row2)
        note = QLabel("Mod-tap sends the modifier while held and the key when tapped. Only basic keys can be tapped.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addStretch()
        return w

    def _emit_modtap(self) -> None:
        mods = 0
        for cb in self.mt_checks:
            if cb.isChecked():
                mods |= cb.property("bit")
        if not mods:
            return
        if self.mt_right.isChecked():
            mods |= 0x10
        key = self.mt_key.currentData()
        if self.mt_wrap.isChecked():
            self.picked.emit((mods << 8) | key)
        else:
            self.picked.emit(self.table.range_start("QK_MOD_TAP") | (mods << 8) | key)

    def _any_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.any_edit = QLineEdit()
        self.any_edit.setPlaceholderText("LT(1, KC_SPC), LCTL(KC_C), MT(MOD_LCTL | MOD_LSFT, KC_A), 0x7C00")
        self.any_edit.returnPressed.connect(self._emit_any)
        row.addWidget(self.any_edit)
        go = QPushButton("Use")
        go.clicked.connect(self._emit_any)
        row.addWidget(go)
        v.addLayout(row)
        self.any_result = QLabel("")
        self.any_result.setObjectName("muted")
        v.addWidget(self.any_result)
        self.any_edit.textChanged.connect(self._preview_any)
        v.addStretch()
        return w

    def _preview_any(self, text: str) -> None:
        if not text.strip():
            self.any_result.setText("")
            return
        try:
            code = self.table.parse(text)
            self.any_result.setText(f"0x{code:04X}: {self.table.describe(code)}")
        except KeycodeError as exc:
            self.any_result.setText(str(exc))

    def _emit_any(self) -> None:
        try:
            self.picked.emit(self.table.parse(self.any_edit.text()))
        except KeycodeError as exc:
            self.any_result.setText(str(exc))

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for b in self.buttons:
            b.setVisible(not needle or needle in (b.property("search") or ""))


def mods_label(mods: int) -> str:
    return mods_to_text(mods)
