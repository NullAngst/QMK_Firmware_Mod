# SPDX-License-Identifier: GPL-3.0-only
"""Write only what changed.

The board keeps its settings in flash through a wear-levelling layer. Every
function here compares against the mirror (the last values read or written)
and sends nothing when the value already matches.
"""

from __future__ import annotations

import logging

from ..model.state import BoardState
from .connection import Connection
from .via import BUFFER_CHUNK

log = logging.getLogger(__name__)


def set_key(conn: Connection, layer: int, row: int, col: int, keycode: int) -> bool:
    st = conn.state
    assert st is not None
    if st.keymap[layer][row][col] == keycode:
        return False
    conn.via.set_keycode(layer, row, col, keycode)
    st.keymap[layer][row][col] = keycode
    return True


def set_encoder(conn: Connection, layer: int, index: int, clockwise: bool, keycode: int) -> bool:
    st = conn.state
    assert st is not None
    slot = 1 if clockwise else 0
    if st.encoder_map[layer][index][slot] == keycode:
        return False
    conn.via.set_encoder(layer, index, clockwise, keycode)
    st.encoder_map[layer][index][slot] = keycode
    return True


def apply_keymap(conn: Connection, desired: list[list[list[int]]]) -> int:
    """Write changed keys. Runs of changes go out as buffer writes."""
    st = conn.state
    assert st is not None
    cols, rows = st.cols, st.rows
    current = st.keymap_bytes()
    flat = bytearray()
    for layer in desired:
        for row in layer:
            for kc in row:
                flat += bytes([(kc >> 8) & 0xFF, kc & 0xFF])
    target = bytes(flat)
    if len(target) != len(current):
        raise ValueError("keymap size mismatch")
    writes = 0
    i = 0
    while i < len(target):
        if target[i : i + 2] == current[i : i + 2]:
            i += 2
            continue
        start = i
        end = i
        # extend the run while keys differ, up to one buffer chunk
        while end < len(target) and end - start < BUFFER_CHUNK and target[end : end + 2] != current[end : end + 2]:
            end += 2
        if end - start == 2:
            idx = start // 2
            layer, rem = divmod(idx, rows * cols)
            row, col = divmod(rem, cols)
            conn.via.set_keycode(layer, row, col, (target[start] << 8) | target[start + 1])
        else:
            conn.via.write_keymap_range(start, target[start:end])
        writes += 1
        i = end
    for li, layer in enumerate(desired):
        for ri, row in enumerate(layer):
            st.keymap[li][ri] = list(row)
    return writes


def apply_encoders(conn: Connection, desired: list[list[list[int]]]) -> int:
    writes = 0
    for li, layer in enumerate(desired):
        for ei, (ccw, cw) in enumerate(layer):
            writes += set_encoder(conn, li, ei, False, ccw)
            writes += set_encoder(conn, li, ei, True, cw)
    return writes


def apply_macros(conn: Connection, buffer: bytes) -> bool:
    st = conn.state
    assert st is not None
    if len(buffer) != st.macro_size:
        raise ValueError("macro buffer size mismatch")
    if buffer == st.macro_buffer:
        return False
    conn.via.write_macro_buffer(buffer)
    st.macro_buffer = buffer
    return True


def set_lighting(conn: Connection, channel: int, value_id: int, data: list[int]) -> bool:
    """Set a VIA custom value in RAM only; call save_lighting to persist."""
    st = conn.state
    assert st is not None
    key = f"{channel}:{value_id}"
    if st.lighting.get(key) == list(data):
        return False
    conn.via.set_custom(channel, value_id, data)
    st.lighting[key] = list(data)
    return True


def apply_state(conn: Connection, desired: BoardState) -> int:
    """Bring the board to `desired`, writing only differences. Returns write count."""
    st = conn.state
    assert st is not None
    writes = apply_keymap(conn, desired.keymap)
    writes += apply_encoders(conn, desired.encoder_map)
    if desired.macro_size and desired.macro_buffer != st.macro_buffer:
        writes += apply_macros(conn, desired.macro_buffer)
    if desired.layout_options != st.layout_options:
        conn.via.set_layout_options(desired.layout_options)
        st.layout_options = desired.layout_options
        writes += 1
    channels = set()
    for key, value in desired.lighting.items():
        channel, value_id = (int(x) for x in key.split(":"))
        if set_lighting(conn, channel, value_id, value):
            channels.add(channel)
    for channel in channels:
        conn.via.save_custom(channel)
        writes += 1
    writes += apply_keychron(conn, desired)
    return writes


def apply_keychron(conn: Connection, desired: BoardState) -> int:
    st = conn.state
    assert st is not None
    cur, want = st.keychron, desired.keychron
    kc = conn.kc
    writes = 0
    if want.debounce is not None and want.debounce != cur.debounce:
        kc.set_debounce(*want.debounce)
        cur.debounce = want.debounce
        writes += 1
    if want.report_rate is not None and want.report_rate != cur.report_rate:
        kc.set_report_rate(want.report_rate)
        cur.report_rate = want.report_rate
        writes += 1
    if (
        want.nkro is not None
        and cur.nkro is not None
        and cur.nkro.get("switchable")
        and want.nkro.get("enabled") != cur.nkro.get("enabled")
    ):
        kc.set_nkro(bool(want.nkro.get("enabled")))
        cur.nkro = dict(want.nkro)
        writes += 1
    if want.snap_pairs is not None and cur.snap_pairs is not None and want.snap_pairs != cur.snap_pairs:
        kc.set_snap_click_pairs(0, want.snap_pairs)
        kc.save_snap_click()
        cur.snap_pairs = list(want.snap_pairs)
        writes += 1
    rgb_dirty = False
    if want.indicators is not None and want.indicators != cur.indicators:
        i = want.indicators
        kc.set_indicators(i.disabled, i.hue, i.sat, i.val)
        cur.indicators = i
        rgb_dirty = True
    if want.per_key_mode is not None and want.per_key_mode != cur.per_key_mode:
        kc.set_per_key_mode(want.per_key_mode)
        cur.per_key_mode = want.per_key_mode
        rgb_dirty = True
    if want.per_key_colors is not None and cur.per_key_colors is not None:
        rgb_dirty |= apply_per_key_colors(conn, want.per_key_colors)
    if want.mixed_regions is not None and cur.mixed_regions is not None and want.mixed_regions != cur.mixed_regions:
        kc.set_mixed_regions(0, want.mixed_regions)
        cur.mixed_regions = list(want.mixed_regions)
        rgb_dirty = True
    if want.mixed_effects is not None and cur.mixed_effects is not None:
        for region, effects in enumerate(want.mixed_effects):
            if region < len(cur.mixed_effects) and effects != cur.mixed_effects[region]:
                kc.set_mixed_effects(region, 0, effects)
                cur.mixed_effects[region] = list(effects)
                rgb_dirty = True
    if rgb_dirty:
        kc.rgb_save()
        writes += 1
    return writes


def apply_per_key_colors(conn: Connection, colors: list[tuple[int, int, int]]) -> bool:
    """Send changed per-key colors to RAM. Returns True if anything changed."""
    st = conn.state
    assert st is not None
    cur = st.keychron.per_key_colors
    assert cur is not None
    changed = False
    i = 0
    while i < len(colors):
        if i < len(cur) and tuple(colors[i]) == tuple(cur[i]):
            i += 1
            continue
        start = i
        while i < len(colors) and i - start < 9 and not (i < len(cur) and tuple(colors[i]) == tuple(cur[i])):
            i += 1
        conn.kc.set_per_key_colors(start, [tuple(c) for c in colors[start:i]])  # type: ignore[misc]
        for j in range(start, i):
            cur[j] = tuple(colors[j])  # type: ignore[assignment]
        changed = True
    return changed
