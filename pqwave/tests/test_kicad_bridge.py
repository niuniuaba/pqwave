"""Unit tests for :class:`KiCadBridge` connection, status and probe delegation.

Hermetic: a fake ``KiCadIpc`` is injected through the constructor and a fake
probe replaces ``bridge._probe``. No KiCad process or socket is involved.
"""

import os

import pytest

pytest.importorskip("kipy")

from pqwave.bridge.kicad.bridge import KiCadBridge  # noqa: E402

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeIpc:
    """Minimal stand-in for :class:`KiCadIpc` with recorded connect calls."""

    def __init__(
        self,
        connect_result: bool = False,
        detected_path: str | None = None,
        last_error: str | None = None,
        socket_path: str | None = None,
        version: str | None = None,
    ):
        self.connect_result = connect_result
        self.detected_path = detected_path
        self.last_error = last_error
        self.socket_path = socket_path
        self.version = version
        self.connected = connect_result
        self.connect_calls: list[str] = []
        self.close_calls = 0

    def connect(self, preferred_path: str = "") -> bool:
        self.connect_calls.append(preferred_path)
        self.connected = self.connect_result
        return self.connect_result

    def close(self) -> None:
        self.close_calls += 1
        self.connected = False

    def send(self, command, response_type):  # pragma: no cover - unused
        raise AssertionError("send() should not be called in these tests")


class FakeProbe:
    """Records probe calls and replays configured return values."""

    def __init__(self, results: dict[str, bool] | None = None):
        self.results = results or {}
        self.calls: list[tuple] = []

    def probe_net(self, name: str) -> bool:
        self.calls.append(("probe_net", name))
        return self.results.get("probe_net", True)

    def probe_part(self, ref: str, pin: str | None = None) -> bool:
        self.calls.append(("probe_part", ref, pin))
        return self.results.get("probe_part", True)

    def clear(self) -> bool:
        self.calls.append(("clear",))
        return self.results.get("clear", True)


def make_bridge(ipc: FakeIpc) -> KiCadBridge:
    return KiCadBridge(ipc=ipc)


def resolve_cli(monkeypatch, path: str = "/usr/bin/kicad-cli") -> None:
    monkeypatch.setattr(KiCadBridge, "_resolve_kicad_cli", lambda self: path)


def fail_cli(monkeypatch) -> None:
    def raise_missing(self):
        raise FileNotFoundError("kicad-cli not found")

    monkeypatch.setattr(KiCadBridge, "_resolve_kicad_cli", raise_missing)


# ---------------------------------------------------------------------------
# connect()
# ---------------------------------------------------------------------------


def test_connect_explicit_path_without_ipc_still_succeeds(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    resolve_cli(monkeypatch)
    ipc = FakeIpc(connect_result=False, last_error="no socket")
    bridge = make_bridge(ipc)

    assert bridge.connect(str(sch)) is True
    assert bridge.connected_path == os.path.abspath(str(sch))
    assert bridge._has_ipc() is False
    assert ipc.connect_calls == [os.path.abspath(str(sch))]


def test_connect_without_path_requires_ipc(monkeypatch):
    resolve_cli(monkeypatch)
    ipc = FakeIpc(connect_result=False, last_error="no socket")
    bridge = make_bridge(ipc)

    assert bridge.connect("") is False
    assert bridge.connected_path is None
    assert bridge._last_ipc_error == "no socket"
    assert ipc.connect_calls == [""]


def test_connect_without_path_uses_detected_document(tmp_path, monkeypatch):
    detected = str(tmp_path / "auto.kicad_sch")
    resolve_cli(monkeypatch)
    ipc = FakeIpc(connect_result=True, detected_path=detected)
    bridge = make_bridge(ipc)

    assert bridge.connect("") is True
    assert bridge.connected_path == detected
    assert bridge._has_ipc() is True
    assert bridge._last_ipc_error is None


def test_connect_mismatched_document_keeps_connected(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    resolve_cli(monkeypatch)
    ipc = FakeIpc(
        connect_result=False,
        last_error="Eeschema has a different schematic open",
    )
    bridge = make_bridge(ipc)

    assert bridge.connect(str(sch)) is True
    assert bridge.connected_path == os.path.abspath(str(sch))
    assert bridge._has_ipc() is False
    assert bridge._last_ipc_error == "Eeschema has a different schematic open"


def test_connect_ipc_only_when_cli_missing(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    fail_cli(monkeypatch)
    ipc = FakeIpc(connect_result=True, detected_path=str(sch))
    bridge = make_bridge(ipc)

    assert bridge.connect(str(sch)) is True
    assert bridge._has_ipc() is True
    assert bridge.connected_path == os.path.abspath(str(sch))


def test_connect_explicit_missing_path_returns_false(tmp_path, monkeypatch):
    resolve_cli(monkeypatch)
    ipc = FakeIpc(connect_result=True, detected_path="/elsewhere.kicad_sch")
    bridge = make_bridge(ipc)

    assert bridge.connect(str(tmp_path / "missing.kicad_sch")) is False
    assert bridge.connected_path is None
    assert ipc.connect_calls == []


def test_connect_explicit_path_no_ipc_no_cli_returns_false(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    fail_cli(monkeypatch)
    ipc = FakeIpc(connect_result=False, last_error="no socket")
    bridge = make_bridge(ipc)

    assert bridge.connect(str(sch)) is False
    assert bridge.connected_path is None


def test_failed_reconnect_clears_previous_connected_path(tmp_path, monkeypatch):
    """A failed reconnect must not keep reporting the previous schematic."""
    first = tmp_path / "first.kicad_sch"
    first.write_text("(kicad_sch)")
    resolve_cli(monkeypatch)
    ipc = FakeIpc(connect_result=True, detected_path=str(first))
    bridge = make_bridge(ipc)

    assert bridge.connect(str(first)) is True
    assert bridge.connected_path == os.path.abspath(str(first))

    fail_cli(monkeypatch)
    ipc.connect_result = False
    ipc.connected = False
    ipc.last_error = "no socket"
    assert bridge.connect("") is False
    assert bridge.connected_path is None


# ---------------------------------------------------------------------------
# probe delegation
# ---------------------------------------------------------------------------


def test_probe_methods_delegate():
    ipc = FakeIpc()
    bridge = make_bridge(ipc)
    probe = FakeProbe({"probe_net": True, "probe_part": False, "clear": True})
    bridge._probe = probe

    assert bridge.probe_net("AC_N") is True
    assert bridge.probe_part("D3", pin="K") is False
    assert bridge.probe_part("R1") is False
    assert bridge.clear_probe() is True
    assert probe.calls == [
        ("probe_net", "AC_N"),
        ("probe_part", "D3", "K"),
        ("probe_part", "R1", None),
        ("clear",),
    ]


# ---------------------------------------------------------------------------
# status / disconnect
# ---------------------------------------------------------------------------


def test_get_status_reports_socket_and_version(monkeypatch):
    fail_cli(monkeypatch)
    ipc = FakeIpc(
        connect_result=True,
        detected_path="/p/x.kicad_sch",
        socket_path="ipc:///tmp/kicad/api.sock",
        version="10.99.0-7077-g1501ef4a4b",
    )
    bridge = make_bridge(ipc)
    assert bridge.connect("") is True

    status = bridge.get_status()

    assert status["connected"] is True
    assert status["path"] == "/p/x.kicad_sch"
    assert status["kicad_cli"] == ""
    assert status["has_ipc"] is True
    assert status["socket"] == "ipc:///tmp/kicad/api.sock"
    assert status["version"] == "10.99.0-7077-g1501ef4a4b"


def test_get_status_reports_resolved_cli(monkeypatch):
    resolve_cli(monkeypatch, "/opt/kicad/bin/kicad-cli")
    ipc = FakeIpc()
    bridge = make_bridge(ipc)

    status = bridge.get_status()

    assert status["connected"] is False
    assert status["path"] is None
    assert status["kicad_cli"] == "/opt/kicad/bin/kicad-cli"
    assert status["has_ipc"] is False
    assert status["socket"] is None
    assert status["version"] is None


def test_disconnect_closes_ipc(monkeypatch):
    ipc = FakeIpc(connect_result=True, detected_path="/p/x.kicad_sch")
    bridge = make_bridge(ipc)
    bridge._connected_path = "/p/x.kicad_sch"
    # Annotation cleanup is exercised elsewhere and would touch real kipy;
    # this test isolates the IPC close path.
    monkeypatch.setattr(
        bridge, "clear_cursor_annotations", lambda forget_positions=False: True
    )

    assert bridge.disconnect() is True
    assert ipc.close_calls == 1
    assert bridge.connected_path is None
    assert bridge._has_ipc() is False
