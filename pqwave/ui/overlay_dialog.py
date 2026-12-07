#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
OverlayDialog — pick the expression, X variable, Y axis and datasets to overlay.

The window only collects choices; it performs no evaluation.  Skipped datasets
are decided by the caller, which keeps it usable for any expression.

It is a plain ``QWidget`` top-level window rather than a ``QDialog``: that is
the pattern SettingsWidget uses, and it is the one this compositor gives a
title bar, so the window can be dragged aside while the plot stays usable.
"""

from typing import List

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QComboBox, QCheckBox, QPushButton,
)

from pqwave.models.dataset import Dataset


class _TitleBar(QWidget):
    """Drag strip that asks the compositor to move the window.

    The compositor draws no title bar for this window, so the window carries
    its own strip; ``startSystemMove`` works on both Wayland and X11 and also
    floats a tiled window while the move is in progress.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)


class OverlayDialog(QWidget):
    """Configuration window for adding one expression to several datasets."""

    accepted = pyqtSignal()
    rejected = pyqtSignal()

    def __init__(
        self,
        datasets: List[Dataset],
        expression: str,
        x_var: str,
        parent=None,
    ):
        super().__init__(parent)
        # The SettingsWidget window flags: an ordinary decorated top-level
        # window, not a dialog role the compositor leaves undecorated.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setWindowTitle("Overlay Expression")
        self.setMinimumWidth(360)

        self._finished = False
        self._datasets = list(datasets)
        self._checkboxes: List[QCheckBox] = []

        layout = QVBoxLayout(self)

        self.title_bar = _TitleBar()
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(4, 2, 4, 2)
        title = QLabel("Overlay Expression")
        title_font = title.font()
        title_font.setBold(True)
        title.setFont(title_font)
        title_layout.addWidget(title)
        title_layout.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFlat(True)
        close_btn.setFixedSize(24, 24)
        close_btn.setToolTip("Close")
        close_btn.clicked.connect(self._reject)
        title_layout.addWidget(close_btn)
        layout.addWidget(self.title_bar)

        form = QFormLayout()
        self._expression_edit = QLineEdit(expression)
        form.addRow("Expression:", self._expression_edit)
        self._x_var_edit = QLineEdit(x_var)
        form.addRow("X variable:", self._x_var_edit)
        self._axis_combo = QComboBox()
        self._axis_combo.addItems(["Y1", "Y2"])
        form.addRow("Y axis:", self._axis_combo)
        layout.addLayout(form)

        layout.addWidget(QLabel("Datasets:"))
        for ds in self._datasets:
            checkbox = QCheckBox(ds.label)
            checkbox.setChecked(True)
            layout.addWidget(checkbox)
            self._checkboxes.append(checkbox)

        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("Overlay")
        ok_btn.clicked.connect(self._accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self._reject)
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

    def _emit_result(self, accepted: bool) -> None:
        """Emit accept/reject once."""
        if self._finished:
            return
        self._finished = True
        if accepted:
            self.accepted.emit()
        else:
            self.rejected.emit()

    def _accept(self) -> None:
        self._emit_result(True)
        self.close()

    def _reject(self) -> None:
        self._emit_result(False)
        self.close()

    def closeEvent(self, event):
        """Treat the window close button as Cancel."""
        self._emit_result(False)
        super().closeEvent(event)

    def selected_datasets(self) -> List[Dataset]:
        """Return the datasets whose checkbox is ticked."""
        return [
            ds for ds, checkbox in zip(self._datasets, self._checkboxes)
            if checkbox.isChecked()
        ]

    def expression(self) -> str:
        """Return the entered expression, stripped."""
        return self._expression_edit.text().strip()

    def x_variable(self) -> str:
        """Return the entered X variable, stripped."""
        return self._x_var_edit.text().strip()

    def axis(self) -> str:
        """Return the selected Y axis ("Y1" or "Y2")."""
        return self._axis_combo.currentText()
