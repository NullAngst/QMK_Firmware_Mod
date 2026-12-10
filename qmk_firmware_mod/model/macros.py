# SPDX-License-Identifier: GPL-3.0-only
"""Encode and decode the dynamic macro buffer.

Macros sit back to back, each ended by 0x00. Plain bytes are typed as ASCII.
0x01 starts an action: 01 01 kc tap, 01 02 kc press, 01 03 kc release (basic
keycodes only), 01 04 <digits> | delay in milliseconds.
"""

from __future__ import annotations

from dataclasses import dataclass

SS_QMK_PREFIX = 0x01
SS_TAP = 0x01
SS_DOWN = 0x02
SS_UP = 0x03
SS_DELAY = 0x04

TEXT_CHARS = set(range(0x20, 0x7F)) | {0x09, 0x0A}


class MacroError(ValueError):
    pass


@dataclass
class Action:
    kind: str  # "text", "tap", "down", "up", "delay"
    value: str | int

    def to_json(self) -> dict:
        return {"kind": self.kind, "value": self.value}

    @classmethod
    def from_json(cls, data: dict) -> Action:
        kind = data["kind"]
        if kind not in ("text", "tap", "down", "up", "delay"):
            raise MacroError(f"unknown action {kind}")
        return cls(kind, data["value"])


Macro = list[Action]


def encode_macro(macro: Macro) -> bytes:
    out = bytearray()
    for action in macro:
        if action.kind == "text":
            text = str(action.value)
            raw = text.encode("ascii", errors="strict") if text.isascii() else None
            if raw is None or any(b not in TEXT_CHARS for b in raw):
                raise MacroError("macro text must be plain ASCII (no accents or emoji)")
            out += raw
        elif action.kind in ("tap", "down", "up"):
            kc = int(action.value)
            if not 1 <= kc <= 0xFF:
                raise MacroError("tap, press and release only take basic keycodes")
            out += bytes([SS_QMK_PREFIX, {"tap": SS_TAP, "down": SS_DOWN, "up": SS_UP}[action.kind], kc])
        elif action.kind == "delay":
            ms = int(action.value)
            if ms < 0 or ms > 65535:
                raise MacroError("delay must be 0-65535 ms")
            out += bytes([SS_QMK_PREFIX, SS_DELAY]) + str(ms).encode() + b"|"
        else:
            raise MacroError(f"unknown action {action.kind}")
    if 0 in out:
        raise MacroError("macro contains a NUL byte")
    return bytes(out)


def encode_buffer(macros: list[Macro], size: int) -> bytes:
    """Whole buffer, padded with zeros to the firmware's buffer size."""
    raw = b"".join(encode_macro(m) + b"\x00" for m in macros)
    if len(raw) > size:
        raise MacroError(f"macros need {len(raw)} bytes, the keyboard has {size}")
    return raw + bytes(size - len(raw))


def encoded_size(macros: list[Macro]) -> int:
    return sum(len(encode_macro(m)) + 1 for m in macros)


def decode_macro(raw: bytes) -> Macro:
    actions: Macro = []
    text = bytearray()

    def flush():
        if text:
            actions.append(Action("text", text.decode("ascii", errors="replace")))
            text.clear()

    i = 0
    while i < len(raw):
        b = raw[i]
        if b == SS_QMK_PREFIX and i + 1 < len(raw):
            code = raw[i + 1]
            if code in (SS_TAP, SS_DOWN, SS_UP) and i + 2 < len(raw):
                flush()
                kind = {SS_TAP: "tap", SS_DOWN: "down", SS_UP: "up"}[code]
                actions.append(Action(kind, raw[i + 2]))
                i += 3
                continue
            if code == SS_DELAY:
                flush()
                j = i + 2
                digits = bytearray()
                while j < len(raw) and chr(raw[j]).isdigit():
                    digits.append(raw[j])
                    j += 1
                if j < len(raw) and raw[j] == ord("|"):
                    j += 1
                actions.append(Action("delay", int(digits or b"0")))
                i = j
                continue
        text.append(b)
        i += 1
    flush()
    return actions


def decode_buffer(buffer: bytes, count: int) -> list[Macro]:
    """Split the buffer into `count` macros."""
    parts = buffer.split(b"\x00")
    macros = [decode_macro(p) for p in parts[:count]]
    while len(macros) < count:
        macros.append([])
    return macros


def to_text(macro: Macro, legend) -> str:
    """Human readable one-line summary. `legend(code)` names a keycode."""
    out = []
    for a in macro:
        if a.kind == "text":
            out.append(repr(a.value))
        elif a.kind == "delay":
            out.append(f"wait {a.value} ms")
        else:
            out.append(f"{a.kind} {legend(int(a.value))}")
    return ", ".join(out)
