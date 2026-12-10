# SPDX-License-Identifier: GPL-3.0-only
"""Parser for the KLE (keyboard-layout-editor) layouts used in VIA definitions.

A layout is a list of rows. Each row mixes property objects, which change the
cursor or the next key, and strings, which are keys. A key string holds up to
twelve legends separated by newlines; where each legend lands depends on the
current alignment value "a" (KLE's default is 4).

VIA reads three legends: the top-left one holds "row,col", the centre one
holds "e<n>" for the key under encoder n, and the bottom-right one holds
"group,choice" for layout options.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Serialized legend index -> label position, per alignment value.
# Positions: 0 TL, 1 TC, 2 TR, 3 CL, 4 C, 5 CR, 6 BL, 7 BC, 8 BR, 9-11 front.
_LABEL_MAP = [
    [0, 6, 2, 8, 9, 11, 3, 5, 1, 4, 7, 10],
    [1, 7, -1, -1, 9, 11, 4, -1, -1, -1, -1, 10],
    [3, -1, 5, -1, 9, 11, -1, -1, 4, -1, -1, 10],
    [4, -1, -1, -1, 9, 11, -1, -1, -1, -1, -1, 10],
    [0, 6, 2, 8, 10, -1, 3, 5, 1, 4, 7, -1],
    [1, 7, -1, -1, 10, -1, 4, -1, -1, -1, -1, -1],
    [3, -1, 5, -1, 10, -1, -1, -1, 4, -1, -1, -1],
    [4, -1, -1, -1, 10, -1, -1, -1, -1, -1, -1, -1],
]

LABEL_TOP_LEFT = 0
LABEL_CENTER = 4
LABEL_BOTTOM_RIGHT = 8


class KleError(ValueError):
    pass


@dataclass
class KleKey:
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
    decal: bool = False
    ghost: bool = False
    labels: tuple[str, ...] = ()

    # VIA meanings
    row: int | None = None
    col: int | None = None
    encoder: int | None = None
    option: tuple[int, int] | None = None


def _labels(text: str, align: int) -> list[str]:
    parts = text.split("\n")
    mapping = _LABEL_MAP[align] if 0 <= align < len(_LABEL_MAP) else _LABEL_MAP[4]
    out = [""] * 12
    for i, part in enumerate(parts[:12]):
        target = mapping[i]
        if target >= 0 and part:
            out[target] = part
    return out


_PAIR = re.compile(r"^\s*(\d+)\s*,\s*(\d+)\s*$")
_ENCODER = re.compile(r"^\s*e(\d+)\s*$")


def parse(rows: list) -> list[KleKey]:
    if not isinstance(rows, list):
        raise KleError("layout must be a list of rows")
    keys: list[KleKey] = []
    r = rx = ry = 0.0
    x = y = 0.0
    color = "#cccccc"
    align = 4
    pending: dict = {}
    first_row = True
    for row in rows:
        if isinstance(row, dict):
            # Keyboard metadata object at the start; nothing VIA needs.
            continue
        if not isinstance(row, list):
            raise KleError("each row must be a list")
        if not first_row:
            y += 1.0
            x = rx
        first_row = False
        for item in row:
            if isinstance(item, dict):
                if "r" in item:
                    r = float(item["r"])
                moved = False
                if "rx" in item:
                    rx = float(item["rx"])
                    moved = True
                if "ry" in item:
                    ry = float(item["ry"])
                    moved = True
                if moved:
                    x, y = rx, ry
                if "x" in item:
                    x += float(item["x"])
                if "y" in item:
                    y += float(item["y"])
                if "c" in item:
                    color = str(item["c"])
                if "a" in item:
                    align = int(item["a"])
                for k in ("w", "h", "x2", "y2", "w2", "h2", "d", "g"):
                    if k in item:
                        pending[k] = item[k]
                continue
            if not isinstance(item, str):
                raise KleError(f"unexpected item {item!r}")
            w = float(pending.get("w", 1.0))
            h = float(pending.get("h", 1.0))
            key = KleKey(
                x=x,
                y=y,
                w=w,
                h=h,
                x2=float(pending.get("x2", 0.0)),
                y2=float(pending.get("y2", 0.0)),
                w2=float(pending.get("w2", w)),
                h2=float(pending.get("h2", h)),
                r=r,
                rx=rx,
                ry=ry,
                color=color,
                decal=bool(pending.get("d", False)),
                ghost=bool(pending.get("g", False)),
                labels=tuple(_labels(item, align)),
            )
            m = _PAIR.match(key.labels[LABEL_TOP_LEFT])
            if m:
                key.row, key.col = int(m.group(1)), int(m.group(2))
            m = _ENCODER.match(key.labels[LABEL_CENTER])
            if m:
                key.encoder = int(m.group(1))
            m = _PAIR.match(key.labels[LABEL_BOTTOM_RIGHT])
            if m:
                key.option = (int(m.group(1)), int(m.group(2)))
            if not key.decal:
                keys.append(key)
            x += w
            pending = {}
    return keys


def visible_keys(keys: list[KleKey], layout_options: int, option_labels: list) -> list[KleKey]:
    """Filter keys by the board's current layout option value.

    VIA packs the selected choice of every option group into one 32-bit value,
    last group in the lowest bits. A group with n choices uses
    ceil(log2(n)) bits (a two-choice toggle uses one bit).
    """
    if not option_labels:
        return [k for k in keys if k.option is None or k.option[1] == 0]
    widths = []
    for label in option_labels:
        choices = 2 if isinstance(label, str) else max(len(label) - 1, 1)
        widths.append(max(1, (choices - 1).bit_length()))
    selected: dict[int, int] = {}
    shift = 0
    for group in range(len(widths) - 1, -1, -1):
        selected[group] = (layout_options >> shift) & ((1 << widths[group]) - 1)
        shift += widths[group]
    out = []
    for k in keys:
        if k.option is None:
            out.append(k)
        elif selected.get(k.option[0], 0) == k.option[1]:
            out.append(k)
    return out


def bounds(keys: list[KleKey]) -> tuple[float, float]:
    """Width and height of the unrotated layout in key units."""
    if not keys:
        return 0.0, 0.0
    width = max(k.x + max(k.w, k.x2 + k.w2) for k in keys)
    height = max(k.y + max(k.h, k.y2 + k.h2) for k in keys)
    return width, height
