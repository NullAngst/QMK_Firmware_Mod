# SPDX-License-Identifier: GPL-3.0-only
"""Flashing through the bundled tools.

DFU-family bootloaders are flashed with dfu-util directly so progress can be
shown. Every other bootloader goes through `qmk flash`, which already knows how
to detect and drive it.
"""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import workspace


@dataclass(frozen=True)
class Bootloader:
    name: str
    usb_ids: tuple[tuple[int, int], ...]
    how_to_enter: str = ""


BOOTLOADERS = {
    "at32-dfu": Bootloader("AT32 DFU", ((0x2E3C, 0xDF11),)),
    "stm32-dfu": Bootloader("STM32 DFU", ((0x0483, 0xDF11),)),
    "apm32-dfu": Bootloader("APM32 DFU", ((0x314B, 0x0106),)),
    "gd32v-dfu": Bootloader("GD32V DFU", ((0x28E9, 0x0189),)),
    "wb32-dfu": Bootloader("WB32 DFU", ((0x342D, 0xDFA0),)),
    "atmel-dfu": Bootloader("Atmel DFU", ((0x03EB, 0x2FF4), (0x03EB, 0x2FF3), (0x03EB, 0x2FEF))),
    "caterina": Bootloader("Caterina", ((0x2341, 0x0036), (0x1B4F, 0x9205), (0x1B4F, 0x9203), (0x2A03, 0x0036))),
    "halfkay": Bootloader("HalfKay", ((0x16C0, 0x0478),)),
    "rp2040": Bootloader("RP2040 boot ROM", ((0x2E8A, 0x0003),)),
}

DFU_UTIL_FAMILY = {"at32-dfu", "stm32-dfu", "apm32-dfu", "gd32v-dfu"}

ENTER_BOOTLOADER = {
    "keychron": (
        "Unplug the keyboard, hold Esc, and plug it back in. If that does not work "
        "(for example after a bad flash), take off the space bar keycap, hold the small "
        "reset button on the PCB just left of the space bar switch, and plug the cable in."
    ),
    "default": "Press the board's reset button, a key mapped to QK_BOOT, or use Bootmagic (hold Esc while plugging in).",
}

PROGRESS_RE = re.compile(r"(\d{1,3})%")


class FlashError(Exception):
    pass


def bootloader_for(name: str) -> Bootloader | None:
    return BOOTLOADERS.get(name)


def all_bootloader_ids() -> dict[tuple[int, int], str]:
    out = {}
    for key, bl in BOOTLOADERS.items():
        for ids in bl.usb_ids:
            out[ids] = key
    return out


def enter_instructions(target: str) -> str:
    if target.startswith(("keychron/", "lemokey/")):
        return ENTER_BOOTLOADER["keychron"]
    return ENTER_BOOTLOADER["default"]


def command_for(bootloader: str, firmware: Path, processor: str = "") -> list[str]:
    if bootloader in DFU_UTIL_FAMILY:
        vid, pid = BOOTLOADERS[bootloader].usb_ids[0]
        return ["dfu-util", "-d", f"{vid:04X}:{pid:04X}", "-a", "0", "-s", "0x08000000:leave", "-D", str(firmware)]
    if bootloader == "wb32-dfu":
        return ["wb32-dfu-updater_cli", "-D", str(firmware)]
    cmd = ["qmk", "flash"]
    if processor:
        cmd += ["-m", processor.lower()]
    cmd.append(str(firmware))
    return cmd


def detect_bootloader_devices() -> list[tuple[str, int, int]]:
    """Boards currently sitting in a known bootloader: (bootloader, vid, pid)."""
    ids = all_bootloader_ids()
    found = []
    try:
        import pyudev

        ctx = pyudev.Context()
        for dev in ctx.list_devices(subsystem="usb", DEVTYPE="usb_device"):
            try:
                vid = int(dev.attributes.asstring("idVendor"), 16)
                pid = int(dev.attributes.asstring("idProduct"), 16)
            except (KeyError, ValueError):
                continue
            if (vid, pid) in ids:
                found.append((ids[(vid, pid)], vid, pid))
    except ImportError:
        pass
    return found


def wait_for_bootloader(
    bootloader: str, should_stop: Callable[[], bool], poll: float = 0.5
) -> bool:
    bl = BOOTLOADERS.get(bootloader)
    wanted = set(bl.usb_ids) if bl else set(all_bootloader_ids())
    while not should_stop():
        for _name, vid, pid in detect_bootloader_devices():
            if (vid, pid) in wanted:
                return True
        time.sleep(poll)
    return False


def flash(
    bootloader: str,
    firmware: Path,
    processor: str = "",
    on_line: Callable[[str], None] | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> None:
    if not firmware.is_file():
        raise FlashError(f"{firmware} does not exist")
    cmd = command_for(bootloader, firmware, processor)
    env = workspace.build_env()
    if workspace.which(cmd[0]) is None:
        raise FlashError(f"{cmd[0]} is not available")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    assert proc.stdout is not None
    buf = b""
    while True:
        chunk = proc.stdout.read1(256) if hasattr(proc.stdout, "read1") else proc.stdout.read(256)
        if not chunk:
            break
        buf += chunk
        # dfu-util redraws its progress bar with carriage returns
        parts = re.split(rb"[\r\n]", buf)
        buf = parts.pop()
        for raw in parts:
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            if on_line:
                on_line(line)
            m = PROGRESS_RE.search(line)
            if m and on_progress:
                on_progress(min(100, int(m.group(1))))
    if buf and on_line:
        on_line(buf.decode(errors="replace"))
    code = proc.wait()
    # dfu-util exits 74 when the device resets after ":leave"; the write itself worked.
    if code not in (0, 74) or (code == 74 and bootloader not in DFU_UTIL_FAMILY):
        raise FlashError(f"{cmd[0]} exited with code {code}")
    if on_progress:
        on_progress(100)
