# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

from ..context import AppContext
from ..keycode_picker import KeycodePicker


class Page(QWidget):
    title = "Page"
    needs_board = True

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        ctx.board_loaded.connect(self.on_board)
        ctx.board_lost.connect(lambda _reason: self.on_lost())
        ctx.state_changed.connect(self.on_state)

    def available(self) -> bool:
        """Whether the sidebar shows this page for the current board."""
        return not self.needs_board or self.ctx.state is not None

    def on_board(self) -> None:
        pass

    def on_lost(self) -> None:
        pass

    def on_state(self, kind: str) -> None:
        pass

    def on_shown(self) -> None:
        pass

    def on_hidden(self) -> None:
        pass

    def has_unsaved(self) -> bool:
        return False


class KeycodeDialog(QDialog):
    def __init__(self, ctx: AppContext, title: str = "Pick a keycode", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 460)
        self.code: int | None = None
        lay = QVBoxLayout(self)
        picker = KeycodePicker(ctx.table)
        st = ctx.state
        if st is not None:
            picker.set_board(st.layers, st.macro_count)
        picker.picked.connect(self._picked)
        lay.addWidget(picker)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _picked(self, code: int) -> None:
        self.code = code
        self.accept()

    @classmethod
    def ask(cls, ctx: AppContext, parent=None, title: str = "Pick a keycode") -> int | None:
        d = cls(ctx, title, parent)
        return d.code if d.exec() == QDialog.DialogCode.Accepted else None
