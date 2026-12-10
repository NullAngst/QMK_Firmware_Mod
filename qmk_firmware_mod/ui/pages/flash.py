# SPDX-License-Identifier: GPL-3.0-only
"""Guided flashing with backup and restore."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from ... import backups
from ...device import hid_transport, mirror
from ...firmware import flash, stock
from ...model import profile
from ..widgets import confirm, page_title
from .base import Page


class FlashThread(QThread):
    stage = pyqtSignal(str)
    line = pyqtSignal(str)
    progress = pyqtSignal(int)
    done = pyqtSignal(bool, str)

    def __init__(self, bootloader: str, firmware: Path, processor: str):
        super().__init__()
        self.bootloader, self.firmware, self.processor = bootloader, firmware, processor
        self.cancelled = False

    def run(self) -> None:
        self.stage.emit("waiting")
        if not flash.wait_for_bootloader(self.bootloader, lambda: self.cancelled):
            self.done.emit(False, "Cancelled.")
            return
        self.stage.emit("flashing")
        try:
            flash.flash(self.bootloader, self.firmware, self.processor, self.line.emit, self.progress.emit)
        except flash.FlashError as exc:
            self.done.emit(False, str(exc))
            return
        self.done.emit(True, "Firmware written.")


class FlashPage(Page):
    title = "Flash"
    needs_board = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.thread: FlashThread | None = None
        self.user_file: Path | None = None
        self.custom_build: Path | None = None
        self.backup_profile: dict | None = None
        self.expect: tuple[int, int] | None = None
        self.stock_items = stock.load_manifest()
        lay = QVBoxLayout(self)
        lay.addWidget(page_title("Flash", "Write new firmware to the keyboard. Your live setup is backed up first and restored after."))
        form = QFormLayout()
        self.src_stock = QRadioButton("Stock firmware")
        self.src_custom = QRadioButton("My last build")
        self.src_file = QRadioButton("A file")
        grp = QButtonGroup(self)
        for b in (self.src_stock, self.src_custom, self.src_file):
            grp.addButton(b)
        self.src_stock.setChecked(True)
        src_row = QHBoxLayout()
        for b in (self.src_stock, self.src_custom, self.src_file):
            src_row.addWidget(b)
        src_row.addStretch()
        form.addRow("Firmware", src_row)
        self.stock_combo = QComboBox()
        self.stock_combo.currentIndexChanged.connect(self._update)
        self.show_all = QCheckBox("Show every board")
        self.show_all.toggled.connect(self._fill_stock)
        srow = QHBoxLayout()
        srow.addWidget(self.stock_combo, 1)
        srow.addWidget(self.show_all)
        form.addRow("Stock", srow)
        frow = QHBoxLayout()
        self.file_label = QLabel("(none)")
        pick = QPushButton("Choose file")
        pick.clicked.connect(self._choose_file)
        frow.addWidget(self.file_label, 1)
        frow.addWidget(pick)
        form.addRow("File", frow)
        self.bootloader = QComboBox()
        for key, bl in flash.BOOTLOADERS.items():
            self.bootloader.addItem(f"{bl.name} ({key})", key)
        form.addRow("Bootloader", self.bootloader)
        self.backup_check = QCheckBox("Back up my configuration first and restore it afterwards")
        self.backup_check.setChecked(True)
        form.addRow("", self.backup_check)
        lay.addLayout(form)
        self.instructions = QLabel("")
        self.instructions.setWordWrap(True)
        lay.addWidget(self.instructions)
        row = QHBoxLayout()
        self.boot_helper = QPushButton("Put QK_BOOT on Fn + Esc for me")
        self.boot_helper.clicked.connect(self._boot_helper)
        row.addWidget(self.boot_helper)
        row.addStretch()
        self.start_btn = QPushButton("Flash")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self.start)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        row.addWidget(self.start_btn)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self.status = QLabel("")
        self.status.setObjectName("warning")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        lay.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        lay.addWidget(self.log, 1)
        self.reconnect_timer = QTimer(self)
        self.reconnect_timer.setInterval(500)
        self.reconnect_timer.timeout.connect(self._try_reconnect)
        self._reconnect_ticks = 0
        for b in (self.src_stock, self.src_custom, self.src_file):
            b.toggled.connect(self._update)
        self._fill_stock()

    # --- choices -----------------------------------------------------------
    def set_custom_build(self, path: Path) -> None:
        self.custom_build = path
        self.src_custom.setChecked(True)
        self._update()

    def _fill_stock(self) -> None:
        self.stock_combo.blockSignals(True)
        self.stock_combo.clear()
        items = self.stock_items
        if not self.show_all.isChecked():
            if self.ctx.state is not None:
                items = stock.for_board(self.ctx.state.vid, self.ctx.state.pid, items)
            else:
                waiting = {bl for bl, _v, _p in flash.detect_bootloader_devices()}
                if waiting:
                    items = [s for s in items if s.bootloader in waiting]
        for s in items:
            self.stock_combo.addItem(f"{s.target}:{s.keymap}   ({s.vid_pid}, {s.bootloader})", s)
        self.stock_combo.blockSignals(False)
        if not self.stock_items:
            self.stock_combo.addItem("(no stock firmware in this build)", None)
        self._update()

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Firmware file", str(Path.home()), "Firmware (*.bin *.hex *.uf2)")
        if path:
            self.user_file = Path(path)
            self.file_label.setText(path)
            self.src_file.setChecked(True)
            self._update()

    def _selection(self) -> tuple[Path | None, str, str, str]:
        """(file, bootloader, processor, target)"""
        defn = self.ctx.defn
        if self.src_stock.isChecked():
            s = self.stock_combo.currentData()
            if s is None:
                return None, "", "", ""
            return s.file, s.bootloader, s.processor, s.target
        if self.src_custom.isChecked():
            return (self.custom_build, defn.bootloader if defn else "", defn.processor if defn else "",
                    defn.target if defn else "")
        return self.user_file, self.bootloader.currentData(), defn.processor if defn else "", ""

    def _update(self) -> None:
        f, bl, _proc, target = self._selection()
        if bl:
            pos = self.bootloader.findData(bl)
            if pos >= 0:
                self.bootloader.setCurrentIndex(pos)
        self.bootloader.setEnabled(self.src_file.isChecked())
        self.instructions.setText("How to enter the bootloader: " + flash.enter_instructions(
            target or (self.ctx.defn.target if self.ctx.defn else "")))
        self.start_btn.setEnabled(f is not None and self.thread is None)
        self.boot_helper.setEnabled(self.ctx.state is not None)
        self.backup_check.setEnabled(self.ctx.state is not None)

    def on_board(self) -> None:
        self._fill_stock()

    def on_lost(self) -> None:
        self._update()

    # --- QK_BOOT helper --------------------------------------------------------
    def _boot_helper(self) -> None:
        st = self.ctx.state
        if st is None:
            return
        esc = self.ctx.table.by_name.get("KC_ESCAPE", 0x29)
        boot = self.ctx.table.by_name.get("QK_BOOTLOADER", 0x7C00)
        base = st.keychron.layer.default_layer if st.keychron.layer else 0
        fn = base + 1 if base + 1 < st.layers else base
        pos = next(((r, c) for r in range(st.rows) for c in range(st.cols) if st.keymap[base][r][c] == esc), None)
        if pos is None:
            QMessageBox.information(self, "No Esc key", "Could not find Esc on the base layer. Set QK_BOOT from the Keymap page.")
            return
        if not confirm(self, "Map QK_BOOT", f"Set Fn layer {fn}, key {pos[0]},{pos[1]} to QK_BOOT? "
                       "Pressing Fn + Esc will then restart the keyboard into its bootloader."):
            return
        self.ctx.run_on_board(lambda conn: mirror.set_key(conn, fn, pos[0], pos[1], boot), changed="keymap")

    # --- flow ------------------------------------------------------------------
    def start(self) -> None:
        f, bl, proc, _target = self._selection()
        if f is None or not bl:
            return
        st = self.ctx.state
        if self.src_file.isChecked() and not confirm(
            self, "Unchecked file",
            "The app cannot tell which board this file is for. Flashing firmware for a different board can leave "
            "the keyboard unusable until it is flashed again. Continue?", "Flash anyway"):
            return
        if self.src_stock.isChecked() and st is not None:
            s = self.stock_combo.currentData()
            if (s.vid, s.pid) != (st.vid, st.pid) and not confirm(
                self, "Different board", f"This firmware is for {s.vid_pid}, the connected keyboard is "
                f"{st.vid:04X}:{st.pid:04X}. Flash anyway?", "Flash anyway"):
                return
        self.backup_profile = None
        self.expect = None
        if st is not None:
            self.expect = (st.vid, st.pid)
            if self.backup_check.isChecked():
                try:
                    backups.save(st, "before flash", self.ctx.settings.backups_kept)
                    self.backup_profile = profile.to_profile(st)
                except OSError as exc:
                    if not confirm(self, "Backup failed", f"Could not save a backup: {exc}. Flash without one?",
                                   "Flash without backup"):
                        return
            self.ctx.disconnect_board()
        elif self.src_stock.isChecked():
            s = self.stock_combo.currentData()
            self.expect = (s.vid, s.pid)
        self.log.clear()
        self.progress.setValue(0)
        self.thread = FlashThread(bl, f, proc)
        self.thread.stage.connect(self._stage)
        self.thread.line.connect(self.log.appendPlainText)
        self.thread.progress.connect(self.progress.setValue)
        self.thread.done.connect(self._done)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.thread.start()

    def _stage(self, stage: str) -> None:
        if stage == "waiting":
            self.status.setText("Waiting for the keyboard's bootloader. " + self.instructions.text())
        else:
            self.status.setText("Flashing. DO NOT UNPLUG THE KEYBOARD.")
            self.cancel_btn.setEnabled(False)

    def _cancel(self) -> None:
        if self.thread is not None:
            self.thread.cancelled = True

    def _done(self, ok: bool, text: str) -> None:
        self.thread = None
        self.cancel_btn.setEnabled(False)
        self._update()
        if not ok:
            self.status.setText(f"Flash did not finish: {text}")
            return
        self.status.setText("Firmware written. Waiting for the keyboard to come back...")
        self._reconnect_ticks = 0
        if self.expect is not None:
            self.reconnect_timer.start()

    def _try_reconnect(self) -> None:
        self._reconnect_ticks += 1
        if self._reconnect_ticks > 60:
            self.reconnect_timer.stop()
            self.status.setText("Flashed. The keyboard did not come back as a QMK raw HID device within 30 seconds; replug it.")
            return
        try:
            boards = hid_transport.enumerate_raw_hid()
        except hid_transport.TransportError:
            return
        for info in boards:
            if (info.vid, info.pid) == self.expect:
                self.reconnect_timer.stop()
                self.ctx.board_loaded.connect(self._after_reconnect)
                self.ctx.connect_board(info)
                return

    def _after_reconnect(self) -> None:
        self.ctx.board_loaded.disconnect(self._after_reconnect)
        st = self.ctx.state
        if st is None:
            return
        fw = st.keychron_info.firmware if st.keychron_info else ""
        self.status.setText(f"Keyboard is back{': ' + fw if fw else ''}.")
        if self.backup_profile is None:
            return
        try:
            desired = profile.apply_profile(self.backup_profile, st)
        except profile.ProfileError as exc:
            self.status.setText(f"Keyboard is back. The backup could not be restored automatically: {exc}")
            return
        if desired.keymap == st.keymap and desired.macro_buffer == st.macro_buffer:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Restore configuration")
        box.setText("The keyboard's configuration was reset by the flash. Restore your backup now?")
        yes = box.addButton("Restore", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Keep new defaults", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        if box.clickedButton() is yes:
            self.ctx.run_on_board(lambda conn: mirror.apply_state(conn, desired), changed="all",
                                  done=lambda n: self.ctx.message.emit(f"Restored backup ({n} writes)"))
