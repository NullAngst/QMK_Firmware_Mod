# SPDX-License-Identifier: GPL-3.0-only
"""Everything the app read from a board, kept as the mirror for write skipping."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..device.keychron import IndicatorConfig, KeychronInfo, LayerState, MixedEffect, SnapPair


@dataclass
class KeychronState:
    debounce: tuple[int, int] | None = None
    report_rate: int | None = None  # divider
    report_mask: int = 0x7F
    nkro: dict | None = None
    snap_pairs: list[SnapPair] | None = None
    indicators: IndicatorConfig | None = None
    led_count: int = 0
    led_map: list[list[int]] = field(default_factory=list)  # [row][col] -> LED index or 0xFF
    per_key_mode: int | None = None
    per_key_colors: list[tuple[int, int, int]] | None = None
    mixed_regions_count: int = 0
    mixed_effects_per_region: int = 0
    mixed_regions: list[int] | None = None
    mixed_effects: list[list[MixedEffect]] | None = None
    layer: LayerState | None = None


@dataclass
class BoardState:
    device_key: str
    name: str
    vid: int
    pid: int
    via_protocol: int = 0
    via_firmware_version: int = 0
    layers: int = 0
    rows: int = 0
    cols: int = 0
    encoders: int = 0
    keymap: list[list[list[int]]] = field(default_factory=list)
    encoder_map: list[list[list[int]]] = field(default_factory=list)  # [layer][enc] = [ccw, cw]
    macro_count: int = 0
    macro_size: int = 0
    macro_buffer: bytes = b""
    layout_options: int = 0
    lighting: dict[str, list[int]] = field(default_factory=dict)  # "channel:value" -> bytes
    keychron_info: KeychronInfo | None = None
    keychron: KeychronState = field(default_factory=KeychronState)
    eeprom_reset_supported: bool = False

    def led_for(self, row: int, col: int) -> int | None:
        m = self.keychron.led_map
        if row < len(m) and col < len(m[row]):
            idx = m[row][col]
            return None if idx == 0xFF else idx
        return None

    def keymap_bytes(self) -> bytes:
        out = bytearray()
        for layer in self.keymap:
            for row in layer:
                for kc in row:
                    out += bytes([(kc >> 8) & 0xFF, kc & 0xFF])
        return bytes(out)
