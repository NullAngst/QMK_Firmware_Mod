# SPDX-License-Identifier: GPL-3.0-only
"""Raw HID transport on Linux hidraw.

QMK's raw HID interface uses usage page 0xFF60, usage 0x61 and 32-byte reports
with no report IDs. Interfaces are found through sysfs, by looking for that
usage in each hidraw node's report descriptor. Writes are 33 bytes: a leading
0x00 report number, then the report, as the hidraw interface expects for
devices without numbered reports.

Talking to /dev/hidraw* directly keeps the app free of a hidapi dependency (the
qmk CLI's own "hid" package would otherwise shadow cython-hidapi's module).
"""

from __future__ import annotations

import errno
import logging
import os
import re
import select
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

RAW_USAGE_PAGE = 0xFF60
RAW_USAGE = 0x61
REPORT_SIZE = 32

# "Usage Page (0xFF60)" then "Usage (0x61)" in a HID report descriptor.
_DESCRIPTOR_MARKER = bytes([0x06, 0x60, 0xFF, 0x09, 0x61])
SYSFS_HIDRAW = Path("/sys/class/hidraw")


class TransportError(Exception):
    """The device went away or refused I/O."""


class PermissionDenied(TransportError):
    """The hidraw node exists but this user cannot open it (udev rule missing)."""


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...

    def read(self, timeout_ms: int) -> bytes | None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class DeviceInfo:
    path: bytes
    vid: int
    pid: int
    serial: str
    manufacturer: str
    product: str
    interface: int

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}"

    @property
    def key(self) -> str:
        """Stable identifier for this board, used for backups and settings."""
        serial = re.sub(r"[^A-Za-z0-9]", "", self.serial or "") or "noserial"
        return f"{self.vid:04x}_{self.pid:04x}_{serial}"


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def parse_uevent(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _info_for(node: Path) -> DeviceInfo | None:
    hid_dev = node / "device"
    try:
        descriptor = (hid_dev / "report_descriptor").read_bytes()
    except OSError:
        return None
    if _DESCRIPTOR_MARKER not in descriptor:
        return None
    ev = parse_uevent(_read(hid_dev / "uevent"))
    m = re.fullmatch(r"([0-9A-Fa-f]+):([0-9A-Fa-f]+):([0-9A-Fa-f]+)", ev.get("HID_ID", ""))
    if not m:
        return None
    vid, pid = int(m.group(2), 16), int(m.group(3), 16)
    phys = ev.get("HID_PHYS", "")
    im = re.search(r"/input(\d+)$", phys)
    interface = int(im.group(1)) if im else -1
    # USB device attributes live two levels up: .../<usbdev>/<interface>/<hid device>
    manufacturer = product = ""
    serial = ev.get("HID_UNIQ", "")
    try:
        usb_dev = hid_dev.resolve().parent.parent
        manufacturer = _read(usb_dev / "manufacturer")
        product = _read(usb_dev / "product")
        serial = serial or _read(usb_dev / "serial")
    except OSError:
        pass
    if not product:
        product = ev.get("HID_NAME", "")
    return DeviceInfo(
        path=str(Path("/dev") / node.name).encode(),
        vid=vid,
        pid=pid,
        serial=serial,
        manufacturer=manufacturer,
        product=product,
        interface=interface,
    )


def enumerate_raw_hid(sysfs: Path = SYSFS_HIDRAW) -> list[DeviceInfo]:
    """List every connected QMK raw HID interface."""
    found = []
    try:
        nodes = sorted(sysfs.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for node in nodes:
        info = _info_for(node)
        if info is not None:
            found.append(info)
    return found


class HidTransport:
    """One open raw HID interface."""

    def __init__(self, info: DeviceInfo):
        self.info = info
        path = info.path.decode(errors="replace")
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM):
                raise PermissionDenied(path) from exc
            raise TransportError(f"cannot open {path}: {exc.strerror}") from exc

    def write(self, data: bytes) -> None:
        if len(data) > REPORT_SIZE:
            raise ValueError("raw HID reports are 32 bytes")
        frame = bytes([0x00]) + data + bytes(REPORT_SIZE - len(data))
        try:
            written = os.write(self.fd, frame)
        except OSError as exc:
            raise TransportError(exc.strerror or str(exc)) from exc
        if written != len(frame):
            raise TransportError("short write")

    def read(self, timeout_ms: int) -> bytes | None:
        try:
            ready, _, _ = select.select([self.fd], [], [], max(0, timeout_ms) / 1000.0)
            if not ready:
                return None
            data = os.read(self.fd, 64)
        except BlockingIOError:
            return None
        except OSError as exc:
            raise TransportError(exc.strerror or str(exc)) from exc
        if not data:
            raise TransportError("device closed")
        return data[:REPORT_SIZE] + bytes(max(0, REPORT_SIZE - len(data)))

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


def can_open(path: bytes) -> bool:
    """True when this user may read and write the hidraw node."""
    p = path.decode(errors="replace")
    if not p.startswith("/dev/"):
        return True
    try:
        fd = os.open(p, os.O_RDWR | os.O_NONBLOCK)
    except OSError as exc:
        return exc.errno not in (errno.EACCES, errno.EPERM)
    os.close(fd)
    return True
