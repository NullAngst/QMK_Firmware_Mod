# SPDX-License-Identifier: GPL-3.0-only
"""Keychron raw HID extensions (commands 0xA0 to 0xA8).

Byte layouts follow keyboards/keychron/common/keychron_raw_hid.c and the files
it dispatches to in Keychron's QMK fork. In replies to 0xA7 and 0xA8, byte 2 is
the status (0 ok, 1 fail) and values start at byte 3.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .session import Session, Unsupported

GET_PROTOCOL_VERSION = 0xA0
GET_FIRMWARE_VERSION = 0xA1
GET_SUPPORT_FEATURE = 0xA2
GET_DEFAULT_LAYER = 0xA3
MISC = 0xA7
RGB = 0xA8

# Feature flags from 0xA2
FEATURE_DEFAULT_LAYER = 1 << 0
FEATURE_BLUETOOTH = 1 << 1
FEATURE_P24G = 1 << 2
FEATURE_ANALOG_MATRIX = 1 << 3
FEATURE_STATE_NOTIFY = 1 << 4
FEATURE_DYNAMIC_DEBOUNCE = 1 << 5
FEATURE_SNAP_CLICK = 1 << 6
FEATURE_KEYCHRON_RGB = 1 << 7
FEATURE_QUICK_START = 1 << 8
FEATURE_NKRO = 1 << 9

# Misc protocol mask (0xA7 01, byte 5)
MISC_DFU_INFO = 1 << 0
MISC_LANGUAGE = 1 << 1
MISC_DEBOUNCE = 1 << 2
MISC_SNAP_CLICK = 1 << 3
MISC_WIRELESS_LPM = 1 << 4
MISC_REPORT_RATE = 1 << 5
MISC_QUICK_START = 1 << 6
MISC_NKRO = 1 << 7

# Misc sub-commands
MISC_GET_PROTOCOL_VER = 0x01
DFU_INFO_GET = 0x02
LANGUAGE_GET = 0x03
LANGUAGE_SET = 0x04
DEBOUNCE_GET = 0x05
DEBOUNCE_SET = 0x06
SNAP_CLICK_GET_INFO = 0x07
SNAP_CLICK_GET = 0x08
SNAP_CLICK_SET = 0x09
SNAP_CLICK_SAVE = 0x0A
REPORT_RATE_GET = 0x0D
REPORT_RATE_SET = 0x0E
FACTORY_RESET = 0x11
NKRO_GET = 0x12
NKRO_SET = 0x13

# RGB sub-commands
RGB_GET_PROTOCOL_VER = 0x01
RGB_SAVE = 0x02
GET_INDICATORS_CONFIG = 0x03
SET_INDICATORS_CONFIG = 0x04
RGB_GET_LED_COUNT = 0x05
RGB_GET_LED_IDX = 0x06
PER_KEY_RGB_GET_TYPE = 0x07
PER_KEY_RGB_SET_TYPE = 0x08
PER_KEY_RGB_GET_COLOR = 0x09
PER_KEY_RGB_SET_COLOR = 0x0A
MIXED_EFFECT_RGB_GET_INFO = 0x0B
MIXED_EFFECT_RGB_GET_REGIONS = 0x0C
MIXED_EFFECT_RGB_SET_REGIONS = 0x0D
MIXED_EFFECT_RGB_GET_EFFECT_LIST = 0x0E
MIXED_EFFECT_RGB_SET_EFFECT_LIST = 0x0F

DEBOUNCE_ALGORITHMS = [
    ("Symmetric defer, global", "Waits until the whole keyboard has been stable for the debounce time."),
    ("Symmetric defer, per row", "Waits until a row has been stable for the debounce time."),
    ("Symmetric defer, per key", "Waits until a key has been stable for the debounce time."),
    ("Symmetric eager, per row", "Reports a change at once, then ignores that row for the debounce time."),
    ("Symmetric eager, per key", "Reports a change at once, then ignores that key for the debounce time."),
    ("Asymmetric eager press, defer release, per key", "Presses go through at once, releases wait for the debounce time."),
    ("None", "No debouncing at all."),
]

REPORT_RATES_HZ = [8000, 4000, 2000, 1000, 500, 250, 125]

SNAP_CLICK_TYPES = [
    ("Off", "Pair disabled."),
    ("Regular", "Both keys act independently."),
    ("Last input", "The most recently pressed key wins; the other is released."),
    ("First key", "The first key of the pair wins while both are held."),
    ("Second key", "The second key of the pair wins while both are held."),
    ("Neutral", "Holding both sends neither."),
]

PER_KEY_MODES = ["Solid", "Breathing", "Reactive simple", "Reactive multiwide", "Reactive splash"]

INDICATOR_NAMES = ["Num Lock", "Caps Lock", "Scroll Lock", "Compose", "Kana"]


class CommandFailed(Exception):
    """Firmware answered with status 1."""


@dataclass
class KeychronInfo:
    protocol_version: int = 0
    firmware: str = ""
    features: int = 0
    misc_version: int = 0
    misc_mask: int = 0
    mcu: str = ""
    bootloader_kind: int | None = None
    rgb_version: int | None = None

    def has(self, flag: int) -> bool:
        return bool(self.features & flag)

    def misc(self, flag: int) -> bool:
        return bool(self.misc_mask & flag)


@dataclass
class MixedEffect:
    effect: int
    hue: int
    sat: int
    speed: int
    duration_ms: int

    def pack(self) -> bytes:
        return bytes([self.effect, self.hue, self.sat, self.speed]) + struct.pack("<I", self.duration_ms)

    @classmethod
    def unpack(cls, data: bytes) -> MixedEffect:
        return cls(data[0], data[1], data[2], data[3], struct.unpack("<I", data[4:8])[0])


@dataclass
class SnapPair:
    mode: int
    key1: int
    key2: int


@dataclass
class IndicatorConfig:
    supported: int
    disabled: int
    hue: int
    sat: int
    val: int


@dataclass
class LayerState:
    default_layer: int
    active_layer: int


@dataclass
class KeychronEvent:
    kind: str  # "layer", "report_rate", "factory_reset"
    data: dict = field(default_factory=dict)


def parse_event(report: bytes) -> KeychronEvent | None:
    """Turn an unsolicited report into an event, or None if not recognised."""
    if report[0] == GET_DEFAULT_LAYER:
        return KeychronEvent("layer", {"default_layer": report[1], "active_layer": report[2]})
    if report[0] == MISC and report[1] == REPORT_RATE_GET:
        return KeychronEvent("report_rate", {"divider": report[3], "mask": report[4]})
    if report[0] == MISC and report[1] == FACTORY_RESET:
        return KeychronEvent("factory_reset", {})
    return None


class KeychronClient:
    def __init__(self, session: Session):
        self.s = session

    def _misc(self, sub: int, *args: int) -> bytes:
        r = self.s.request([MISC, sub, *args])
        return r

    def _misc_ok(self, sub: int, *args: int) -> bytes:
        r = self._misc(sub, *args)
        if r[2] != 0:
            raise CommandFailed(f"misc 0x{sub:02X} failed")
        return r

    def _rgb(self, sub: int, *args: int) -> bytes:
        r = self.s.request([RGB, sub, *args])
        if r[2] != 0:
            raise CommandFailed(f"rgb 0x{sub:02X} failed")
        return r

    # --- discovery ----------------------------------------------------
    def probe(self) -> KeychronInfo | None:
        """Return Keychron info, or None for non-Keychron firmware."""
        try:
            r = self.s.request([GET_PROTOCOL_VERSION])
        except Unsupported:
            return None
        info = KeychronInfo(protocol_version=r[1])
        try:
            r = self.s.request([GET_FIRMWARE_VERSION])
            info.firmware = bytes(r[1:]).split(b"\x00", 1)[0].decode("ascii", "replace")
        except Unsupported:
            pass
        try:
            r = self.s.request([GET_SUPPORT_FEATURE])
            info.features = r[1] | (r[2] << 8)
        except Unsupported:
            pass
        try:
            r = self._misc(MISC_GET_PROTOCOL_VER)
            info.misc_version = r[3] | (r[4] << 8)
            info.misc_mask = r[5]
        except Unsupported:
            pass
        if info.misc(MISC_DFU_INFO):
            try:
                info.mcu, info.bootloader_kind = self.dfu_info()
            except (Unsupported, CommandFailed):
                pass
        if info.has(FEATURE_KEYCHRON_RGB):
            try:
                info.rgb_version = self.rgb_version()
            except (Unsupported, CommandFailed):
                pass
        return info

    def layer_state(self) -> LayerState:
        r = self.s.request([GET_DEFAULT_LAYER])
        return LayerState(r[1], r[2])

    def dfu_info(self) -> tuple[str, int | None]:
        r = self._misc_ok(DFU_INFO_GET)
        i = 3
        mcu = ""
        kind = None
        while i + 1 < len(r):
            tag, length = r[i], r[i + 1]
            if tag == 0 or i + 2 + length > len(r):
                break
            value = r[i + 2 : i + 2 + length]
            if tag == 1:
                mcu = bytes(value).decode("ascii", "replace")
            elif tag == 2 and length >= 1:
                kind = value[0]
            i += 2 + length
        return mcu, kind

    # --- misc settings ------------------------------------------------
    def language(self) -> int:
        return self._misc_ok(LANGUAGE_GET)[3]

    def debounce(self) -> tuple[int, int]:
        r = self._misc_ok(DEBOUNCE_GET)
        return r[4], r[5]

    def set_debounce(self, algorithm: int, time_ms: int) -> None:
        self._misc_ok(DEBOUNCE_SET, algorithm, time_ms)

    def report_rate(self) -> tuple[int, int]:
        """(divider, supported mask). Rate in Hz is 8000 >> divider."""
        r = self._misc_ok(REPORT_RATE_GET)
        return r[3], r[4]

    def set_report_rate(self, divider: int) -> None:
        if not 0 <= divider <= 6:
            raise ValueError("divider must be 0-6")
        self._misc_ok(REPORT_RATE_SET, divider)

    def nkro(self) -> dict:
        r = self._misc_ok(NKRO_GET)
        bits = r[3]
        return {"enabled": bool(bits & 1), "switchable": bool(bits & 2), "adaptive": bool(bits & 4)}

    def set_nkro(self, enabled: bool) -> None:
        self._misc_ok(NKRO_SET, 1 if enabled else 0)

    def snap_click_count(self) -> int:
        return self._misc_ok(SNAP_CLICK_GET_INFO)[3]

    def snap_click_pairs(self, count: int | None = None) -> list[SnapPair]:
        if count is None:
            count = self.snap_click_count()
        pairs: list[SnapPair] = []
        start = 0
        while start < count:
            n = min(9, count - start)
            r = self._misc_ok(SNAP_CLICK_GET, start, n)
            for i in range(n):
                b = r[3 + i * 3 : 6 + i * 3]
                pairs.append(SnapPair(b[0], b[1], b[2]))
            start += n
        return pairs

    def set_snap_click_pairs(self, start: int, pairs: list[SnapPair]) -> None:
        i = 0
        while i < len(pairs):
            chunk = pairs[i : i + 9]
            payload: list[int] = []
            for p in chunk:
                payload += [p.mode, p.key1, p.key2]
            self._misc_ok(SNAP_CLICK_SET, start + i, len(chunk), *payload)
            i += len(chunk)

    def save_snap_click(self) -> None:
        self._misc_ok(SNAP_CLICK_SAVE)

    # --- Keychron RGB -------------------------------------------------
    def rgb_version(self) -> int:
        r = self._rgb(RGB_GET_PROTOCOL_VER)
        return r[3] | (r[4] << 8)

    def rgb_save(self) -> None:
        self._rgb(RGB_SAVE)

    def indicators(self) -> IndicatorConfig:
        r = self._rgb(GET_INDICATORS_CONFIG)
        return IndicatorConfig(r[3], r[4], r[5], r[6], r[7])

    def set_indicators(self, disabled: int, hue: int, sat: int, val: int) -> None:
        self._rgb(SET_INDICATORS_CONFIG, disabled, hue, sat, max(128, val))

    def led_count(self) -> int:
        return self._rgb(RGB_GET_LED_COUNT)[3]

    def led_map_row(self, row: int, cols: int) -> list[int]:
        """LED index for each column of a matrix row; 0xFF means no LED."""
        mask = (1 << cols) - 1
        r = self._rgb(RGB_GET_LED_IDX, row, mask & 0xFF, (mask >> 8) & 0xFF, (mask >> 16) & 0xFF)
        return list(r[3 : 3 + cols])

    def led_map(self, rows: int, cols: int) -> list[list[int]]:
        return [self.led_map_row(r, cols) for r in range(rows)]

    def per_key_mode(self) -> int:
        return self._rgb(PER_KEY_RGB_GET_TYPE)[3]

    def set_per_key_mode(self, mode: int) -> None:
        self._rgb(PER_KEY_RGB_SET_TYPE, mode)

    def per_key_colors(self, count: int) -> list[tuple[int, int, int]]:
        out: list[tuple[int, int, int]] = []
        start = 0
        while start < count:
            n = min(9, count - start)
            r = self._rgb(PER_KEY_RGB_GET_COLOR, start, n)
            for i in range(n):
                out.append((r[3 + i * 3], r[4 + i * 3], r[5 + i * 3]))
            start += n
        return out

    def set_per_key_colors(self, start: int, colors: list[tuple[int, int, int]]) -> None:
        i = 0
        while i < len(colors):
            chunk = colors[i : i + 9]
            payload: list[int] = []
            for h, s, v in chunk:
                payload += [h, s, v]
            self._rgb(PER_KEY_RGB_SET_COLOR, start + i, len(chunk), *payload)
            i += len(chunk)

    def mixed_info(self) -> tuple[int, int]:
        r = self._rgb(MIXED_EFFECT_RGB_GET_INFO)
        return r[3], r[4]

    def mixed_regions(self, count: int) -> list[int]:
        out: list[int] = []
        start = 0
        while start < count:
            n = min(29, count - start)
            r = self._rgb(MIXED_EFFECT_RGB_GET_REGIONS, start, n)
            out += list(r[3 : 3 + n])
            start += n
        return out

    def set_mixed_regions(self, start: int, regions: list[int]) -> None:
        i = 0
        while i < len(regions):
            chunk = regions[i : i + 28]
            self._rgb(MIXED_EFFECT_RGB_SET_REGIONS, start + i, len(chunk), *chunk)
            i += len(chunk)

    def mixed_effects(self, region: int, count: int) -> list[MixedEffect]:
        out: list[MixedEffect] = []
        start = 0
        while start < count:
            n = min(3, count - start)
            r = self._rgb(MIXED_EFFECT_RGB_GET_EFFECT_LIST, region, start, n)
            for i in range(n):
                out.append(MixedEffect.unpack(bytes(r[3 + i * 8 : 11 + i * 8])))
            start += n
        return out

    def set_mixed_effects(self, region: int, start: int, effects: list[MixedEffect]) -> None:
        i = 0
        while i < len(effects):
            chunk = effects[i : i + 3]
            payload = b"".join(e.pack() for e in chunk)
            self._rgb(MIXED_EFFECT_RGB_SET_EFFECT_LIST, region, start + i, len(chunk), *payload)
            i += len(chunk)


def report_rate_hz(divider: int) -> int:
    return 8000 >> divider
