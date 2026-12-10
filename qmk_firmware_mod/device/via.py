# SPDX-License-Identifier: GPL-3.0-only
"""VIA protocol commands, as implemented in QMK's quantum/via.c.

Byte 0 is the command, replies echo it, 16-bit values are big-endian.
"""

from __future__ import annotations

from dataclasses import dataclass

from .session import Session, Unsupported

GET_PROTOCOL_VERSION = 0x01
GET_KEYBOARD_VALUE = 0x02
SET_KEYBOARD_VALUE = 0x03
DYNAMIC_KEYMAP_GET_KEYCODE = 0x04
DYNAMIC_KEYMAP_SET_KEYCODE = 0x05
DYNAMIC_KEYMAP_RESET = 0x06
CUSTOM_SET_VALUE = 0x07
CUSTOM_GET_VALUE = 0x08
CUSTOM_SAVE = 0x09
EEPROM_RESET = 0x0A
BOOTLOADER_JUMP = 0x0B
MACRO_GET_COUNT = 0x0C
MACRO_GET_BUFFER_SIZE = 0x0D
MACRO_GET_BUFFER = 0x0E
MACRO_SET_BUFFER = 0x0F
MACRO_RESET = 0x10
GET_LAYER_COUNT = 0x11
KEYMAP_GET_BUFFER = 0x12
KEYMAP_SET_BUFFER = 0x13
ENCODER_GET_KEYCODE = 0x14
ENCODER_SET_KEYCODE = 0x15

# Keyboard value IDs (0x02 / 0x03)
VALUE_UPTIME = 0x01
VALUE_LAYOUT_OPTIONS = 0x02
VALUE_SWITCH_MATRIX_STATE = 0x03
VALUE_FIRMWARE_VERSION = 0x04
VALUE_DEVICE_INDICATION = 0x05

# Custom value channels
CHANNEL_CUSTOM = 0
CHANNEL_BACKLIGHT = 1
CHANNEL_RGBLIGHT = 2
CHANNEL_RGB_MATRIX = 3
CHANNEL_AUDIO = 4
CHANNEL_LED_MATRIX = 5

RGB_MATRIX_BRIGHTNESS = 1
RGB_MATRIX_EFFECT = 2
RGB_MATRIX_EFFECT_SPEED = 3
RGB_MATRIX_COLOR = 4

BUFFER_CHUNK = 28


def u16(hi: int, lo: int) -> int:
    return (hi << 8) | lo


def split16(value: int) -> tuple[int, int]:
    return (value >> 8) & 0xFF, value & 0xFF


@dataclass
class Geometry:
    layers: int
    rows: int
    cols: int
    encoders: int = 0


class ViaClient:
    def __init__(self, session: Session):
        self.s = session

    # --- basics -------------------------------------------------------
    def protocol_version(self) -> int:
        r = self.s.request([GET_PROTOCOL_VERSION])
        return u16(r[1], r[2])

    def _get_value32(self, value_id: int) -> int:
        r = self.s.request([GET_KEYBOARD_VALUE, value_id])
        return int.from_bytes(r[2:6], "big")

    def uptime_ms(self) -> int:
        return self._get_value32(VALUE_UPTIME)

    def layout_options(self) -> int:
        return self._get_value32(VALUE_LAYOUT_OPTIONS)

    def set_layout_options(self, value: int) -> None:
        self.s.request([SET_KEYBOARD_VALUE, VALUE_LAYOUT_OPTIONS, *value.to_bytes(4, "big")])

    def firmware_version(self) -> int:
        return self._get_value32(VALUE_FIRMWARE_VERSION)

    def identify(self, times: int = 3) -> None:
        """Flash the board's lights so the user can tell which one it is."""
        self.s.request([SET_KEYBOARD_VALUE, VALUE_DEVICE_INDICATION, times & 0xFF])

    def matrix_state(self, rows: int, cols: int) -> list[list[bool]]:
        """Current switch matrix, row by row."""
        bytes_per_row = (cols + 7) // 8
        rows_per_read = BUFFER_CHUNK // bytes_per_row
        result: list[list[bool]] = []
        offset = 0
        while offset < rows:
            r = self.s.request([GET_KEYBOARD_VALUE, VALUE_SWITCH_MATRIX_STATE, offset])
            i = 3  # packet: [cmd, value id, offset, rows...]
            for _ in range(min(rows_per_read, rows - offset)):
                value = int.from_bytes(r[i : i + bytes_per_row], "big")
                i += bytes_per_row
                result.append([bool(value & (1 << c)) for c in range(cols)])
            offset += rows_per_read
        return result

    # --- keymap -------------------------------------------------------
    def layer_count(self) -> int:
        return self.s.request([GET_LAYER_COUNT])[1]

    def get_keycode(self, layer: int, row: int, col: int) -> int:
        r = self.s.request([DYNAMIC_KEYMAP_GET_KEYCODE, layer, row, col])
        return u16(r[4], r[5])

    def set_keycode(self, layer: int, row: int, col: int, keycode: int) -> None:
        self.s.request([DYNAMIC_KEYMAP_SET_KEYCODE, layer, row, col, *split16(keycode)])

    def reset_keymap(self) -> None:
        self.s.request([DYNAMIC_KEYMAP_RESET])

    def read_keymap(self, geo: Geometry) -> list[list[list[int]]]:
        """Whole keymap as [layer][row][col], read with buffer commands."""
        total = geo.layers * geo.rows * geo.cols * 2
        raw = self._read_buffer(KEYMAP_GET_BUFFER, total)
        values = [u16(raw[i], raw[i + 1]) for i in range(0, total, 2)]
        out = []
        idx = 0
        for _layer in range(geo.layers):
            rows = []
            for _row in range(geo.rows):
                rows.append(values[idx : idx + geo.cols])
                idx += geo.cols
            out.append(rows)
        return out

    def write_keymap_range(self, offset: int, data: bytes) -> None:
        self._write_buffer(KEYMAP_SET_BUFFER, offset, data)

    def get_encoder(self, layer: int, index: int, clockwise: bool) -> int:
        r = self.s.request([ENCODER_GET_KEYCODE, layer, index, 1 if clockwise else 0])
        return u16(r[4], r[5])

    def set_encoder(self, layer: int, index: int, clockwise: bool, keycode: int) -> None:
        self.s.request(
            [ENCODER_SET_KEYCODE, layer, index, 1 if clockwise else 0, *split16(keycode)]
        )

    # --- macros -------------------------------------------------------
    def macro_count(self) -> int:
        return self.s.request([MACRO_GET_COUNT])[1]

    def macro_buffer_size(self) -> int:
        r = self.s.request([MACRO_GET_BUFFER_SIZE])
        return u16(r[1], r[2])

    def read_macro_buffer(self, size: int | None = None) -> bytes:
        if size is None:
            size = self.macro_buffer_size()
        return self._read_buffer(MACRO_GET_BUFFER, size)

    def write_macro_buffer(self, data: bytes) -> None:
        """Write the buffer front to back. The final chunk holds the last byte,
        which the firmware checks to know a write finished."""
        self._write_buffer(MACRO_SET_BUFFER, 0, data)

    def reset_macros(self) -> None:
        self.s.request([MACRO_RESET])

    # --- custom values (lighting) -------------------------------------
    def get_custom(self, channel: int, value_id: int, length: int = 1) -> bytes:
        r = self.s.request([CUSTOM_GET_VALUE, channel, value_id])
        return bytes(r[3 : 3 + length])

    def set_custom(self, channel: int, value_id: int, data: bytes | list[int]) -> None:
        self.s.request([CUSTOM_SET_VALUE, channel, value_id, *bytes(data)])

    def save_custom(self, channel: int) -> None:
        self.s.request([CUSTOM_SAVE, channel])

    # --- optional commands --------------------------------------------
    def supports(self, command: int) -> bool:
        """Probe a command that may be compiled out. Only safe for commands
        with no side effect when sent without arguments, so only used for
        reads."""
        try:
            self.s.request([command])
        except Unsupported:
            return False
        return True

    # --- buffer helpers -----------------------------------------------
    def _read_buffer(self, command: int, total: int) -> bytes:
        out = bytearray()
        offset = 0
        while offset < total:
            size = min(BUFFER_CHUNK, total - offset)
            hi, lo = split16(offset)
            r = self.s.request([command, hi, lo, size])
            out += r[4 : 4 + size]
            offset += size
        return bytes(out)

    def _write_buffer(self, command: int, start: int, data: bytes) -> None:
        offset = 0
        while offset < len(data):
            chunk = data[offset : offset + BUFFER_CHUNK]
            hi, lo = split16(start + offset)
            self.s.request([command, hi, lo, len(chunk), *chunk])
            offset += len(chunk)
