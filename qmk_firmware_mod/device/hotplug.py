# SPDX-License-Identifier: GPL-3.0-only
"""Watch for keyboards and bootloaders being plugged in or removed."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, QSocketNotifier, QTimer, pyqtSignal

log = logging.getLogger(__name__)


class HotplugWatcher(QObject):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._monitor = None
        self._notifier = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(400)
        self._debounce.timeout.connect(self.changed.emit)
        try:
            import pyudev

            ctx = pyudev.Context()
            mon = pyudev.Monitor.from_netlink(ctx)
            mon.filter_by("hidraw")
            mon.filter_by("usb", "usb_device")
            mon.start()
            self._monitor = mon
            self._notifier = QSocketNotifier(mon.fileno(), QSocketNotifier.Type.Read, self)
            self._notifier.activated.connect(self._drain)
        except Exception:  # noqa: BLE001 - no udev (containers): poll instead
            log.info("udev monitor unavailable, polling for devices")
            self._poll = QTimer(self)
            self._poll.setInterval(2000)
            self._poll.timeout.connect(self.changed.emit)
            self._poll.start()

    def _drain(self) -> None:
        if self._monitor is None:
            return
        while True:
            dev = self._monitor.poll(timeout=0)
            if dev is None:
                break
        self._debounce.start()
