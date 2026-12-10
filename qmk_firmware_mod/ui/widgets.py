# SPDX-License-Identifier: GPL-3.0-only
"""Small shared widgets."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class FlowLayout(QLayout):
    """Lays children out left to right, wrapping lines."""

    def __init__(self, parent=None, spacing: int = 4):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(4, 4, 4, 4)

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, width):  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x, y = rect.x() + m.left(), rect.y() + m.top()
        line_height = 0
        right = rect.right() - m.right()
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self.spacing()
            if next_x - self.spacing() > right and line_height > 0:
                x = rect.x() + m.left()
                y += line_height + self.spacing()
                next_x = x + hint.width() + self.spacing()
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


def page_title(text: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    t = QLabel(text)
    t.setObjectName("pageTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("muted")
        s.setWordWrap(True)
        lay.addWidget(s)
    return w


def banner(text: str) -> QFrame:
    f = QFrame()
    f.setObjectName("banner")
    lay = QHBoxLayout(f)
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lay.addWidget(label)
    f.label = label  # type: ignore[attr-defined]
    return f


def confirm(parent: QWidget, title: str, text: str, ok_text: str = "Continue") -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    ok = box.addButton(ok_text, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is ok


def hsv_to_qcolor(h: int, s: int, v: int) -> QColor:
    """QMK HSV (0-255 each) to a QColor."""
    return QColor.fromHsv(int(h * 359 / 255), s, v)


def qcolor_to_hsv(color: QColor) -> tuple[int, int, int]:
    h = color.hsvHue()
    if h < 0:
        h = 0
    return round(h * 255 / 359), color.hsvSaturation(), color.value()


class ColorButton(QPushButton):
    """Shows a color; clicking opens a picker. Value is QMK HSV."""

    def __init__(self, hsv: tuple[int, int, int] = (0, 255, 255), parent=None):
        super().__init__(parent)
        self.hsv = hsv
        self.setFixedSize(QSize(64, 26))
        self.on_change = None
        self.clicked.connect(self._pick)
        self._refresh()

    def set_hsv(self, hsv: tuple[int, int, int]) -> None:
        self.hsv = tuple(int(x) for x in hsv)  # type: ignore[assignment]
        self._refresh()

    def _refresh(self) -> None:
        c = hsv_to_qcolor(*self.hsv)
        self.setStyleSheet(f"background: {c.name()}; border: 1px solid #888; border-radius: 4px;")

    def _pick(self) -> None:
        c = QColorDialog.getColor(hsv_to_qcolor(*self.hsv), self, "Pick a color")
        if c.isValid():
            self.hsv = qcolor_to_hsv(c)
            self._refresh()
            if self.on_change:
                self.on_change(self.hsv)


def copy_to_clipboard(text: str) -> None:
    QApplication.clipboard().setText(text)


def expanding(widget: QWidget) -> QWidget:
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    return widget
