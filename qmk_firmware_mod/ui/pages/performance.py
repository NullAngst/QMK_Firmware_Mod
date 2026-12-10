# SPDX-License-Identifier: GPL-3.0-only
"""Polling rate, debounce, NKRO and Snap Click."""

from __future__ import annotations

import copy

from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
)

from ...device import keychron as kcm
from ...device import mirror
from ...device.keychron import SnapPair
from ..widgets import page_title
from .base import KeycodeDialog, Page


class PerformancePage(Page):
    title = "Performance"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Performance", "Polling rate, debounce, rollover and Snap Click. Each change is saved when applied."))
        self.rate_box = QGroupBox("Polling rate")
        rl = QFormLayout(self.rate_box)
        self.rate = QComboBox()
        self.rate.currentIndexChanged.connect(self._rate_changed)
        rl.addRow("Rate", self.rate)
        note = QLabel("8000 Hz needs a direct USB port on the computer (no hub) and costs some CPU time.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        rl.addRow(note)
        lay.addWidget(self.rate_box)

        self.deb_box = QGroupBox("Debounce")
        dl = QFormLayout(self.deb_box)
        self.deb_algo = QComboBox()
        for name, _desc in kcm.DEBOUNCE_ALGORITHMS:
            self.deb_algo.addItem(name)
        self.deb_algo.currentIndexChanged.connect(self._deb_desc)
        self.deb_desc = QLabel("")
        self.deb_desc.setObjectName("muted")
        self.deb_desc.setWordWrap(True)
        self.deb_time = QSpinBox()
        self.deb_time.setRange(0, 255)
        self.deb_time.setSuffix(" ms")
        apply_deb = QPushButton("Apply")
        apply_deb.clicked.connect(self._apply_debounce)
        dl.addRow("Algorithm", self.deb_algo)
        dl.addRow("", self.deb_desc)
        dl.addRow("Time", self.deb_time)
        dl.addRow("", apply_deb)
        lay.addWidget(self.deb_box)

        self.nkro_box = QGroupBox("N-key rollover")
        nl = QHBoxLayout(self.nkro_box)
        self.nkro_label = QLabel("")
        self.nkro_btn = QPushButton("Toggle")
        self.nkro_btn.clicked.connect(self._toggle_nkro)
        nl.addWidget(self.nkro_label)
        nl.addStretch()
        nl.addWidget(self.nkro_btn)
        lay.addWidget(self.nkro_box)

        self.snap_box = QGroupBox("Snap Click")
        sl = QVBoxLayout(self.snap_box)
        help_text = QLabel(
            "Pairs of keys that interact while both are held, for movement in games. "
            "Off disables a pair. Regular: both keys act on their own. Last input: the newest press wins. "
            "First key / Second key: that key wins while both are held. Neutral: holding both sends neither."
        )
        help_text.setObjectName("muted")
        help_text.setWordWrap(True)
        sl.addWidget(help_text)
        self.snap = QTableWidget(0, 3)
        self.snap.setHorizontalHeaderLabels(["Mode", "Key 1", "Key 2"])
        self.snap.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        sl.addWidget(self.snap)
        snap_row = QHBoxLayout()
        snap_row.addStretch()
        snap_apply = QPushButton("Save pairs")
        snap_apply.clicked.connect(self._save_snap)
        snap_row.addWidget(snap_apply)
        sl.addLayout(snap_row)
        lay.addWidget(self.snap_box, 1)
        self._loading = False

    def available(self) -> bool:
        st = self.ctx.state
        if st is None or st.keychron_info is None:
            return False
        kc = st.keychron
        return any(x is not None for x in (kc.report_rate, kc.debounce, kc.nkro, kc.snap_pairs))

    def on_board(self) -> None:
        self.refresh()

    def on_state(self, kind: str) -> None:
        if kind in ("keychron", "all"):
            self.refresh()

    def refresh(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        kc = st.keychron
        self._loading = True
        self.rate_box.setVisible(kc.report_rate is not None)
        if kc.report_rate is not None:
            self.rate.clear()
            for div, hz in enumerate(kcm.REPORT_RATES_HZ):
                if kc.report_mask & (1 << div):
                    self.rate.addItem(f"{hz} Hz", div)
            self.rate.setCurrentIndex(max(0, self.rate.findData(kc.report_rate)))
        self.deb_box.setVisible(kc.debounce is not None)
        if kc.debounce is not None:
            self.deb_algo.setCurrentIndex(min(kc.debounce[0], len(kcm.DEBOUNCE_ALGORITHMS) - 1))
            self.deb_time.setValue(kc.debounce[1])
            self._deb_desc()
        self.nkro_box.setVisible(kc.nkro is not None)
        if kc.nkro is not None:
            state = "on" if kc.nkro["enabled"] else "off"
            extra = " (adaptive: chosen automatically by the firmware)" if kc.nkro["adaptive"] else ""
            self.nkro_label.setText(f"NKRO is {state}{extra}.")
            self.nkro_btn.setVisible(kc.nkro["switchable"] and not kc.nkro["adaptive"])
        self.snap_box.setVisible(kc.snap_pairs is not None)
        if kc.snap_pairs is not None:
            self._fill_snap(kc.snap_pairs)
        self._loading = False

    def _deb_desc(self) -> None:
        i = self.deb_algo.currentIndex()
        if 0 <= i < len(kcm.DEBOUNCE_ALGORITHMS):
            self.deb_desc.setText(kcm.DEBOUNCE_ALGORITHMS[i][1])

    def _rate_changed(self, _i: int) -> None:
        if self._loading or self.ctx.state is None:
            return
        div = self.rate.currentData()
        if div is None:
            return
        desired = copy.deepcopy(self.ctx.state)
        desired.keychron.report_rate = div
        self.ctx.run_on_board(lambda conn: mirror.apply_keychron(conn, desired), changed="keychron")

    def _apply_debounce(self) -> None:
        if self.ctx.state is None:
            return
        desired = copy.deepcopy(self.ctx.state)
        desired.keychron.debounce = (self.deb_algo.currentIndex(), self.deb_time.value())
        self.ctx.run_on_board(lambda conn: mirror.apply_keychron(conn, desired), changed="keychron")

    def _toggle_nkro(self) -> None:
        st = self.ctx.state
        if st is None or st.keychron.nkro is None:
            return
        desired = copy.deepcopy(st)
        desired.keychron.nkro["enabled"] = not st.keychron.nkro["enabled"]
        self.ctx.run_on_board(lambda conn: mirror.apply_keychron(conn, desired), changed="keychron")

    def _fill_snap(self, pairs: list[SnapPair]) -> None:
        self.snap.setRowCount(len(pairs))
        for i, p in enumerate(pairs):
            mode = QComboBox()
            for name, _d in kcm.SNAP_CLICK_TYPES:
                mode.addItem(name)
            mode.setCurrentIndex(min(p.mode, len(kcm.SNAP_CLICK_TYPES) - 1))
            self.snap.setCellWidget(i, 0, mode)
            for col, code in ((1, p.key1), (2, p.key2)):
                b = QPushButton(" ".join(self.ctx.table.legend(code)) if code else "(none)")
                b.setProperty("code", code)
                b.clicked.connect(lambda _=False, btn=b: self._pick(btn))
                self.snap.setCellWidget(i, col, b)

    def _pick(self, button: QPushButton) -> None:
        code = KeycodeDialog.ask(self.ctx, self, "Snap Click key")
        if code is None:
            return
        if code > 0xFF:
            self.ctx.error.emit("Snap Click pairs take basic keys only.")
            return
        button.setProperty("code", code)
        button.setText(" ".join(self.ctx.table.legend(code)))

    def _save_snap(self) -> None:
        st = self.ctx.state
        if st is None or st.keychron.snap_pairs is None:
            return
        pairs = []
        for i in range(self.snap.rowCount()):
            pairs.append(
                SnapPair(
                    self.snap.cellWidget(i, 0).currentIndex(),
                    int(self.snap.cellWidget(i, 1).property("code") or 0),
                    int(self.snap.cellWidget(i, 2).property("code") or 0),
                )
            )
        desired = copy.deepcopy(st)
        desired.keychron.snap_pairs = pairs
        self.ctx.run_on_board(lambda conn: mirror.apply_keychron(conn, desired), changed="keychron")
