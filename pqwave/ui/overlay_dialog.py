#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
OverlayDialog — pick the expression, X variable, Y axis and datasets to overlay.

The dialog only collects choices; it performs no evaluation.  Skipped datasets
are decided by the caller, which keeps it usable for any expression.
"""

from typing import List

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QComboBox, QCheckBox, QPushButton,
)

from pqwave.models.dataset import Dataset


class OverlayDialog(QDialog):
    """Configuration dialog for adding one expression to several datasets."""

    def __init__(
        self,
        datasets: List[Dataset],
        expression: str,
        x_var: str,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Overlay Expression")
        self.setMinimumWidth(360)

        self._datasets = list(datasets)
        self._checkboxes: List[QCheckBox] = []

        layout = QVBoxLayout(self)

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
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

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
