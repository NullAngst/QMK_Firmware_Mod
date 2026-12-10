# SPDX-License-Identifier: GPL-3.0-only
"""Stock firmware prebuilt in CI and shipped in the AppImage."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .. import paths


@dataclass
class StockFirmware:
    target: str
    keymap: str
    file: Path
    vid: int
    pid: int
    processor: str
    bootloader: str
    commit: str
    built: str

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}"


def load_manifest(folder: Path | None = None) -> list[StockFirmware]:
    folder = folder or paths.stock_firmware_dir()
    manifest = folder / "manifest.json"
    if not manifest.is_file():
        return []
    data = json.loads(manifest.read_text())
    out = []
    for e in data.get("firmware", []):
        f = folder / e["file"]
        if not f.is_file():
            continue
        out.append(
            StockFirmware(
                target=e["target"],
                keymap=e.get("keymap", "keychron"),
                file=f,
                vid=int(str(e.get("vid", "0")), 16),
                pid=int(str(e.get("pid", "0")), 16),
                processor=e.get("processor", ""),
                bootloader=e.get("bootloader", ""),
                commit=data.get("commit", ""),
                built=data.get("built", ""),
            )
        )
    return sorted(out, key=lambda s: s.target)


def for_board(vid: int, pid: int, items: list[StockFirmware] | None = None) -> list[StockFirmware]:
    items = items if items is not None else load_manifest()
    return [s for s in items if s.vid == vid and s.pid == pid]


def for_bootloader(bootloader: str, items: list[StockFirmware] | None = None) -> list[StockFirmware]:
    items = items if items is not None else load_manifest()
    return [s for s in items if s.bootloader == bootloader]
