# SPDX-License-Identifier: GPL-3.0-only
"""Request/reply matching on one raw HID transport.

Only one request is in flight at a time. Keychron firmware also sends reports
nobody asked for (layer changes, polling rate changes, factory reset), so any
report that does not answer the pending request is handed to the event
callback instead.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from .hid_transport import REPORT_SIZE, Transport, TransportError

log = logging.getLogger(__name__)

UNHANDLED = 0xFF
# Commands whose reply must also match the sub-command in byte 1.
_SUBCOMMAND_GROUPS = {0xA7, 0xA8}
# Keychron commands the app never sends.
DENY_LIST = frozenset({0xA9, 0xAA, 0xAB})
# Commands that make the firmware write to its persistent storage.
_STORAGE_COMMANDS = frozenset({0x05, 0x06, 0x09, 0x0A, 0x0F, 0x10, 0x13, 0x15})
_STORAGE_SUBCOMMANDS = {
    0xA7: frozenset({0x04, 0x06, 0x0A, 0x0E, 0x13}),
    0xA8: frozenset({0x02}),
}


def writes_storage(msg: bytes) -> bool:
    if msg[0] in _STORAGE_COMMANDS:
        return True
    subs = _STORAGE_SUBCOMMANDS.get(msg[0])
    return bool(subs and msg[1] in subs)


class DeviceTimeout(TransportError):
    """No matching reply arrived."""


class Unsupported(Exception):
    """The firmware answered 0xFF: it does not implement this command."""

    def __init__(self, command: int, sub: int | None = None):
        self.command = command
        self.sub = sub
        text = f"command 0x{command:02X}"
        if sub is not None:
            text += f" sub 0x{sub:02X}"
        super().__init__(f"{text} not supported by this firmware")


class Denied(Exception):
    """The app refuses to send this command."""


def pad(data: bytes | bytearray | list[int]) -> bytes:
    raw = bytes(data)
    if len(raw) > REPORT_SIZE:
        raise ValueError("report longer than 32 bytes")
    return raw + bytes(REPORT_SIZE - len(raw))


class Session:
    def __init__(
        self,
        transport: Transport,
        on_event: Callable[[bytes], None] | None = None,
        timeout_ms: int = 500,
        retries: int = 1,
        on_traffic: Callable[[str, bytes], None] | None = None,
    ):
        self.transport = transport
        self.on_event = on_event
        self.timeout_ms = timeout_ms
        self.retries = retries
        self.on_traffic = on_traffic
        self.storage_writes = 0

    def _emit_event(self, report: bytes) -> None:
        if self.on_event is not None:
            try:
                self.on_event(report)
            except Exception:  # noqa: BLE001 - never let a UI callback kill I/O
                log.exception("event handler failed")

    def _matches(self, request: bytes, reply: bytes) -> bool:
        cmd = request[0]
        if reply[0] != cmd:
            return False
        if cmd in _SUBCOMMAND_GROUPS:
            return reply[1] == request[1]
        return True

    def request(self, data: bytes | bytearray | list[int]) -> bytes:
        msg = pad(data)
        cmd = msg[0]
        if cmd in DENY_LIST:
            raise Denied(f"command 0x{cmd:02X} is on the deny list")
        sub = msg[1] if cmd in _SUBCOMMAND_GROUPS else None
        last_exc: Exception | None = None
        for _attempt in range(self.retries + 1):
            if self.on_traffic:
                self.on_traffic("out", msg)
            self.transport.write(msg)
            deadline = time.monotonic() + self.timeout_ms / 1000.0
            while True:
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    break
                reply = self.transport.read(remaining)
                if reply is None:
                    continue
                if self.on_traffic:
                    self.on_traffic("in", reply)
                if reply[0] == UNHANDLED:
                    raise Unsupported(cmd, sub)
                if self._matches(msg, reply):
                    if writes_storage(msg):
                        self.storage_writes += 1
                    return reply
                self._emit_event(reply)
            last_exc = DeviceTimeout(f"no reply to 0x{cmd:02X}")
        assert last_exc is not None
        raise last_exc

    def poll_events(self, timeout_ms: int) -> None:
        """Read and dispatch unsolicited reports while idle."""
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                return
            report = self.transport.read(remaining)
            if report is None:
                return
            if self.on_traffic:
                self.on_traffic("in", report)
            self._emit_event(report)
