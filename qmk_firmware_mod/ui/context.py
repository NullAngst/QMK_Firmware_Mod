# SPDX-License-Identifier: GPL-3.0-only
"""Shared state for the GUI: the device worker, the connected board, tables."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from .. import backups, paths
from ..device import hid_transport
from ..device.connection import lighting_controls
from ..device.hid_transport import DeviceInfo
from ..device.keychron import parse_event
from ..device.worker import DeviceWorker
from ..firmware import generator, workspace
from ..model.definitions import Definition, DefinitionLibrary, fallback
from ..model.keycodes import KeycodeTable, load_table
from ..model.state import BoardState
from ..settings import Settings

log = logging.getLogger(__name__)


class AppContext(QObject):
    board_loaded = pyqtSignal()  # a board is connected and read
    board_lost = pyqtSignal(str)
    state_changed = pyqtSignal(str)  # what changed: keymap, lighting, macros, keychron, all
    layer_event = pyqtSignal(int, int)  # default layer, active layer
    report_rate_event = pyqtSignal(int)
    factory_reset_event = pyqtSignal()
    busy_changed = pyqtSignal(bool)
    message = pyqtSignal(str)  # status bar text
    error = pyqtSignal(str)
    writes_changed = pyqtSignal(int)
    traffic = pyqtSignal(str, bytes)
    permission_problem = pyqtSignal(object)  # DeviceInfo

    def __init__(self, settings: Settings, worker: DeviceWorker | None = None):
        super().__init__()
        self.settings = settings
        self.table: KeycodeTable = load_table(paths.definitions_dir(), paths.qmk_tree())
        self.library = DefinitionLibrary(paths.definitions_dir(), paths.user_definitions_dir())
        self.worker = worker or DeviceWorker()
        self.worker.job_finished.connect(self._job_finished)
        self.worker.event_received.connect(self._event)
        self.worker.lost.connect(self._lost)
        self.worker.traffic.connect(self.traffic.emit)
        self._callbacks: dict[int, tuple[Callable | None, Callable | None]] = {}
        self.info: DeviceInfo | None = None
        self.defn: Definition | None = None
        self.state: BoardState | None = None
        self.pending = 0
        if not self.worker.isRunning():
            self.worker.start()

    # --- jobs ---------------------------------------------------------
    def run(
        self,
        fn: Callable[[DeviceWorker], Any],
        done: Callable[[Any], None] | None = None,
        failed: Callable[[Exception], None] | None = None,
    ) -> int:
        job_id = self.worker.submit(fn)
        self._callbacks[job_id] = (done, failed)
        self.pending += 1
        if self.pending == 1:
            self.busy_changed.emit(True)
        return job_id

    def run_on_board(self, fn: Callable[[Any], Any], done=None, failed=None, changed: str | None = None) -> int:
        """Run fn(conn) on the device thread, then emit state_changed(changed)."""

        def job(worker: DeviceWorker):
            if worker.conn is None:
                raise hid_transport.TransportError("no keyboard connected")
            return fn(worker.conn)

        def ok(result):
            if self.worker.conn is not None:
                self.writes_changed.emit(self.worker.conn.session.storage_writes)
            if changed:
                self.state_changed.emit(changed)
            if done:
                done(result)

        return self.run(job, ok, failed)

    def _job_finished(self, job_id: int, result: Any, exc: Exception | None) -> None:
        done, failed = self._callbacks.pop(job_id, (None, None))
        self.pending = max(0, self.pending - 1)
        if self.pending == 0:
            self.busy_changed.emit(False)
        if exc is not None:
            if failed:
                failed(exc)
            else:
                self.error.emit(str(exc))
            return
        if done:
            done(result)

    # --- events -------------------------------------------------------
    def _event(self, report: bytes) -> None:
        ev = parse_event(report)
        if ev is None:
            return
        if ev.kind == "layer":
            if self.state is not None and self.state.keychron.layer is not None:
                self.state.keychron.layer.default_layer = ev.data["default_layer"]
                self.state.keychron.layer.active_layer = ev.data["active_layer"]
            self.layer_event.emit(ev.data["default_layer"], ev.data["active_layer"])
        elif ev.kind == "report_rate":
            if self.state is not None:
                self.state.keychron.report_rate = ev.data["divider"]
            self.report_rate_event.emit(ev.data["divider"])
        elif ev.kind == "factory_reset":
            self.factory_reset_event.emit()

    def _lost(self, reason: str) -> None:
        self.info = None
        self.state = None
        self.board_lost.emit(reason)

    # --- connecting -----------------------------------------------------
    def connect_board(self, info: DeviceInfo, rows_cols: tuple[int, int] | None = None) -> None:
        defn = self.library.lookup(info.vid, info.pid)
        if defn is None:
            if rows_cols is None:
                self.error.emit("no definition for this keyboard")
                return
            defn = fallback(info.vid, info.pid, info.product or "Keyboard", *rows_cols)
        self.table.set_custom_keycodes(defn.custom_keycodes)
        self._load_generated_keycode_names(defn)
        controls = lighting_controls(defn.menus)

        def job(worker: DeviceWorker):
            conn = worker.open(info)
            conn.state = conn.load(defn.rows, defn.cols, defn.encoders, defn.name)
            conn.load_lighting(conn.state, controls)
            return conn.state

        def done(state: BoardState):
            self.info, self.defn, self.state = info, defn, state
            self.settings.last_board = info.key
            self.settings.save()
            first = backups.first_backup_name(state.device_key) is None
            if first:
                backups.save(state, "first connection", self.settings.backups_kept)
            self.board_loaded.emit()
            self.message.emit(f"Connected to {defn.name}")

        def failed(exc: Exception):
            if isinstance(exc, hid_transport.PermissionDenied):
                self.permission_problem.emit(info)
            else:
                self.error.emit(f"Could not read {info.product or info.vid_pid}: {exc}")

        self.run(job, done, failed)

    def _load_generated_keycode_names(self, defn: Definition) -> None:
        if not defn.target:
            return
        folder = paths.userspace_dir() / "keyboards" / defn.target / "keymaps"
        if not folder.is_dir():
            return
        for km in folder.iterdir():
            for code, names in generator.custom_keycode_names(km).items():
                self.table.custom_names[code] = names

    def disconnect_board(self) -> None:
        def job(worker: DeviceWorker):
            worker.close()

        self.run(job)
        self.info = self.state = None

    def reload(self) -> None:
        if self.info is not None:
            self.connect_board(self.info)

    def backup(self, reason: str) -> None:
        if self.state is not None:
            backups.save(self.state, reason, self.settings.backups_kept)

    @staticmethod
    def tools_missing() -> list[str]:
        return workspace.missing_tools()
