# SPDX-License-Identifier: GPL-3.0-only
"""In-process stand-in for a Keychron V6 8K speaking VIA and Keychron raw HID.

Byte layouts mirror the firmware handlers so the app's encoders and decoders
are tested against the same offsets the keyboard uses.
"""

from __future__ import annotations

import collections
import struct

ROWS, COLS, LAYERS, ENCODERS = 6, 21, 4, 1
LEDS = 108
MACRO_SIZE = 512
MACRO_COUNT = 16


class FakeKeyboard:
    def __init__(self, keychron: bool = True, rgb: bool = True, snap: bool = True):
        self.keychron = keychron
        self.rgb = rgb
        self.snap = snap
        self.keymap = bytearray(LAYERS * ROWS * COLS * 2)
        for i in range(0, len(self.keymap), 2):
            self.keymap[i + 1] = 0x04  # KC_A everywhere
        self.encoders = [[[0x00AA, 0x00AB] for _ in range(ENCODERS)] for _ in range(LAYERS)]
        self.macros = bytearray(MACRO_SIZE)
        self.layout_options = 0
        self.custom = {(3, 1): [200], (3, 2): [1], (3, 3): [127], (3, 4): [10, 255]}
        self.matrix = [0] * ROWS
        self.debounce = (4, 5)
        self.report_div = 0
        self.nkro_bits = 0b101  # on, adaptive
        self.snap_pairs = [[0, 0, 0] for _ in range(20)]
        self.indicators = [0x03, 0x00, 0, 0, 255]
        self.per_key_mode = 0
        self.per_key = [[0, 0, 0] for _ in range(LEDS)]
        self.regions = [0] * LEDS
        self.effects = [[[1, 0, 255, 127, 5000] for _ in range(5)] for _ in range(2)]
        self.default_layer = 2
        self.active_layer = 2
        self.writes = collections.Counter()
        self.storage_ops = 0
        self.outbox: collections.deque[bytes] = collections.deque()
        self.drop_next = 0
        self.unsolicited_before_reply: list[bytes] = []
        self.closed = False

    # --- transport interface -------------------------------------------
    def write(self, data: bytes) -> None:
        assert len(data) == 32
        req = bytearray(data)
        if self.drop_next:
            self.drop_next -= 1
            return
        for extra in self.unsolicited_before_reply:
            self.outbox.append(extra)
        self.unsolicited_before_reply = []
        self.writes[req[0]] += 1
        self.outbox.append(bytes(self.handle(req)))

    def read(self, timeout_ms: int) -> bytes | None:
        if self.outbox:
            return self.outbox.popleft()
        return None

    def close(self) -> None:
        self.closed = True

    def push_event(self, report: bytes) -> None:
        self.outbox.append(bytes(report) + bytes(32 - len(report)))

    # --- handlers ----------------------------------------------------------
    def handle(self, d: bytearray) -> bytearray:
        cmd = d[0]
        if cmd == 0x01:
            d[1], d[2] = 0x00, 0x0C
        elif cmd == 0x02:
            vid = d[1]
            if vid == 0x01:
                d[2:6] = (123456).to_bytes(4, "big")
            elif vid == 0x02:
                d[2:6] = self.layout_options.to_bytes(4, "big")
            elif vid == 0x03:
                offset = d[2]
                i = 3
                for row in range(offset, min(ROWS, offset + 28 // 3)):
                    d[i : i + 3] = self.matrix[row].to_bytes(3, "big")
                    i += 3
            elif vid == 0x04:
                d[2:6] = (1).to_bytes(4, "big")
            else:
                d[0] = 0xFF
        elif cmd == 0x03:
            if d[1] == 0x02:
                self.layout_options = int.from_bytes(d[2:6], "big")
            elif d[1] != 0x05:
                d[0] = 0xFF
        elif cmd == 0x04:
            idx = ((d[1] * ROWS + d[2]) * COLS + d[3]) * 2
            d[4], d[5] = self.keymap[idx], self.keymap[idx + 1]
        elif cmd == 0x05:
            idx = ((d[1] * ROWS + d[2]) * COLS + d[3]) * 2
            self.keymap[idx], self.keymap[idx + 1] = d[4], d[5]
            self.storage_ops += 1
        elif cmd == 0x06:
            self.keymap = bytearray(len(self.keymap))
            self.storage_ops += 1
        elif cmd == 0x07:
            self.custom[(d[1], d[2])] = list(d[3 : 3 + len(self.custom.get((d[1], d[2]), [0]))])
        elif cmd == 0x08:
            value = self.custom.get((d[1], d[2]))
            if value is None:
                d[0] = 0xFF
            else:
                d[3 : 3 + len(value)] = bytes(value)
        elif cmd == 0x09:
            self.storage_ops += 1
        elif cmd == 0x0C:
            d[1] = MACRO_COUNT
        elif cmd == 0x0D:
            d[1], d[2] = MACRO_SIZE >> 8, MACRO_SIZE & 0xFF
        elif cmd == 0x0E:
            off = (d[1] << 8) | d[2]
            size = d[3]
            d[4 : 4 + size] = self.macros[off : off + size]
        elif cmd == 0x0F:
            off = (d[1] << 8) | d[2]
            size = d[3]
            self.macros[off : off + size] = d[4 : 4 + size]
            self.storage_ops += 1
        elif cmd == 0x10:
            self.macros = bytearray(MACRO_SIZE)
        elif cmd == 0x11:
            d[1] = LAYERS
        elif cmd == 0x12:
            off = (d[1] << 8) | d[2]
            size = d[3]
            d[4 : 4 + size] = self.keymap[off : off + size]
        elif cmd == 0x13:
            off = (d[1] << 8) | d[2]
            size = d[3]
            self.keymap[off : off + size] = d[4 : 4 + size]
            self.storage_ops += 1
        elif cmd == 0x14:
            kc = self.encoders[d[1]][d[2]][d[3]]
            d[4], d[5] = kc >> 8, kc & 0xFF
        elif cmd == 0x15:
            self.encoders[d[1]][d[2]][d[3]] = (d[4] << 8) | d[5]
            self.storage_ops += 1
        elif self.keychron and cmd == 0xA0:
            d[1], d[2], d[3] = 2, 0, 2
        elif self.keychron and cmd == 0xA1:
            text = b"v1.1.0 Dec 01 2026"
            d[1 : 1 + len(text)] = text
        elif self.keychron and cmd == 0xA2:
            d[1] = 0x01 | 0x10 | 0x20 | (0x40 if self.snap else 0) | (0x80 if self.rgb else 0)
            d[2] = 0x03
        elif self.keychron and cmd == 0xA3:
            d[1], d[2] = self.default_layer, self.active_layer
        elif self.keychron and cmd == 0xA7:
            self.misc(d)
        elif self.keychron and self.rgb and cmd == 0xA8:
            self.rgb_cmd(d)
        else:
            d[0] = 0xFF
        return d

    def misc(self, d: bytearray) -> None:
        sub = d[1]
        if sub == 0x01:
            d[2] = 0
            d[3], d[4] = 0x02, 0x00
            d[5] = 0x01 | 0x02 | 0x04 | (0x08 if self.snap else 0) | 0x20 | 0x40 | 0x80
        elif sub == 0x02:
            mcu = b"AT32F405"
            d[2] = 0
            d[3] = 1
            d[4] = len(mcu)
            d[5 : 5 + len(mcu)] = mcu
            i = 5 + len(mcu)
            d[i], d[i + 1], d[i + 2] = 2, 1, 0
        elif sub == 0x03:
            d[3] = 0
            d[2] = 0
        elif sub == 0x05:
            d[2], d[3], d[4], d[5] = 0, 1, self.debounce[0], self.debounce[1]
        elif sub == 0x06:
            if d[2] < 7:
                self.debounce = (d[2], d[3])
                d[2] = 0
                self.storage_ops += 1
            else:
                d[2] = 1
        elif self.snap and sub == 0x07:
            d[3] = len(self.snap_pairs)
            d[2] = 0
        elif self.snap and sub == 0x08:
            start, count = d[2], d[3]
            if count > 9:
                d[2] = 1
                return
            for i in range(count):
                d[3 + i * 3 : 6 + i * 3] = bytes(self.snap_pairs[start + i])
            d[2] = 0
        elif self.snap and sub == 0x09:
            start, count = d[2], d[3]
            for i in range(count):
                self.snap_pairs[start + i] = list(d[4 + i * 3 : 7 + i * 3])
            d[2] = 0
        elif self.snap and sub == 0x0A:
            self.storage_ops += 1
            d[2] = 0
        elif sub == 0x0D:
            d[3], d[4] = self.report_div, 0x7F
            d[2] = 0
        elif sub == 0x0E:
            if d[2] > 6:
                d[2] = 1
            else:
                self.report_div = d[2]
                self.storage_ops += 1
                d[2] = 0
        elif sub == 0x12:
            d[2] = 0
            d[3] = self.nkro_bits
        elif sub == 0x13:
            d[2] = 1  # adaptive NKRO builds refuse
        else:
            d[0] = 0xFF
            d[1] = 0

    def rgb_cmd(self, d: bytearray) -> None:
        sub = d[1]
        ok = True
        if sub == 0x01:
            d[3], d[4] = 0x01, 0x00
        elif sub == 0x02:
            self.storage_ops += 1
        elif sub == 0x03:
            d[3 : 8] = bytes(self.indicators)
        elif sub == 0x04:
            self.indicators = [self.indicators[0], d[2], d[3], d[4], max(128, d[5])]
        elif sub == 0x05:
            d[3] = LEDS
        elif sub == 0x06:
            row = d[2]
            for c in range(COLS):
                idx = row * COLS + c
                d[3 + c] = idx if idx < LEDS else 0xFF
        elif sub == 0x07:
            d[3] = self.per_key_mode
        elif sub == 0x08:
            if d[2] >= 5:
                ok = False
            else:
                self.per_key_mode = d[2]
        elif sub == 0x09:
            start, count = d[2], d[3]
            if count > 9:
                ok = False
            else:
                for i in range(count):
                    d[3 + i * 3 : 6 + i * 3] = bytes(self.per_key[start + i])
        elif sub == 0x0A:
            start, count = d[2], d[3]
            if count > 9:
                ok = False
            else:
                for i in range(count):
                    self.per_key[start + i] = list(d[4 + i * 3 : 7 + i * 3])
        elif sub == 0x0B:
            d[3], d[4] = 2, 5
        elif sub == 0x0C:
            start, count = d[2], d[3]
            if count > 29:
                ok = False
            else:
                d[3 : 3 + count] = bytes(self.regions[start : start + count])
        elif sub == 0x0D:
            start, count = d[2], d[3]
            if count > 28:
                ok = False
            else:
                self.regions[start : start + count] = list(d[4 : 4 + count])
        elif sub == 0x0E:
            region, start, count = d[2], d[3], d[4]
            for i in range(count):
                e = self.effects[region][start + i]
                d[3 + i * 8 : 7 + i * 8] = bytes(e[:4])
                d[7 + i * 8 : 11 + i * 8] = struct.pack("<I", e[4])
        elif sub == 0x0F:
            region, start, count = d[2], d[3], d[4]
            for i in range(count):
                b = d[5 + i * 8 : 13 + i * 8]
                self.effects[region][start + i] = [b[0], b[1], b[2], b[3], struct.unpack("<I", bytes(b[4:8]))[0]]
        else:
            d[0] = 0xFF
            return
        d[2] = 0 if ok else 1

    # --- helpers -------------------------------------------------------------
    def key(self, layer: int, row: int, col: int) -> int:
        idx = ((layer * ROWS + row) * COLS + col) * 2
        return (self.keymap[idx] << 8) | self.keymap[idx + 1]
