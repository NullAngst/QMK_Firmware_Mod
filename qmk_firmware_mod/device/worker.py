# SPDX-License-Identifier: GPL-3.0-only
"""The device thread. It owns the HID handle; the GUI never touches it.

The GUI submits jobs (callables taking the worker) and gets results back as Qt
signals. While idle the thread reads unsolicited reports from the board.
"""

from __future__ import annotations

import logging
import queue
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from .connection import Connection
from .hid_transport import DeviceInfo, HidTransport, TransportError

log = logging.getLogger(__name__)

_STOP = object()


class DeviceWorker(QThread):
    job_finished = pyqtSignal(int, object, object)  # job id, result, exception
    event_received = pyqtSignal(bytes)
    traffic = pyqtSignal(str, bytes)
    lost = pyqtSignal(str)

    def __init__(self, transport_factory: Callable[[DeviceInfo], Any] | None = None, parent=None):
        super().__init__(parent)
        self._queue: queue.Queue = queue.Queue()
        self._next_id = 1
        self.conn: Connection | None = None
        self.transport_factory = transport_factory or HidTransport
        self.debug_traffic = False

    # --- GUI side -----------------------------------------------------
    def submit(self, fn: Callable[[DeviceWorker], Any]) -> int:
        job_id = self._next_id
        self._next_id += 1
        self._queue.put((job_id, fn))
        return job_id

    def stop(self) -> None:
        self._queue.put(_STOP)
        self.wait(3000)

    # --- device thread ------------------------------------------------
    def open(self, info: DeviceInfo) -> Connection:
        self.close()
        transport = self.transport_factory(info)
        self.conn = Connection(
            info,
            transport,
            on_event=lambda r: self.event_received.emit(bytes(r)),
            on_traffic=self._traffic,
        )
        return self.conn

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def _traffic(self, direction: str, data: bytes) -> None:
        if self.debug_traffic:
            self.traffic.emit(direction, bytes(data))

    def run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.03)
            except queue.Empty:
                if self.conn is not None:
                    try:
                        self.conn.session.poll_events(5)
                    except TransportError as exc:
                        self._lose(str(exc))
                continue
            if item is _STOP:
                self.close()
                return
            job_id, fn = item
            try:
                result = fn(self)
            except TransportError as exc:
                if self.conn is not None:
                    self._lose(str(exc))
                self.job_finished.emit(job_id, None, exc)
            except Exception as exc:  # noqa: BLE001 - reported to the GUI
                log.exception("device job failed")
                self.job_finished.emit(job_id, None, exc)
            else:
                self.job_finished.emit(job_id, result, None)

    def _lose(self, reason: str) -> None:
        self.close()
        # Drop queued jobs aimed at the old device.
        try:
            while True:
                item = self._queue.get_nowait()
                if item is _STOP:
                    self._queue.put(_STOP)
                    break
                job_id, _fn = item
                self.job_finished.emit(job_id, None, TransportError("device disconnected"))
        except queue.Empty:
            pass
        self.lost.emit(reason)
