# SPDX-License-Identifier: GPL-3.0-only
"""Shows the udev rule and the commands that install it. The app never runs sudo."""

from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from .. import udev
from .widgets import copy_to_clipboard


class UdevDialog(QDialog):
    def __init__(self, info=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard access")
        self.resize(720, 520)
        if info is not None:
            udev.remember_board(info.vid, info.pid)
        cmds = udev.install_commands()
        lay = QVBoxLayout(self)
        who = f" ({info.product or info.vid_pid})" if info is not None else ""
        intro = QLabel(
            f"Linux only lets root open keyboard raw HID devices by default, so the app cannot talk to this keyboard{who}. "
            "Run these commands once in a terminal, then unplug and replug the keyboard. "
            "The same rule also lets Chromium-based browsers reach the keyboard."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)
        box = QPlainTextEdit("\n".join(cmds))
        box.setReadOnly(True)
        box.setMaximumHeight(110)
        lay.addWidget(box)
        copy = QPushButton("Copy commands")
        copy.clicked.connect(lambda: copy_to_clipboard("\n".join(cmds)))
        lay.addWidget(copy)
        if not udev.has_seat():
            warn = QLabel("This looks like a remote session. The rule grants access to the user at the local seat only.")
            warn.setObjectName("warning")
            warn.setWordWrap(True)
            lay.addWidget(warn)
        lay.addWidget(QLabel("Rule file contents:"))
        rule = QPlainTextEdit(udev.rule_text())
        rule.setReadOnly(True)
        lay.addWidget(rule, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
