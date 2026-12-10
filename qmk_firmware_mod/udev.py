# SPDX-License-Identifier: GPL-3.0-only
"""udev rule for raw HID and bootloader access.

The app never runs sudo itself. It writes the rule into its data folder and
shows the commands that install it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .paths import config_dir, share_dir, udev_dir

RULE_NAME = "50-qmk_firmware_mod.rules"
KEYCHRON_VIDS = ("3434",)  # Keychron and Lemokey

# Bootloaders the app can flash, used when the bundled qmk_udev rules are missing.
_FALLBACK_BOOTLOADER_RULES = [
    ("AT32 DFU", "2e3c", "df11"),
    ("STM32 DFU", "0483", "df11"),
    ("WB32 DFU", "342d", "dfa0"),
    ("GD32V DFU", "28e9", "0189"),
    ("APM32 DFU", "314b", "0106"),
    ("Atmel DFU atmega32u4", "03eb", "2ff4"),
    ("Caterina (Pro Micro)", "2341", "0036"),
    ("Caterina (SparkFun)", "1b4f", "9205"),
    ("HalfKay (Teensy)", "16c0", "0478"),
    ("RP2040 boot ROM", "2e8a", "0003"),
]


def _extra_vids_file() -> Path:
    return config_dir() / "udev_boards.json"


def known_boards() -> list[str]:
    """VID:PID pairs of non-Keychron boards the user has connected."""
    try:
        return list(json.loads(_extra_vids_file().read_text()))
    except (OSError, ValueError):
        return []


def remember_board(vid: int, pid: int) -> bool:
    """Add a board to the rule. Returns True if the rule file changed."""
    if f"{vid:04x}" in KEYCHRON_VIDS:
        return False
    entry = f"{vid:04x}:{pid:04x}"
    boards = known_boards()
    if entry in boards:
        return False
    boards.append(entry)
    _extra_vids_file().write_text(json.dumps(sorted(boards)))
    return True


def _bootloader_blocks() -> str:
    """Bootloader rules from the bundled qmk_udev file, minus the catch-all hidraw line."""
    src = share_dir() / "udev" / "50-qmk.rules"
    if src.is_file():
        lines = []
        for line in src.read_text().splitlines():
            if 'KERNEL=="hidraw*"' in line and "idVendor" not in line:
                # QMK's hid_listen line opens every hidraw device to plugdev.
                continue
            lines.append(line)
        return "\n".join(lines).strip() + "\n"
    out = []
    for name, vid, pid in _FALLBACK_BOOTLOADER_RULES:
        out.append(f"# {name}")
        out.append(f'SUBSYSTEMS=="usb", ATTRS{{idVendor}}=="{vid}", ATTRS{{idProduct}}=="{pid}", TAG+="uaccess"')
    return "\n".join(out) + "\n"


def rule_text() -> str:
    lines = [
        "# Written by QMK_Firmware_Mod. Grants the logged-in user access to",
        "# QMK raw HID interfaces and keyboard bootloaders.",
        "",
        "# Raw HID",
    ]
    for vid in KEYCHRON_VIDS:
        lines.append(f'KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{vid}", TAG+="uaccess"')
    for entry in known_boards():
        vid, pid = entry.split(":")
        lines.append(
            f'KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{vid}", '
            f'ATTRS{{idProduct}}=="{pid}", TAG+="uaccess"'
        )
    lines += ["", "# Bootloaders", _bootloader_blocks()]
    return "\n".join(lines)


def write_rule() -> Path:
    path = udev_dir() / RULE_NAME
    path.write_text(rule_text())
    return path


def installed_rule() -> Path:
    return Path("/etc/udev/rules.d") / RULE_NAME


def rule_is_current() -> bool:
    try:
        return installed_rule().read_text() == rule_text()
    except OSError:
        return False


def selinux_enabled() -> bool:
    return Path("/sys/fs/selinux/enforce").exists()


def install_commands() -> list[str]:
    path = write_rule()
    home = str(Path.home())
    shown = str(path)
    if shown.startswith(home + "/"):
        shown = "~" + shown[len(home):]
    cmds = [
        f"sudo install -m 0644 {shown} /etc/udev/rules.d/",
        "sudo udevadm control --reload-rules",
        "sudo udevadm trigger",
    ]
    if selinux_enabled():
        cmds.append(f"sudo restorecon -v /etc/udev/rules.d/{RULE_NAME}")
    return cmds


def has_seat() -> bool:
    """uaccess only applies to a local seat session."""
    import os

    return bool(os.environ.get("XDG_SEAT")) or not os.environ.get("SSH_CONNECTION")


def sanitize_vidpid(text: str) -> str | None:
    m = re.fullmatch(r"\s*([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*", text)
    return f"{m.group(1).lower()}:{m.group(2).lower()}" if m else None
