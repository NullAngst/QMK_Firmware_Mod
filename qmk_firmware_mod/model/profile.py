# SPDX-License-Identifier: GPL-3.0-only
"""Profile JSON: the app's own save format for a board's whole live setup.

Also imports and exports the layout backup files VIA-style tools save, and
exports QMK keymap.json for the firmware workspace.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict
from pathlib import Path

from ..device.keychron import IndicatorConfig, MixedEffect, SnapPair
from .definitions import Definition
from .keycodes import KeycodeError, KeycodeTable
from .state import BoardState

FORMAT = "qmk_firmware_mod.profile"
VERSION = 1


class ProfileError(ValueError):
    pass


def to_profile(state: BoardState) -> dict:
    kc = state.keychron
    keychron: dict = {}
    if kc.debounce is not None:
        keychron["debounce"] = list(kc.debounce)
    if kc.report_rate is not None:
        keychron["report_rate"] = kc.report_rate
    if kc.nkro is not None:
        keychron["nkro"] = kc.nkro.get("enabled", False)
    if kc.snap_pairs is not None:
        keychron["snap_pairs"] = [[p.mode, p.key1, p.key2] for p in kc.snap_pairs]
    if kc.indicators is not None:
        i = kc.indicators
        keychron["indicators"] = {"disabled": i.disabled, "h": i.hue, "s": i.sat, "v": i.val}
    if kc.per_key_mode is not None:
        keychron["per_key_mode"] = kc.per_key_mode
    if kc.per_key_colors is not None:
        keychron["per_key_colors"] = [list(c) for c in kc.per_key_colors]
    if kc.mixed_regions is not None:
        keychron["mixed_regions"] = list(kc.mixed_regions)
    if kc.mixed_effects is not None:
        keychron["mixed_effects"] = [[asdict(e) for e in region] for region in kc.mixed_effects]
    return {
        "format": FORMAT,
        "version": VERSION,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "board": {"name": state.name, "vid": state.vid, "pid": state.pid, "key": state.device_key},
        "geometry": {"layers": state.layers, "rows": state.rows, "cols": state.cols, "encoders": state.encoders},
        "keymap": state.keymap,
        "encoders": state.encoder_map,
        "macro_count": state.macro_count,
        "macro_buffer": state.macro_buffer.rstrip(b"\x00").hex(),
        "layout_options": state.layout_options,
        "lighting": state.lighting,
        "keychron": keychron,
    }


def apply_profile(profile: dict, state: BoardState) -> BoardState:
    """Build the desired state: the live state with the profile's values on top."""
    if profile.get("format") != FORMAT:
        raise ProfileError("not a QMK_Firmware_Mod profile")
    board = profile.get("board", {})
    if board.get("vid") != state.vid or board.get("pid") != state.pid:
        raise ProfileError(
            f"profile is for {board.get('name', 'another board')} "
            f"({board.get('vid', 0):04X}:{board.get('pid', 0):04X})"
        )
    geo = profile.get("geometry", {})
    if (geo.get("rows"), geo.get("cols")) != (state.rows, state.cols):
        raise ProfileError("profile matrix size does not match this board")
    import copy

    desired = copy.deepcopy(state)
    layers = min(len(profile.get("keymap", [])), state.layers)
    for layer in range(layers):
        desired.keymap[layer] = [list(map(int, row)) for row in profile["keymap"][layer]]
    enc = profile.get("encoders", [])
    for layer in range(min(len(enc), state.layers)):
        for idx in range(min(len(enc[layer]), state.encoders)):
            desired.encoder_map[layer][idx] = [int(v) for v in enc[layer][idx]]
    if "macro_buffer" in profile and state.macro_size:
        raw = bytes.fromhex(profile["macro_buffer"])
        if len(raw) >= state.macro_size:
            raise ProfileError("profile macros do not fit this keyboard's buffer")
        desired.macro_buffer = raw + bytes(state.macro_size - len(raw))
    desired.layout_options = int(profile.get("layout_options", state.layout_options))
    for key, value in profile.get("lighting", {}).items():
        if key in desired.lighting:
            desired.lighting[key] = [int(v) for v in value]
    kc_prof = profile.get("keychron", {})
    kc = desired.keychron
    if "debounce" in kc_prof and kc.debounce is not None:
        kc.debounce = (int(kc_prof["debounce"][0]), int(kc_prof["debounce"][1]))
    if "report_rate" in kc_prof and kc.report_rate is not None:
        kc.report_rate = int(kc_prof["report_rate"])
    if "nkro" in kc_prof and kc.nkro is not None:
        kc.nkro = {**kc.nkro, "enabled": bool(kc_prof["nkro"])}
    if "snap_pairs" in kc_prof and kc.snap_pairs is not None:
        pairs = [SnapPair(*map(int, p)) for p in kc_prof["snap_pairs"]]
        kc.snap_pairs = pairs[: len(kc.snap_pairs)] + kc.snap_pairs[len(pairs):]
    if "indicators" in kc_prof and kc.indicators is not None:
        i = kc_prof["indicators"]
        kc.indicators = IndicatorConfig(kc.indicators.supported, int(i["disabled"]), int(i["h"]), int(i["s"]), int(i["v"]))
    if "per_key_mode" in kc_prof and kc.per_key_mode is not None:
        kc.per_key_mode = int(kc_prof["per_key_mode"])
    if "per_key_colors" in kc_prof and kc.per_key_colors is not None:
        colors = [tuple(map(int, c)) for c in kc_prof["per_key_colors"]]
        if len(colors) == len(kc.per_key_colors):
            kc.per_key_colors = colors  # type: ignore[assignment]
    if "mixed_regions" in kc_prof and kc.mixed_regions is not None:
        regions = [int(r) for r in kc_prof["mixed_regions"]]
        if len(regions) == len(kc.mixed_regions):
            kc.mixed_regions = regions
    if "mixed_effects" in kc_prof and kc.mixed_effects is not None:
        effects = [[MixedEffect(**e) for e in region] for region in kc_prof["mixed_effects"]]
        if len(effects) == len(kc.mixed_effects):
            kc.mixed_effects = effects
    return desired


def save(profile: dict, path: Path) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(profile, indent=1))
    tmp.replace(path)


def load(path: Path) -> dict:
    return json.loads(path.read_text())


# --- VIA-style layout backups -------------------------------------------

def export_via_backup(state: BoardState, table: KeycodeTable) -> dict:
    layers = []
    for layer in state.keymap:
        layers.append([table.to_c(kc) for row in layer for kc in row])
    encoders = [[[table.to_c(ccw), table.to_c(cw)] for ccw, cw in layer] for layer in state.encoder_map]
    return {
        "name": state.name,
        "vendorProductId": (state.vid << 16) | state.pid,
        "macros": [],
        "layers": layers,
        "encoders": encoders,
    }


def import_via_backup(data: dict, state: BoardState, table: KeycodeTable) -> tuple[BoardState, list[str]]:
    """Desired state from a VIA-style backup, plus warnings for keys it could not read."""
    import copy

    vpid = int(data.get("vendorProductId", 0))
    if vpid and vpid != ((state.vid << 16) | state.pid):
        raise ProfileError("backup is for a different keyboard")
    desired = copy.deepcopy(state)
    warnings: list[str] = []

    def parse(value) -> int | None:
        if isinstance(value, int):
            return value
        try:
            return table.parse(str(value))
        except KeycodeError:
            warnings.append(f"unknown keycode {value!r}, left unchanged")
            return None

    for li, layer in enumerate(data.get("layers", [])[: state.layers]):
        for i, value in enumerate(layer[: state.rows * state.cols]):
            code = parse(value)
            if code is not None:
                desired.keymap[li][i // state.cols][i % state.cols] = code
    for li, layer in enumerate(data.get("encoders", [])[: state.layers]):
        for ei, pair in enumerate(layer[: state.encoders]):
            for di, value in enumerate(pair[:2]):
                code = parse(value)
                if code is not None:
                    desired.encoder_map[li][ei][di] = code
    if data.get("macros"):
        warnings.append("macros in VIA backups use VIA's own text format and were not imported")
    return desired, warnings


# --- QMK keymap.json ---------------------------------------------------------

def export_keymap_json(state: BoardState, defn: Definition, table: KeycodeTable, keymap_name: str) -> dict:
    if not defn.layouts:
        raise ProfileError("this board's definition has no LAYOUT macro information")
    layout = defn.layouts[0]
    layers = []
    for layer in state.keymap:
        layers.append([table.to_c(layer[r][c]) for r, c in layout.matrix])
    out = {
        "version": 1,
        "keyboard": defn.target,
        "keymap": keymap_name,
        "layout": layout.name,
        "layers": layers,
    }
    if state.encoders:
        out["encoders"] = [
            [{"ccw": table.to_c(ccw), "cw": table.to_c(cw)} for ccw, cw in layer] for layer in state.encoder_map
        ]
    return out
