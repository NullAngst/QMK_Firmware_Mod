# SPDX-License-Identifier: GPL-3.0-only
"""Draws a keyboard from its definition."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem, QWidget

from .. import themes
from ..model.definitions import Key

UNIT = 54.0
GAP = 3.0


class KeyItem(QGraphicsItem):
    def __init__(self, key: Key):
        super().__init__()
        self.key = key
        self.legend: list[str] = []
        self.tooltip = ""
        self.fill: QColor | None = None
        self.selected = False
        self.pressed = False
        self.badge = ""
        self._path = self._build_path()
        self.setAcceptHoverEvents(True)
        if key.r:
            t = QTransform()
            t.translate(key.rx * UNIT, key.ry * UNIT)
            t.rotate(key.r)
            t.translate(-key.rx * UNIT, -key.ry * UNIT)
            self.setTransform(t)

    def _build_path(self) -> QPainterPath:
        k = self.key
        path = QPainterPath()
        main = QRectF(k.x * UNIT + GAP, k.y * UNIT + GAP, k.w * UNIT - 2 * GAP, k.h * UNIT - 2 * GAP)
        path.addRoundedRect(main, 5, 5)
        if (k.x2, k.y2, k.w2, k.h2) != (0.0, 0.0, k.w, k.h):
            second = QRectF(
                (k.x + k.x2) * UNIT + GAP, (k.y + k.y2) * UNIT + GAP, k.w2 * UNIT - 2 * GAP, k.h2 * UNIT - 2 * GAP
            )
            other = QPainterPath()
            other.addRoundedRect(second, 5, 5)
            path = path.united(other)
        return path.simplified()

    def boundingRect(self) -> QRectF:
        return self._path.boundingRect().adjusted(-3, -3, 3, 3)

    def shape(self) -> QPainterPath:
        return self._path

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        theme = themes.current()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(theme.keycap)
        if self.fill is not None:
            fill = self.fill
        if self.pressed:
            fill = QColor(theme.pressed)
        painter.setBrush(QBrush(fill))
        pen = QPen(QColor(theme.selected if self.selected else theme.keycap_border))
        pen.setWidthF(3.0 if self.selected else 1.0)
        painter.setPen(pen)
        painter.drawPath(self._path)
        rect = QRectF(
            self.key.x * UNIT + GAP + 3, self.key.y * UNIT + GAP + 2, self.key.w * UNIT - 2 * GAP - 6, self.key.h * UNIT - 2 * GAP - 4
        )
        text_color = QColor(theme.keycap_text)
        if self.fill is not None and self.fill.lightness() < 110:
            text_color = QColor("#ffffff")
        elif self.fill is not None:
            text_color = QColor("#111111")
        if self.legend in (["TRNS"], ["NO"]):
            text_color = QColor(theme.muted)
        painter.setPen(text_color)
        font = QFont()
        lines = self.legend[:2]
        longest = max((len(x) for x in lines), default=1)
        size = 9.0 if longest <= 6 else 7.5 if longest <= 9 else 6.5
        font.setPointSizeF(size)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, "\n".join(lines))
        if self.key.encoder is not None:
            painter.setPen(QPen(QColor(theme.accent), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            c = rect.topRight() + QPointF(-6, 7)
            painter.drawEllipse(c, 5, 5)
        if self.badge:
            f2 = QFont()
            f2.setPointSizeF(6.5)
            painter.setFont(f2)
            painter.setPen(QColor(theme.muted))
            painter.drawText(rect, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, self.badge)


class KeyboardView(QGraphicsView):
    key_clicked = pyqtSignal(int, int)  # row, col
    key_painted = pyqtSignal(int, int)  # row, col, during a paint drag

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setMinimumHeight(220)
        self.items_by_pos: dict[tuple[int, int], list[KeyItem]] = {}
        self.paint_mode = False
        self._dragging = False
        self._last_painted: tuple[int, int] | None = None
        self.setMouseTracking(True)

    def set_keys(self, keys: list[Key]) -> None:
        scene = self.scene()
        scene.clear()
        self.items_by_pos = {}
        for key in keys:
            item = KeyItem(key)
            scene.addItem(item)
            self.items_by_pos.setdefault((key.row, key.col), []).append(item)
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-6, -6, 6, 6))
        self._fit()

    def _fit(self) -> None:
        if self.scene() and not self.scene().sceneRect().isEmpty():
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit()

    def _items(self):
        for items in self.items_by_pos.values():
            yield from items

    def set_legends(self, legends: dict[tuple[int, int], list[str]], tooltips: dict[tuple[int, int], str] | None = None) -> None:
        for pos, items in self.items_by_pos.items():
            for item in items:
                item.legend = legends.get(pos, [])
                tip = (tooltips or {}).get(pos, "")
                item.setToolTip(f"{tip}\nmatrix {pos[0]},{pos[1]}" if tip else f"matrix {pos[0]},{pos[1]}")
                item.update()

    def set_fills(self, fills: dict[tuple[int, int], QColor | None]) -> None:
        for pos, items in self.items_by_pos.items():
            for item in items:
                item.fill = fills.get(pos)
                item.update()

    def set_badges(self, badges: dict[tuple[int, int], str]) -> None:
        for pos, items in self.items_by_pos.items():
            for item in items:
                item.badge = badges.get(pos, "")
                item.update()

    def set_selected(self, pos: tuple[int, int] | None) -> None:
        for p, items in self.items_by_pos.items():
            for item in items:
                sel = p == pos
                if item.selected != sel:
                    item.selected = sel
                    item.update()

    def set_pressed(self, pressed: set[tuple[int, int]]) -> None:
        for p, items in self.items_by_pos.items():
            for item in items:
                now = p in pressed
                if item.pressed != now:
                    item.pressed = now
                    item.update()

    def positions(self) -> list[tuple[int, int]]:
        return list(self.items_by_pos)

    def _pos_at(self, event) -> tuple[int, int] | None:
        item = self.itemAt(event.position().toPoint())
        if isinstance(item, KeyItem):
            return item.key.row, item.key.col
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = self._pos_at(event)
        if pos is None or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        if self.paint_mode:
            self._dragging = True
            self._last_painted = pos
            self.key_painted.emit(*pos)
        else:
            self.key_clicked.emit(*pos)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            pos = self._pos_at(event)
            if pos is not None and pos != self._last_painted:
                self._last_painted = pos
                self.key_painted.emit(*pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._dragging = False
        self._last_painted = None
        super().mouseReleaseEvent(event)
