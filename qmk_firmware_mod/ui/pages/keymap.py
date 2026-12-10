# SPDX-License-Identifier: GPL-3.0-only
"""Keymap and Knob pages."""

from __future__ import annotations

import copy

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSplitter,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from ...device import mirror
from ...device.session import Unsupported
from ..keyboard_view import KeyboardView
from ..keycode_picker import KeycodePicker
from ..widgets import confirm, page_title
from .base import KeycodeDialog, Page

KEYCHRON_LAYER_NAMES = ["Mac base", "Mac Fn", "Win base", "Win Fn"]


def layer_names(ctx) -> list[str]:
    st = ctx.state
    if st is None:
        return []
    if st.keychron_info is not None and st.layers == 4 and ctx.defn and ctx.defn.target.startswith(("keychron/", "lemokey/")):
        return list(KEYCHRON_LAYER_NAMES)
    return [f"Layer {i}" for i in range(st.layers)]


class KeymapPage(Page):
    title = "Keymap"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.layer = 0
        self.selected: tuple[int, int] | None = None
        self.undo_stack: list[list[list[list[int]]]] = []
        self.redo_stack: list[list[list[list[int]]]] = []
        self.clipboard: list[list[int]] | None = None
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        head.addWidget(page_title("Keymap", "Click a key, or press it on the keyboard, then pick what it sends."))
        head.addStretch()
        self.layer_badge = QLabel("")
        self.layer_badge.setObjectName("muted")
        head.addWidget(self.layer_badge)
        lay.addLayout(head)
        self.tabs = QTabBar()
        self.tabs.currentChanged.connect(self._layer_changed)
        lay.addWidget(self.tabs)
        split = QSplitter()
        split.setOrientation(split.orientation().Vertical)
        self.view = KeyboardView()
        self.view.key_clicked.connect(self._key_clicked)
        split.addWidget(self.view)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.sel_label = QLabel("No key selected")
        tools.addWidget(self.sel_label)
        tools.addStretch()
        self.press_select = QCheckBox("Select by pressing a key")
        self.press_select.setChecked(True)
        tools.addWidget(self.press_select)
        for text, fn in (
            ("Undo", self.undo),
            ("Redo", self.redo),
            ("Copy layer", self.copy_layer),
            ("Paste layer", self.paste_layer),
            ("Swap layers", self.swap_layers),
            ("Fill with transparent", self.fill_transparent),
            ("Reset keymap", self.reset_keymap),
        ):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if text == "Reset keymap":
                b.setObjectName("danger")
            tools.addWidget(b)
        bl.addLayout(tools)
        self.picker = KeycodePicker(ctx.table)
        self.picker.picked.connect(self._assign)
        bl.addWidget(self.picker, 1)
        split.addWidget(bottom)
        split.setSizes([320, 300])
        lay.addWidget(split, 1)
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self.redo)
        self.poll = QTimer(self)
        self.poll.setInterval(60)
        self.poll.timeout.connect(self._poll_matrix)
        self._poll_busy = False
        self._last_pressed: set[tuple[int, int]] = set()
        ctx.layer_event.connect(lambda d, a: self._update_badge())

    # --- board -------------------------------------------------------
    def on_board(self) -> None:
        st, defn = self.ctx.state, self.ctx.defn
        if st is None or defn is None:
            return
        self.undo_stack.clear()
        self.redo_stack.clear()
        while self.tabs.count():
            self.tabs.removeTab(0)
        for name in layer_names(self.ctx):
            self.tabs.addTab(name)
        start = 0
        if st.keychron.layer is not None:
            start = min(st.keychron.layer.default_layer, st.layers - 1)
        self.view.set_keys(defn.keys_for_options(st.layout_options))
        self.picker.set_board(st.layers, st.macro_count)
        self.tabs.setCurrentIndex(start)
        self.layer = start
        self.refresh()
        self._update_badge()

    def on_lost(self) -> None:
        self.view.set_keys([])
        self.poll.stop()

    def on_state(self, kind: str) -> None:
        if kind in ("keymap", "all"):
            self.refresh()

    def on_shown(self) -> None:
        if self.ctx.state is not None:
            self.poll.start()

    def on_hidden(self) -> None:
        self.poll.stop()

    def _update_badge(self) -> None:
        st = self.ctx.state
        if st is None or st.keychron.layer is None:
            self.layer_badge.setText("")
            return
        names = layer_names(self.ctx)
        d, a = st.keychron.layer.default_layer, st.keychron.layer.active_layer
        dn = names[d] if d < len(names) else str(d)
        an = names[a] if a < len(names) else str(a)
        self.layer_badge.setText(f"Switch selects: {dn}   Active now: {an}")

    def refresh(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        t = self.ctx.table
        legends, tips = {}, {}
        for (r, c) in self.view.positions():
            if r < st.rows and c < st.cols:
                code = st.keymap[self.layer][r][c]
                legends[(r, c)] = t.legend(code)
                tips[(r, c)] = t.describe(code)
        self.view.set_legends(legends, tips)
        self.view.set_selected(self.selected)
        self._update_sel_label()

    def _update_sel_label(self) -> None:
        st = self.ctx.state
        if st is None or self.selected is None:
            self.sel_label.setText("No key selected")
            return
        r, c = self.selected
        code = st.keymap[self.layer][r][c]
        self.sel_label.setText(f"Key {r},{c}: {self.ctx.table.describe(code)}")

    def _layer_changed(self, index: int) -> None:
        if index >= 0:
            self.layer = index
            self.refresh()

    def _key_clicked(self, row: int, col: int) -> None:
        self.selected = (row, col)
        self.view.set_selected(self.selected)
        self._update_sel_label()

    # --- edits -------------------------------------------------------
    def _snapshot(self) -> None:
        st = self.ctx.state
        if st is not None:
            self.undo_stack.append(copy.deepcopy(st.keymap))
            del self.undo_stack[:-100]
            self.redo_stack.clear()

    def _assign(self, code: int) -> None:
        if self.selected is None or self.ctx.state is None:
            return
        r, c = self.selected
        layer = self.layer
        if self.ctx.state.keymap[layer][r][c] == code:
            return
        self._snapshot()
        self.ctx.run_on_board(lambda conn: mirror.set_key(conn, layer, r, c, code), changed="keymap")
        self._advance_selection()

    def _advance_selection(self) -> None:
        """Move to the next key to the right, like typing."""
        if self.selected is None or self.ctx.defn is None:
            return
        keys = sorted(self.ctx.defn.keys_for_options(self.ctx.state.layout_options), key=lambda k: (round(k.y, 1), k.x))
        order = [(k.row, k.col) for k in keys]
        if self.selected in order:
            i = order.index(self.selected)
            if i + 1 < len(order):
                self.selected = order[i + 1]

    def _apply_keymap(self, desired) -> None:
        self.ctx.run_on_board(lambda conn: mirror.apply_keymap(conn, desired), changed="keymap")

    def undo(self) -> None:
        st = self.ctx.state
        if st is None or not self.undo_stack:
            return
        self.redo_stack.append(copy.deepcopy(st.keymap))
        self._apply_keymap(self.undo_stack.pop())

    def redo(self) -> None:
        st = self.ctx.state
        if st is None or not self.redo_stack:
            return
        self.undo_stack.append(copy.deepcopy(st.keymap))
        self._apply_keymap(self.redo_stack.pop())

    def copy_layer(self) -> None:
        if self.ctx.state is not None:
            self.clipboard = copy.deepcopy(self.ctx.state.keymap[self.layer])
            self.ctx.message.emit(f"Copied {self.tabs.tabText(self.layer)}")

    def paste_layer(self) -> None:
        st = self.ctx.state
        if st is None or self.clipboard is None:
            return
        self._snapshot()
        desired = copy.deepcopy(st.keymap)
        desired[self.layer] = copy.deepcopy(self.clipboard)
        self._apply_keymap(desired)

    def swap_layers(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        names = layer_names(self.ctx)
        other, ok = QInputDialog.getItem(self, "Swap layers", f"Swap {names[self.layer]} with:", names, 0, False)
        if not ok:
            return
        j = names.index(other)
        if j == self.layer:
            return
        self._snapshot()
        desired = copy.deepcopy(st.keymap)
        desired[self.layer], desired[j] = desired[j], desired[self.layer]
        self._apply_keymap(desired)

    def fill_transparent(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        if not confirm(self, "Fill layer", f"Set every key on {self.tabs.tabText(self.layer)} to transparent?"):
            return
        self._snapshot()
        desired = copy.deepcopy(st.keymap)
        trns = self.ctx.table.by_name.get("KC_TRANSPARENT", 1)
        desired[self.layer] = [[trns] * st.cols for _ in range(st.rows)]
        self._apply_keymap(desired)

    def reset_keymap(self) -> None:
        if self.ctx.state is None or self.ctx.defn is None:
            return
        if not confirm(self, "Reset keymap", f"Reset every layer of {self.ctx.defn.name} to the firmware's default keymap? "
                       "A backup is taken first.", "Reset"):
            return
        self.ctx.backup("before keymap reset")

        def job(conn):
            conn.via.reset_keymap()
            from ...device.via import Geometry

            st = conn.state
            st.keymap = conn.via.read_keymap(Geometry(st.layers, st.rows, st.cols))

        self.ctx.run_on_board(job, changed="keymap")

    # --- press to select ----------------------------------------------
    def _poll_matrix(self) -> None:
        st = self.ctx.state
        if st is None or self._poll_busy or not self.press_select.isChecked():
            return
        self._poll_busy = True

        def job(conn):
            return conn.via.matrix_state(st.rows, st.cols)

        def done(matrix):
            self._poll_busy = False
            pressed = {(r, c) for r, row in enumerate(matrix) for c, v in enumerate(row) if v}
            new = pressed - self._last_pressed
            self._last_pressed = pressed
            if new:
                self._key_clicked(*sorted(new)[0])

        def failed(exc):
            self._poll_busy = False
            if isinstance(exc, Unsupported):
                self.press_select.setChecked(False)
                self.press_select.setEnabled(False)

        self.ctx.run_on_board(job, done, failed)


class KnobPage(Page):
    title = "Knob"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Knob", "What turning each knob does on every layer. The knob press is a normal key on the Keymap page."))
        self.grid = QGridLayout()
        lay.addLayout(self.grid)
        lay.addStretch()

    def available(self) -> bool:
        return self.ctx.state is not None and self.ctx.state.encoders > 0

    def on_board(self) -> None:
        self.refresh()

    def on_state(self, kind: str) -> None:
        if kind in ("encoders", "all"):
            self.refresh()

    def refresh(self) -> None:
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        st = self.ctx.state
        if st is None:
            return
        names = layer_names(self.ctx)
        self.grid.addWidget(QLabel("<b>Layer</b>"), 0, 0)
        col = 1
        for e in range(st.encoders):
            self.grid.addWidget(QLabel(f"<b>Knob {e + 1}: counter-clockwise</b>"), 0, col)
            self.grid.addWidget(QLabel(f"<b>Knob {e + 1}: clockwise</b>"), 0, col + 1)
            col += 2
        t = self.ctx.table
        for layer in range(st.layers):
            self.grid.addWidget(QLabel(names[layer]), layer + 1, 0)
            col = 1
            for e in range(st.encoders):
                for cw in (False, True):
                    code = st.encoder_map[layer][e][1 if cw else 0]
                    b = QPushButton(" ".join(t.legend(code)))
                    b.setToolTip(t.describe(code))
                    b.clicked.connect(lambda _=False, la=layer, en=e, c=cw: self._edit(la, en, c))
                    self.grid.addWidget(b, layer + 1, col)
                    col += 1

    def _edit(self, layer: int, enc: int, clockwise: bool) -> None:
        code = KeycodeDialog.ask(self.ctx, self, "Knob action")
        if code is None:
            return
        self.ctx.run_on_board(lambda conn: mirror.set_encoder(conn, layer, enc, clockwise, code), changed="encoders")
