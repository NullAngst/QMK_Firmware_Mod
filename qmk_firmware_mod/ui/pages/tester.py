# SPDX-License-Identifier: GPL-3.0-only
"""Key tester: lights keys as they are pressed, counts presses, flags stuck keys."""

from __future__ import annotations

import time

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ...device.session import Unsupported
from ..keyboard_view import KeyboardView
from ..widgets import page_title
from .base import Page

STUCK_SECONDS = 10.0


class KeyTesterPage(Page):
    title = "Key tester"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.counts: dict[tuple[int, int], int] = {}
        self.down_since: dict[tuple[int, int], float] = {}
        self.pressed: set[tuple[int, int]] = set()
        self._busy = False
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Key tester", "Press keys to check switches. Reads the switch matrix directly, so layers and remaps do not matter."))
        self.view = KeyboardView()
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.status = QLabel("")
        row.addWidget(self.status)
        row.addStretch()
        reset = QPushButton("Reset counters")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)

    def on_board(self) -> None:
        st, defn = self.ctx.state, self.ctx.defn
        if st is None or defn is None:
            return
        self.view.set_keys(defn.keys_for_options(st.layout_options))
        self._reset()

    def on_shown(self) -> None:
        if self.ctx.state is not None:
            hz = max(5, min(120, self.ctx.settings.tester_hz))
            self.timer.start(int(1000 / hz))

    def on_hidden(self) -> None:
        self.timer.stop()

    def on_lost(self) -> None:
        self.timer.stop()

    def _reset(self) -> None:
        self.counts.clear()
        self.down_since.clear()
        self.view.set_badges({})
        self.view.set_legends({})
        self.status.setText("")

    def _poll(self) -> None:
        st = self.ctx.state
        if st is None or self._busy:
            return
        self._busy = True

        def done(matrix):
            self._busy = False
            now = time.monotonic()
            pressed = {(r, c) for r, row in enumerate(matrix) for c, v in enumerate(row) if v}
            for pos in pressed - self.pressed:
                self.counts[pos] = self.counts.get(pos, 0) + 1
                self.down_since[pos] = now
            for pos in self.pressed - pressed:
                self.down_since.pop(pos, None)
            self.pressed = pressed
            self.view.set_pressed(pressed)
            self.view.set_badges({p: str(n) for p, n in self.counts.items()})
            stuck = [p for p, t in self.down_since.items() if now - t > STUCK_SECONDS]
            if stuck:
                names = ", ".join(f"{r},{c}" for r, c in stuck)
                self.status.setText(f"Held for over {int(STUCK_SECONDS)} s, possibly stuck: {names}")
            else:
                self.status.setText(f"{len(self.counts)} keys tested, {sum(self.counts.values())} presses")

        def failed(exc):
            self._busy = False
            if isinstance(exc, Unsupported):
                self.timer.stop()
                self.status.setText("This firmware does not report the switch matrix (VIA_INSECURE is off).")

        self.ctx.run_on_board(lambda conn: conn.via.matrix_state(st.rows, st.cols), done, failed)
