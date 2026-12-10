# SPDX-License-Identifier: GPL-3.0-only
"""Lighting: VIA menu controls, Keychron per-key RGB, Mix RGB and lock indicators.

Changes preview live at no more than 10 updates a second and stay in the
keyboard's RAM. Save writes them to storage once.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...device import keychron as kcm
from ...device import mirror
from ...device.keychron import MixedEffect
from ...model import showif
from ..keyboard_view import KeyboardView
from ..widgets import ColorButton, hsv_to_qcolor, page_title
from .base import Page

REGION_COLORS = [QColor("#e0a030"), QColor("#3aa0d8"), QColor("#9a5bd8"), QColor("#4cc27a")]

PRESET_MENUS = {
    "qmk_rgb_matrix": [
        {"label": "Brightness", "type": "range", "options": [0, 255], "content": ["id_qmk_rgb_matrix_brightness", 3, 1]},
        {"label": "Effect", "type": "dropdown", "options": [str(i) for i in range(64)], "content": ["id_qmk_rgb_matrix_effect", 3, 2]},
        {"label": "Effect speed", "type": "range", "options": [0, 255], "content": ["id_qmk_rgb_matrix_effect_speed", 3, 3]},
        {"label": "Color", "type": "color", "content": ["id_qmk_rgb_matrix_color", 3, 4]},
    ],
    "qmk_backlight": [
        {"label": "Brightness", "type": "range", "options": [0, 255], "content": ["id_qmk_backlight_brightness", 1, 1]},
        {"label": "Effect", "type": "dropdown", "options": ["Off", "Breathing"], "content": ["id_qmk_backlight_effect", 1, 2]},
    ],
}


class Throttle:
    """Call fn with the latest arguments at most once per interval."""

    def __init__(self, interval_ms: int, fn):
        self.fn = fn
        self.args = None
        self.timer = QTimer()
        self.timer.setInterval(interval_ms)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fire)

    def __call__(self, *args) -> None:
        self.args = args
        if not self.timer.isActive():
            self.timer.start()

    def _fire(self) -> None:
        if self.args is not None:
            args, self.args = self.args, None
            self.fn(*args)

    def flush(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self._fire()


def flatten_controls(menus) -> list[dict]:
    out: list[dict] = []

    def walk(items):
        for item in items or []:
            if isinstance(item, str):
                walk(PRESET_MENUS.get(item, []))
                continue
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if item.get("type") and isinstance(content, list) and content and isinstance(content[0], str):
                out.append(item)
            elif isinstance(content, list):
                walk(content)

    walk(menus)
    return out


class LightingPage(Page):
    title = "Lighting"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.via_dirty_channels: set[int] = set()
        self.rgb_dirty = False
        self.controls: list[tuple[dict, QWidget, QWidget]] = []
        self.colors: list[tuple[int, int, int]] = []
        self.regions: list[int] = []
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        head.addWidget(page_title("Lighting", "Changes preview right away. Save writes them to the keyboard's storage."))
        head.addStretch()
        self.save_btn = QPushButton("Save")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        head.addWidget(self.save_btn)
        lay.addLayout(head)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.via_send = Throttle(100, self._send_via)
        self.colors_send = Throttle(100, self._send_colors)
        self.regions_send = Throttle(150, self._send_regions)

    def available(self) -> bool:
        st, defn = self.ctx.state, self.ctx.defn
        if st is None or defn is None:
            return False
        return bool(flatten_controls(defn.menus)) or (
            st.keychron_info is not None and st.keychron_info.has(kcm.FEATURE_KEYCHRON_RGB)
        )

    def has_unsaved(self) -> bool:
        return bool(self.via_dirty_channels) or self.rgb_dirty

    def on_board(self) -> None:
        self.tabs.clear()
        self.controls = []
        self.via_dirty_channels.clear()
        self.rgb_dirty = False
        st, defn = self.ctx.state, self.ctx.defn
        if st is None or defn is None:
            return
        items = flatten_controls(defn.menus)
        if items:
            self.tabs.addTab(self._via_tab(items), "Effects")
        kc = st.keychron
        if st.keychron_info is not None and st.keychron_info.has(kcm.FEATURE_KEYCHRON_RGB):
            if kc.per_key_colors is not None:
                self.colors = [tuple(c) for c in kc.per_key_colors]
                self.tabs.addTab(self._per_key_tab(), "Per-key RGB")
            if kc.mixed_regions is not None and kc.mixed_effects is not None:
                self.regions = list(kc.mixed_regions)
                self.tabs.addTab(self._mix_tab(), "Mix RGB")
            if kc.indicators is not None:
                self.tabs.addTab(self._indicator_tab(), "Lock indicators")
        self._update_save()

    def _update_save(self) -> None:
        self.save_btn.setEnabled(self.has_unsaved())

    # --- VIA controls ------------------------------------------------------
    def _values(self) -> dict[str, int]:
        st = self.ctx.state
        out = {}
        for item in flatten_controls(self.ctx.defn.menus if self.ctx.defn else []):
            ident, ch, vid = item["content"][0], item["content"][1], item["content"][2]
            value = st.lighting.get(f"{ch}:{vid}") if st else None
            if value:
                out[ident] = value[0]
        return out

    def _via_tab(self, items: list[dict]) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        st = self.ctx.state
        for item in items:
            ident, ch, vid = item["content"][0], int(item["content"][1]), int(item["content"][2])
            current = st.lighting.get(f"{ch}:{vid}")
            if current is None:
                continue
            kind = item["type"]
            label = QLabel(item.get("label", ident))
            if kind == "range":
                lo, hi = (item.get("options") or [0, 255])[:2]
                widget = QSlider(Qt.Orientation.Horizontal)
                widget.setRange(int(lo), int(hi))
                widget.setValue(current[0])
                widget.valueChanged.connect(lambda v, c=ch, i=vid: self._via_changed(c, i, [v]))
            elif kind == "dropdown":
                widget = QComboBox()
                for idx, opt in enumerate(item.get("options", [])):
                    if isinstance(opt, list):
                        widget.addItem(str(opt[0]), int(opt[1]))
                    else:
                        widget.addItem(str(opt), idx)
                pos = widget.findData(current[0])
                widget.setCurrentIndex(max(0, pos))
                widget.currentIndexChanged.connect(
                    lambda _i, wd=widget, c=ch, i=vid: self._via_changed(c, i, [wd.currentData()])
                )
            elif kind == "color":
                widget = ColorButton((current[0], current[1] if len(current) > 1 else 255, 255))
                widget.on_change = lambda hsv, c=ch, i=vid: self._via_changed(c, i, [hsv[0], hsv[1]])
            elif kind == "toggle":
                widget = QCheckBox()
                widget.setChecked(bool(current[0]))
                widget.toggled.connect(lambda on, c=ch, i=vid: self._via_changed(c, i, [1 if on else 0]))
            else:
                continue
            form.addRow(label, widget)
            self.controls.append((item, label, widget))
        self._apply_show_if()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(w)
        return area

    def _apply_show_if(self) -> None:
        values = self._values()
        for item, label, widget in self.controls:
            visible = showif.evaluate(item.get("showIf"), values)
            label.setVisible(visible)
            widget.setVisible(visible)

    def _via_changed(self, channel: int, value_id: int, data: list[int]) -> None:
        st = self.ctx.state
        if st is None:
            return
        self.via_send(channel, value_id, data)
        self.via_dirty_channels.add(channel)
        self._update_save()

    def _send_via(self, channel: int, value_id: int, data: list[int]) -> None:
        self.ctx.run_on_board(
            lambda conn: mirror.set_lighting(conn, channel, value_id, data),
            lambda _r: self._apply_show_if(),
        )

    # --- per-key RGB -----------------------------------------------------
    def _per_key_tab(self) -> QWidget:
        st, defn = self.ctx.state, self.ctx.defn
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.pk_color = ColorButton((0, 255, 255))
        row.addWidget(QLabel("Color"))
        row.addWidget(self.pk_color)
        self.pk_paint = QRadioButton("Paint")
        self.pk_pick = QRadioButton("Eyedropper")
        self.pk_paint.setChecked(True)
        grp = QButtonGroup(w)
        grp.addButton(self.pk_paint)
        grp.addButton(self.pk_pick)
        row.addWidget(self.pk_paint)
        row.addWidget(self.pk_pick)
        fill = QPushButton("Fill all")
        fill.clicked.connect(self._pk_fill)
        clear = QPushButton("Clear all")
        clear.clicked.connect(lambda: self._pk_fill((0, 0, 0)))
        row.addWidget(fill)
        row.addWidget(clear)
        row.addStretch()
        row.addWidget(QLabel("Mode"))
        self.pk_mode = QComboBox()
        self.pk_mode.addItems(kcm.PER_KEY_MODES)
        self.pk_mode.setCurrentIndex(st.keychron.per_key_mode or 0)
        self.pk_mode.currentIndexChanged.connect(self._pk_mode)
        row.addWidget(self.pk_mode)
        use = QPushButton("Turn on per-key RGB")
        use.clicked.connect(lambda: self._select_effect("Per Key RGB"))
        row.addWidget(use)
        v.addLayout(row)
        self.pk_view = KeyboardView()
        self.pk_view.paint_mode = True
        self.pk_view.set_keys(defn.keys_for_options(st.layout_options))
        self.pk_view.key_painted.connect(self._pk_paint)
        v.addWidget(self.pk_view, 1)
        self._pk_refresh()
        return w

    def _led(self, row: int, col: int) -> int | None:
        st = self.ctx.state
        return st.led_for(row, col) if st else None

    def _pk_refresh(self) -> None:
        fills = {}
        for (r, c) in self.pk_view.positions():
            led = self._led(r, c)
            if led is not None and led < len(self.colors):
                fills[(r, c)] = hsv_to_qcolor(*self.colors[led])
        self.pk_view.set_fills(fills)

    def _pk_paint(self, row: int, col: int) -> None:
        led = self._led(row, col)
        if led is None or led >= len(self.colors):
            return
        if self.pk_pick.isChecked():
            self.pk_color.set_hsv(self.colors[led])
            self.pk_paint.setChecked(True)
            return
        self.colors[led] = tuple(self.pk_color.hsv)
        self.rgb_dirty = True
        self._pk_refresh()
        self.colors_send()
        self._update_save()

    def _pk_fill(self, hsv=None) -> None:
        hsv = tuple(hsv or self.pk_color.hsv)
        self.colors = [hsv] * len(self.colors)
        self.rgb_dirty = True
        self._pk_refresh()
        self.colors_send()
        self._update_save()

    def _send_colors(self) -> None:
        colors = list(self.colors)
        self.ctx.run_on_board(lambda conn: mirror.apply_per_key_colors(conn, colors))

    def _pk_mode(self, mode: int) -> None:
        def job(conn):
            conn.kc.set_per_key_mode(mode)
            conn.state.keychron.per_key_mode = mode

        self.ctx.run_on_board(job)
        self.rgb_dirty = True
        self._update_save()

    def _select_effect(self, label: str) -> None:
        defn = self.ctx.defn
        idx = defn.effect_index(label) if defn else None
        if idx is None:
            self.ctx.error.emit(f"This board's definition has no '{label}' effect.")
            return
        for item, _l, widget in self.controls:
            if item["content"][0].endswith("_effect") and isinstance(widget, QComboBox):
                pos = widget.findData(idx)
                if pos >= 0:
                    widget.setCurrentIndex(pos)
                    return
        self._via_changed(3, 2, [idx])

    # --- Mix RGB -------------------------------------------------------------
    def _mix_tab(self) -> QWidget:
        st, defn = self.ctx.state, self.ctx.defn
        kc = st.keychron
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Paint keys into region"))
        self.region_pick = QComboBox()
        for i in range(kc.mixed_regions_count):
            self.region_pick.addItem(f"Region {i + 1}", i)
        row.addWidget(self.region_pick)
        use = QPushButton("Turn on Mix RGB")
        use.clicked.connect(lambda: self._select_effect("Mix RGB"))
        row.addStretch()
        row.addWidget(use)
        v.addLayout(row)
        self.mix_view = KeyboardView()
        self.mix_view.paint_mode = True
        self.mix_view.set_keys(defn.keys_for_options(st.layout_options))
        self.mix_view.key_painted.connect(self._mix_paint)
        v.addWidget(self.mix_view, 1)
        self.effect_tables = []
        effects = defn.lighting_effects()
        tabs = QTabWidget()
        for region in range(kc.mixed_regions_count):
            table = QTableWidget(kc.mixed_effects_per_region, 4)
            table.setHorizontalHeaderLabels(["Effect", "Color", "Speed", "Duration (ms)"])
            table.horizontalHeader().setStretchLastSection(True)
            for i, eff in enumerate(kc.mixed_effects[region]):
                combo = QComboBox()
                combo.addItem("Off", 0)
                for label, idx in effects:
                    if idx and label not in ("Per Key RGB", "Mix RGB"):
                        combo.addItem(label, idx)
                p = combo.findData(eff.effect)
                if p < 0:
                    combo.addItem(f"Effect {eff.effect}", eff.effect)
                    p = combo.count() - 1
                combo.setCurrentIndex(p)
                color = ColorButton((eff.hue, eff.sat, 255))
                speed = QSpinBox()
                speed.setRange(0, 255)
                speed.setValue(eff.speed)
                dur = QSpinBox()
                dur.setRange(0, 3_600_000)
                dur.setSingleStep(500)
                dur.setValue(eff.duration_ms)
                table.setCellWidget(i, 0, combo)
                table.setCellWidget(i, 1, color)
                table.setCellWidget(i, 2, speed)
                table.setCellWidget(i, 3, dur)
            self.effect_tables.append(table)
            tabs.addTab(table, f"Region {region + 1} effects")
        v.addWidget(tabs)
        apply_row = QHBoxLayout()
        note = QLabel("Each region cycles through its effects, showing each for its duration.")
        note.setObjectName("muted")
        apply_row.addWidget(note)
        apply_row.addStretch()
        apply_btn = QPushButton("Preview effects")
        apply_btn.clicked.connect(self._mix_apply_effects)
        apply_row.addWidget(apply_btn)
        v.addLayout(apply_row)
        self._mix_refresh()
        return w

    def _mix_refresh(self) -> None:
        fills = {}
        for (r, c) in self.mix_view.positions():
            led = self._led(r, c)
            if led is not None and led < len(self.regions):
                fills[(r, c)] = REGION_COLORS[self.regions[led] % len(REGION_COLORS)]
        self.mix_view.set_fills(fills)

    def _mix_paint(self, row: int, col: int) -> None:
        led = self._led(row, col)
        if led is None or led >= len(self.regions):
            return
        self.regions[led] = self.region_pick.currentData()
        self.rgb_dirty = True
        self._mix_refresh()
        self.regions_send()
        self._update_save()

    def _send_regions(self) -> None:
        regions = list(self.regions)

        def job(conn):
            cur = conn.state.keychron.mixed_regions
            if cur != regions:
                conn.kc.set_mixed_regions(0, regions)
                conn.state.keychron.mixed_regions = list(regions)

        self.ctx.run_on_board(job)

    def _mix_effects_from_tables(self) -> list[list[MixedEffect]]:
        out = []
        for table in self.effect_tables:
            region = []
            for i in range(table.rowCount()):
                combo, color, speed, dur = (table.cellWidget(i, c) for c in range(4))
                region.append(MixedEffect(combo.currentData(), color.hsv[0], color.hsv[1], speed.value(), dur.value()))
            out.append(region)
        return out

    def _mix_apply_effects(self) -> None:
        effects = self._mix_effects_from_tables()

        def job(conn):
            cur = conn.state.keychron.mixed_effects
            for region, lst in enumerate(effects):
                if cur[region] != lst:
                    conn.kc.set_mixed_effects(region, 0, lst)
                    cur[region] = list(lst)

        self.ctx.run_on_board(job)
        self.rgb_dirty = True
        self._update_save()

    # --- lock indicators ---------------------------------------------------------
    def _indicator_tab(self) -> QWidget:
        ind = self.ctx.state.keychron.indicators
        w = QWidget()
        v = QVBoxLayout(w)
        box = QGroupBox("Light up when on")
        bl = QVBoxLayout(box)
        self.ind_checks = []
        for bit, name in enumerate(kcm.INDICATOR_NAMES):
            if ind.supported & (1 << bit):
                cb = QCheckBox(name)
                cb.setChecked(not ind.disabled & (1 << bit))
                cb.setProperty("bit", bit)
                cb.toggled.connect(lambda _on: self._ind_apply())
                self.ind_checks.append(cb)
                bl.addWidget(cb)
        v.addWidget(box)
        row = QHBoxLayout()
        row.addWidget(QLabel("Color"))
        self.ind_color = ColorButton((ind.hue, ind.sat, ind.val))
        self.ind_color.on_change = lambda _hsv: self._ind_apply()
        row.addWidget(self.ind_color)
        note = QLabel("The keyboard keeps brightness at 128 or above for indicators.")
        note.setObjectName("muted")
        row.addWidget(note)
        row.addStretch()
        v.addLayout(row)
        v.addStretch()
        return w

    def _ind_apply(self) -> None:
        ind = self.ctx.state.keychron.indicators
        disabled = ind.supported
        for cb in self.ind_checks:
            if cb.isChecked():
                disabled &= ~(1 << cb.property("bit"))
        h, s, val = self.ind_color.hsv

        def job(conn):
            conn.kc.set_indicators(disabled, h, s, max(128, val))
            i = conn.state.keychron.indicators
            conn.state.keychron.indicators = kcm.IndicatorConfig(i.supported, disabled, h, s, max(128, val))

        self.ctx.run_on_board(job)
        self.rgb_dirty = True
        self._update_save()

    # --- save --------------------------------------------------------------------
    def save(self) -> None:
        self.via_send.flush()
        self.colors_send.flush()
        self.regions_send.flush()
        channels = set(self.via_dirty_channels)
        rgb = self.rgb_dirty

        def job(conn):
            for ch in channels:
                conn.via.save_custom(ch)
            if rgb:
                conn.kc.rgb_save()

        def done(_):
            self.via_dirty_channels.clear()
            self.rgb_dirty = False
            self._update_save()
            self.ctx.message.emit("Lighting saved")

        self.ctx.run_on_board(job, done, changed="lighting")
