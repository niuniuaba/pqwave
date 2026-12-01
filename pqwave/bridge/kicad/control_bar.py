"""KiCad Bridge status bar widget."""

import os

from PyQt6.QtWidgets import QWidget, QHBoxLayout, QLabel, QPushButton
from PyQt6.QtCore import Qt, pyqtSignal


class KiCadControlBar(QWidget):
    """Status bar showing KiCad Bridge integration state.

    Layout (matches the xschem/lepton bars):
    [status] [Connect] [Simulate Now] [Disconnect] [Annotate DC] [Clear Annotations]

    The Connect button is shown only while disconnected; the other controls
    are shown only while connected.  Signal callbacks are wired by the caller
    (main_window).
    """

    simulate_clicked = pyqtSignal()
    connect_clicked = pyqtSignal()
    disconnect_clicked = pyqtSignal()
    annotate_dc_clicked = pyqtSignal()
    clear_annotations_clicked = pyqtSignal()

    def __init__(self, bridge=None, parent=None):
        super().__init__(parent)
        self._bridge = bridge

        self._status_label = QLabel()
        self._status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setToolTip("Attach to the schematic open in Eeschema")
        self._connect_btn.clicked.connect(self.connect_clicked)

        self._simulate_btn = QPushButton("Simulate Now")
        self._simulate_btn.setToolTip("Export netlist, run ngspice, load results")
        self._simulate_btn.clicked.connect(self.simulate_clicked)

        self._disconnect_btn = QPushButton("Disconnect")
        self._disconnect_btn.setToolTip("Disconnect from the schematic file")
        self._disconnect_btn.clicked.connect(self.disconnect_clicked)

        self._annotate_btn = QPushButton("Annotate DC")
        self._annotate_btn.setToolTip("Stamp DC operating-point values onto schematic")
        self._annotate_btn.clicked.connect(self.annotate_dc_clicked)

        self._clear_btn = QPushButton("Clear Annotations")
        self._clear_btn.setToolTip("Remove all annotation text from schematic")
        self._clear_btn.clicked.connect(self.clear_annotations_clicked)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 2, 5, 2)
        layout.setSpacing(4)
        layout.addWidget(self._status_label)
        layout.addSpacing(10)
        layout.addWidget(self._connect_btn)
        layout.addWidget(self._simulate_btn)
        layout.addWidget(self._disconnect_btn)
        layout.addWidget(self._annotate_btn)
        layout.addWidget(self._clear_btn)
        layout.addStretch()

        self.setMaximumHeight(40)
        self.refresh()

    def set_connected(self, connected: bool) -> None:
        """Toggle button visibility based on the connection state."""
        self._connect_btn.setVisible(not connected)
        self._simulate_btn.setVisible(connected)
        self._disconnect_btn.setVisible(connected)
        self._annotate_btn.setVisible(connected)
        self._clear_btn.setVisible(connected)

    def set_status(self, text: str) -> None:
        """Update the status label."""
        self._status_label.setText(f"KiCad: {text}")

    def set_simulating(self, active: bool) -> None:
        """Disable Simulate Now while a simulation is running."""
        self._simulate_btn.setEnabled(not active)

    def refresh(self) -> None:
        """Update button visibility and status text from bridge state."""
        status = self._get_status()
        connected = bool(status.get("connected"))
        if connected:
            path = status.get("path") or ""
            basename = os.path.basename(path) if path else ""
            ipc = "IPC ✓" if status.get("has_ipc") else "IPC ✗"
            self.set_status(f"{basename}  |  {ipc}")
            self._status_label.setStyleSheet("color: #2e7d32; font-weight: bold;")

            can_simulate = bool(status.get("can_simulate"))
            self._simulate_btn.setEnabled(can_simulate)
            self._simulate_btn.setToolTip(
                "Export netlist, run ngspice, load results"
                if can_simulate
                else "kicad-cli not found"
            )
        else:
            self.set_status("Not connected")
            self._status_label.setStyleSheet("color: #888;")
            self._simulate_btn.setEnabled(False)
        self.set_connected(connected)

    def _get_status(self) -> dict:
        """Read the bridge status, tolerating a detached or broken bridge."""
        if self._bridge is None:
            return {"connected": False}
        try:
            return self._bridge.get_status()
        except Exception:
            return {"connected": False}
