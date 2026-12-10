# SPDX-License-Identifier: GPL-3.0-only
"""An open board: transport, session, clients and the state read from it.

Everything here runs on the device worker thread.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from ..model.state import BoardState, KeychronState
from . import keychron as kcmod
from . import via as viamod
from .hid_transport import DeviceInfo, Transport
from .keychron import KeychronClient
from .session import Session, Unsupported
from .via import Geometry, ViaClient

log = logging.getLogger(__name__)


class Connection:
    def __init__(
        self,
        info: DeviceInfo,
        transport: Transport,
        on_event: Callable[[bytes], None] | None = None,
        on_traffic: Callable[[str, bytes], None] | None = None,
    ):
        self.info = info
        self.transport = transport
        self.session = Session(transport, on_event=on_event, on_traffic=on_traffic)
        self.via = ViaClient(self.session)
        self.kc = KeychronClient(self.session)
        self.state: BoardState | None = None

    def close(self) -> None:
        self.transport.close()

    def load(self, rows: int, cols: int, encoders: int, name: str) -> BoardState:
        """Read everything the app shows. rows/cols/encoders come from the definition."""
        via, kc = self.via, self.kc
        st = BoardState(device_key=self.info.key, name=name, vid=self.info.vid, pid=self.info.pid)
        st.via_protocol = via.protocol_version()
        try:
            st.via_firmware_version = via.firmware_version()
        except Unsupported:
            pass
        st.layers = via.layer_count()
        st.rows, st.cols, st.encoders = rows, cols, encoders
        geo = Geometry(st.layers, rows, cols, encoders)
        st.keymap = via.read_keymap(geo)
        st.encoder_map = []
        for layer in range(st.layers):
            per_layer = []
            for idx in range(encoders):
                try:
                    per_layer.append([via.get_encoder(layer, idx, False), via.get_encoder(layer, idx, True)])
                except Unsupported:
                    per_layer.append([0, 0])
            st.encoder_map.append(per_layer)
        try:
            st.macro_count = via.macro_count()
            st.macro_size = via.macro_buffer_size()
            st.macro_buffer = via.read_macro_buffer(st.macro_size)
        except Unsupported:
            st.macro_count = st.macro_size = 0
        try:
            st.layout_options = via.layout_options()
        except Unsupported:
            pass
        st.keychron_info = kc.probe()
        if st.keychron_info is not None:
            st.keychron = self._load_keychron(st, rows, cols)
        return st

    def load_lighting(self, st: BoardState, controls: list[tuple[int, int, int]]) -> None:
        """Read VIA custom values. controls: (channel, value_id, length)."""
        for channel, value_id, length in controls:
            key = f"{channel}:{value_id}"
            try:
                st.lighting[key] = list(self.via.get_custom(channel, value_id, length))
            except Unsupported:
                pass

    def _load_keychron(self, st: BoardState, rows: int, cols: int) -> KeychronState:
        info = st.keychron_info
        kc = self.kc
        out = KeychronState()
        assert info is not None

        def attempt(fn):
            try:
                return fn()
            except (Unsupported, kcmod.CommandFailed) as exc:
                log.info("keychron read skipped: %s", exc)
                return None

        if info.has(kcmod.FEATURE_DEFAULT_LAYER):
            out.layer = attempt(kc.layer_state)
        if info.misc(kcmod.MISC_DEBOUNCE):
            out.debounce = attempt(kc.debounce)
        if info.misc(kcmod.MISC_REPORT_RATE):
            rr = attempt(kc.report_rate)
            if rr is not None:
                out.report_rate, out.report_mask = rr
        if info.misc(kcmod.MISC_NKRO):
            out.nkro = attempt(kc.nkro)
        if info.misc(kcmod.MISC_SNAP_CLICK):
            out.snap_pairs = attempt(kc.snap_click_pairs)
        if info.has(kcmod.FEATURE_KEYCHRON_RGB):
            out.indicators = attempt(kc.indicators)
            out.led_count = attempt(kc.led_count) or 0
            out.led_map = attempt(lambda: kc.led_map(rows, cols)) or []
            out.per_key_mode = attempt(kc.per_key_mode)
            if out.led_count:
                out.per_key_colors = attempt(lambda: kc.per_key_colors(out.led_count))
            info_mix = attempt(kc.mixed_info)
            if info_mix and out.led_count:
                out.mixed_regions_count, out.mixed_effects_per_region = info_mix
                out.mixed_regions = attempt(lambda: kc.mixed_regions(out.led_count))
                effects = []
                for region in range(out.mixed_regions_count):
                    lst = attempt(lambda r=region: kc.mixed_effects(r, out.mixed_effects_per_region))
                    if lst is None:
                        effects = None
                        break
                    effects.append(lst)
                out.mixed_effects = effects
        return out


def lighting_controls(menus: list) -> list[tuple[int, int, int]]:
    """(channel, value_id, length) for every control in a VIA menu tree."""
    out: list[tuple[int, int, int]] = []

    def walk(items):
        for item in items or []:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            kind = item.get("type")
            if kind and isinstance(content, list) and len(content) >= 3 and isinstance(content[0], str):
                length = 2 if kind == "color" else 1
                if kind == "range" and max(item.get("options", [0, 255])) > 255:
                    length = 2
                out.append((int(content[1]), int(content[2]), length))
            elif isinstance(content, list):
                walk(content)

    walk(menus)
    return out


__all__ = ["Connection", "lighting_controls", "viamod"]
