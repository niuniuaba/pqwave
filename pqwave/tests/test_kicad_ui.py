"""UI tests for the KiCad bridge control bar and File menu.

Covers the control-bar state machine (Connect shown only while
disconnected), the status line, the ``connect_clicked`` signal, and the
Cross-Probe actions in the KiCad Bridge submenu.
"""

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMainWindow, QMenu

from pqwave.bridge.kicad.control_bar import KiCadControlBar
from pqwave.ui.menu_manager import MenuManager


class _FakeBridge:
    """Minimal stand-in exposing the ``get_status()`` contract."""

    def __init__(
        self,
        connected: bool = False,
        has_ipc: bool = False,
        can_simulate: bool = True,
        path: str = "",
    ):
        self._connected = connected
        self._has_ipc = has_ipc
        self._can_simulate = can_simulate
        self._path = path

    def get_status(self) -> dict:
        return {
            "connected": self._connected,
            "path": self._path,
            "kicad_cli": "/usr/bin/kicad-cli" if self._can_simulate else "",
            "can_simulate": self._can_simulate,
            "has_ipc": self._has_ipc,
            "socket": None,
            "version": None,
        }


def _find_submenu(menu: QMenu, title: str) -> QMenu | None:
    for action in menu.actions():
        submenu = action.menu()
        if submenu is not None and action.text() == title:
            return submenu
    return None


def test_control_bar_shows_connect_only_when_disconnected(qapp):
    bar = KiCadControlBar(_FakeBridge())
    bar.show()
    qapp.processEvents()

    bar.set_connected(False)
    assert bar._connect_btn.isVisible()
    assert not bar._simulate_btn.isVisible()
    assert not bar._disconnect_btn.isVisible()
    assert not bar._annotate_btn.isVisible()
    assert not bar._clear_btn.isVisible()

    bar.set_connected(True)
    assert not bar._connect_btn.isVisible()
    assert bar._simulate_btn.isVisible()
    assert bar._disconnect_btn.isVisible()
    assert bar._annotate_btn.isVisible()
    assert bar._clear_btn.isVisible()

    assert bar.maximumHeight() == 40


def test_control_bar_status_text(qapp):
    bar = KiCadControlBar(_FakeBridge())
    bar.set_status("IPC ✓")
    assert "IPC ✓" in bar._status_label.text()


def test_control_bar_connect_signal(qapp):
    bar = KiCadControlBar(_FakeBridge())
    bar.show()
    qapp.processEvents()

    clicks = []
    bar.connect_clicked.connect(lambda: clicks.append(True))
    bar._connect_btn.click()

    assert clicks == [True]


def test_control_bar_refresh_reads_bridge(qapp):
    bridge = _FakeBridge(
        connected=True,
        has_ipc=False,
        can_simulate=False,
        path="/tmp/board.kicad_sch",
    )
    bar = KiCadControlBar(bridge)
    bar.refresh()

    text = bar._status_label.text()
    assert "board.kicad_sch" in text
    assert "IPC ✗" in text
    assert not bar._simulate_btn.isEnabled()
    assert "kicad-cli not found" in bar._simulate_btn.toolTip()


def test_control_bar_refresh_without_bridge(qapp):
    bar = KiCadControlBar(None)
    bar.refresh()
    assert "Not connected" in bar._status_label.text()
    assert bar._connect_btn.isVisible() or not bar._connect_btn.isHidden()


def test_kicad_menu_has_cross_probe_actions(qapp, tmp_path):
    window = QMainWindow()
    calls = []
    manager = MenuManager(
        window,
        {
            "kicad_probe_net": lambda: calls.append("probe"),
            "kicad_clear": lambda: calls.append("clear"),
        },
    )

    file_menu = _find_submenu(manager.menubar, "File")
    assert file_menu is not None
    kicad_menu = _find_submenu(file_menu, "KiCad Bridge")
    assert kicad_menu is not None

    visible_texts = [
        action.text() for action in kicad_menu.actions() if not action.isSeparator()
    ]
    assert visible_texts == [
        "Connect",
        "Simulate Now",
        "Disconnect",
        "Annotate DC",
        "Clear Annotations",
        "Cross-Probe",
    ]

    cross_probe = _find_submenu(kicad_menu, "Cross-Probe")
    assert cross_probe is not None
    probe_texts = [action.text() for action in cross_probe.actions()]
    assert probe_texts == ["Probe Selected Net", "Clear Highlight"]

    for action in cross_probe.actions():
        action.trigger()
    assert calls == ["probe", "clear"]

    window.close()
