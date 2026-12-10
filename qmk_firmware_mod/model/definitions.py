# SPDX-License-Identifier: GPL-3.0-only
"""Keyboard definitions: what a board looks like and how it is wired.

Sources, in lookup order:
1. definitions the user loaded (config dir)
2. the bundled index built in CI (Keychron fork, the-via/keyboards, upstream QMK)
Each index entry may carry a VIA definition (layout, menus, custom keycodes)
and/or merged QMK info (geometry, matrix, MCU, bootloader, LAYOUT macros).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from . import kle

log = logging.getLogger(__name__)


@dataclass
class Key:
    row: int
    col: int
    x: float
    y: float
    w: float = 1.0
    h: float = 1.0
    x2: float = 0.0
    y2: float = 0.0
    w2: float = 1.0
    h2: float = 1.0
    r: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    color: str = "#cccccc"
    encoder: int | None = None
    option: tuple[int, int] | None = None


@dataclass
class LayoutMacro:
    name: str
    matrix: list[tuple[int, int]]  # argument order of the LAYOUT macro


@dataclass
class Definition:
    name: str
    vid: int
    pid: int
    rows: int
    cols: int
    keys: list[Key] = field(default_factory=list)
    layout_labels: list = field(default_factory=list)
    custom_keycodes: list[dict] = field(default_factory=list)
    menus: list = field(default_factory=list)
    encoders: int = 0
    target: str = ""  # QMK keyboard path, e.g. keychron/v6_8k/ansi_encoder
    processor: str = ""
    bootloader: str = ""
    layouts: list[LayoutMacro] = field(default_factory=list)
    source: str = ""

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}"

    def keys_for_options(self, layout_options: int) -> list[Key]:
        return kle.visible_keys(self.keys, layout_options, self.layout_labels)  # type: ignore[arg-type]

    def lighting_effects(self) -> list[tuple[str, int]]:
        """(label, index) pairs from the definition's effect dropdown."""
        found: list[tuple[str, int]] = []

        def walk(items):
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                content = item.get("content")
                if (
                    item.get("type") == "dropdown"
                    and isinstance(content, list)
                    and content
                    and isinstance(content[0], str)
                    and content[0].endswith("_effect")
                ):
                    for opt in item.get("options", []):
                        if isinstance(opt, list) and len(opt) == 2:
                            found.append((str(opt[0]), int(opt[1])))
                        elif isinstance(opt, str):
                            found.append((opt, len(found)))
                elif isinstance(content, list):
                    walk(content)

        walk(self.menus)
        return found

    def effect_index(self, label: str) -> int | None:
        for name, idx in self.lighting_effects():
            if name.lower() == label.lower():
                return idx
        return None


def _hex(value) -> int:
    if isinstance(value, int):
        return value
    return int(str(value), 16)


def from_via(data: dict, source: str = "via") -> Definition:
    matrix = data.get("matrix", {})
    layouts = data.get("layouts", {})
    keys: list[Key] = []
    encoders = set()
    rows = int(matrix.get("rows", 0))
    cols = int(matrix.get("cols", 0))
    for k in kle.parse(layouts.get("keymap", [])):
        if k.row is None or k.col is None:
            continue
        if rows and cols and not (0 <= k.row < rows and 0 <= k.col < cols):
            # Some published definitions carry keys outside their own matrix.
            log.warning("%s: key %d,%d is outside the %dx%d matrix, skipped",
                        data.get("name", "?"), k.row, k.col, rows, cols)
            continue
        keys.append(
            Key(
                row=k.row, col=k.col, x=k.x, y=k.y, w=k.w, h=k.h,
                x2=k.x2, y2=k.y2, w2=k.w2, h2=k.h2,
                r=k.r, rx=k.rx, ry=k.ry, color=k.color,
                encoder=k.encoder, option=k.option,
            )
        )
        if k.encoder is not None:
            encoders.add(k.encoder)
    menus = data.get("menus", [])
    return Definition(
        name=str(data.get("name", "Unknown keyboard")),
        vid=_hex(data.get("vendorId", 0)),
        pid=_hex(data.get("productId", 0)),
        rows=rows,
        cols=cols,
        keys=keys,
        layout_labels=list(layouts.get("labels", []) or []),
        custom_keycodes=list(data.get("customKeycodes", []) or []),
        menus=menus if isinstance(menus, list) else [],
        encoders=(max(encoders) + 1) if encoders else 0,
        source=source,
    )


def apply_qmk_info(defn: Definition, info: dict, target: str = "") -> Definition:
    """Add geometry and build facts from merged QMK info."""
    defn.processor = str(info.get("processor", ""))
    defn.bootloader = str(info.get("bootloader", ""))
    defn.target = target or str(info.get("keyboard_folder", "")) or defn.target
    pins = info.get("matrix_pins", {})
    size = info.get("matrix_size", {})
    if not defn.rows:
        defn.rows = int(size.get("rows") or len(pins.get("rows", [])) or 0)
    if not defn.cols:
        defn.cols = int(size.get("cols") or len(pins.get("cols", [])) or 0)
    if not defn.encoders:
        defn.encoders = len(info.get("encoder", {}).get("rotary", []) or [])
    defn.layouts = []
    for name, layout in (info.get("layouts") or {}).items():
        entries = layout.get("layout", [])
        matrix = [tuple(e["matrix"]) for e in entries if "matrix" in e]
        if len(matrix) == len(entries):
            defn.layouts.append(LayoutMacro(name, matrix))  # type: ignore[arg-type]
    if not defn.keys and info.get("layouts"):
        first = next(iter(info["layouts"].values()))
        for e in first.get("layout", []):
            if "matrix" not in e:
                continue
            defn.keys.append(
                Key(
                    row=e["matrix"][0], col=e["matrix"][1],
                    x=float(e.get("x", 0)), y=float(e.get("y", 0)),
                    w=float(e.get("w", 1)), h=float(e.get("h", 1)),
                    r=float(e.get("r", 0)), rx=float(e.get("rx", 0)), ry=float(e.get("ry", 0)),
                )
            )
    return defn


def from_qmk_info(info: dict, target: str = "", source: str = "qmk") -> Definition:
    usb = info.get("usb", {})
    defn = Definition(
        name=str(info.get("keyboard_name", target or "Unknown keyboard")),
        vid=_hex(usb.get("vid", 0)),
        pid=_hex(usb.get("pid", 0)),
        rows=0,
        cols=0,
        source=source,
    )
    return apply_qmk_info(defn, info, target)


def load_file(path: Path, source: str = "user") -> Definition:
    data = json.loads(path.read_text())
    layouts = data.get("layouts", {})
    if isinstance(layouts, dict) and "keymap" in layouts:
        return from_via(data, source)
    if "layouts" in data:
        return from_qmk_info(data, source=source)
    raise ValueError(f"{path.name} is neither a VIA definition nor QMK info")


def fallback(vid: int, pid: int, name: str, rows: int, cols: int) -> Definition:
    """Plain grid for a board with no definition."""
    keys = [Key(row=r, col=c, x=float(c), y=float(r)) for r in range(rows) for c in range(cols)]
    return Definition(name=name, vid=vid, pid=pid, rows=rows, cols=cols, keys=keys, source="grid")


class DefinitionLibrary:
    """Finds the definition for a VID:PID."""

    def __init__(self, bundled: Path, user: Path):
        self.bundled = bundled
        self.user = user
        self._index: dict[str, list[dict]] = {}
        index_file = bundled / "index.json"
        if index_file.is_file():
            try:
                self._index = json.loads(index_file.read_text()).get("boards", {})
            except (OSError, ValueError):
                log.exception("bad definitions index")

    def _user_definitions(self) -> list[tuple[Path, Definition]]:
        out = []
        for path in sorted(self.user.glob("*.json")):
            try:
                out.append((path, load_file(path)))
            except (OSError, ValueError, KeyError, kle.KleError):
                log.warning("skipping unreadable definition %s", path)
        return out

    def candidates(self, vid: int, pid: int) -> list[dict]:
        return list(self._index.get(f"{vid:04X}:{pid:04X}", []))

    def lookup(self, vid: int, pid: int) -> Definition | None:
        for _path, defn in self._user_definitions():
            if defn.vid == vid and defn.pid == pid:
                return defn
        for entry in self.candidates(vid, pid):
            try:
                return self.load_entry(entry)
            except (OSError, ValueError, KeyError, kle.KleError):
                log.exception("bad bundled definition %s", entry)
        return None

    def load_entry(self, entry: dict) -> Definition:
        defn: Definition | None = None
        if entry.get("via"):
            data = json.loads((self.bundled / entry["via"]).read_text())
            defn = from_via(data, entry.get("source", "via"))
        if entry.get("info"):
            info = json.loads((self.bundled / entry["info"]).read_text())
            if defn is None:
                defn = from_qmk_info(info, entry.get("target", ""), entry.get("source", "qmk"))
            else:
                apply_qmk_info(defn, info, entry.get("target", ""))
        if defn is None:
            raise ValueError("index entry has no files")
        if entry.get("target"):
            defn.target = entry["target"]
        return defn

    def targets(self) -> list[dict]:
        """Every bundled entry that has a QMK build target."""
        seen = set()
        out = []
        for vidpid, entries in self._index.items():
            for e in entries:
                t = e.get("target")
                if t and t not in seen:
                    seen.add(t)
                    out.append({**e, "vid_pid": vidpid})
        return sorted(out, key=lambda e: e["target"])
