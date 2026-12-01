"""Unit tests for the KiCad IPC client — hermetic, no real socket.

`kipy.KiCad` is monkeypatched throughout; nothing here connects to a running
KiCad instance.
"""

import os
import tempfile

import pytest

pytest.importorskip("kipy")

from kipy.kicad import KiCadVersion  # noqa: E402
from kipy.proto.common.types.base_types_pb2 import (  # noqa: E402
    DocumentSpecifier,
    DocumentType,
)
from kipy.schematic import Schematic  # noqa: E402

from pqwave.bridge.kicad import ipc  # noqa: E402
from pqwave.bridge.kicad.ipc import KiCadIpc  # noqa: E402


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

def make_document(directory: str, name: str) -> DocumentSpecifier:
    """Build a DocumentSpecifier as kipy would return it for a schematic."""
    doc = DocumentSpecifier()
    doc.type = DocumentType.DOCTYPE_SCHEMATIC
    doc.project.path = directory
    doc.project.name = name
    doc.sheet_path.path_human_readable = "/"
    return doc


class FakeClient:
    """Stands in for kipy's KiCadClient — records raw send() calls."""

    def __init__(self):
        self.sent = []

    def send(self, command, response_type):
        self.sent.append((command, response_type))
        return "response"


class FakeKiCad:
    """Stands in for kipy.KiCad."""

    def __init__(self, documents=None, version=None):
        self._client = FakeClient()
        self.documents = list(documents or [])
        self.version = version or KiCadVersion(10, 99, 0, "10.99.0")
        self.closed = False
        self.socket_path = None
        self.doc_type = None

    def get_open_documents(self, doc_type):
        self.doc_type = doc_type
        return self.documents

    def get_version(self):
        return self.version

    def close(self):
        self.closed = True


def install_fake_kipy(monkeypatch, factory):
    """Patch `pqwave.bridge.kicad.ipc.kipy.KiCad` with a per-socket factory.

    `factory(socket_path)` returns a FakeKiCad or raises an exception.
    Returns the list of fakes actually constructed.
    """
    created = []

    def _ctor(socket_path=None, client_name=None, timeout_ms=2000, **kwargs):
        fake = factory(socket_path)
        fake.socket_path = socket_path
        created.append(fake)
        return fake

    monkeypatch.setattr(ipc.kipy, "KiCad", _ctor)
    return created


# ---------------------------------------------------------------------------
# Socket discovery
# ---------------------------------------------------------------------------

def test_candidate_sockets_order(tmp_path, monkeypatch):
    monkeypatch.setenv("KICAD_API_SOCKET", "ipc:///custom.sock")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    (tmp_path / "kicad").mkdir()
    (tmp_path / "kicad" / "api.sock").write_text("")
    (tmp_path / "kicad" / "api-42.sock").write_text("")
    assert KiCadIpc.candidate_sockets() == [
        "ipc:///custom.sock",
        f"ipc://{tmp_path}/kicad/api.sock",
        f"ipc://{tmp_path}/kicad/api-42.sock",
    ]


def test_candidate_sockets_adds_ipc_prefix_and_dedupes(tmp_path, monkeypatch):
    monkeypatch.setenv("KICAD_API_SOCKET", str(tmp_path / "kicad" / "api.sock"))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    (tmp_path / "kicad").mkdir()
    (tmp_path / "kicad" / "api.sock").write_text("")
    # The env value is the same socket as the default candidate, so it must
    # appear once, with the ipc:// prefix added.
    assert KiCadIpc.candidate_sockets() == [f"ipc://{tmp_path}/kicad/api.sock"]


# ---------------------------------------------------------------------------
# connect()
# ---------------------------------------------------------------------------

def test_connect_skips_socket_without_schematic(monkeypatch):
    monkeypatch.setattr(
        KiCadIpc, "candidate_sockets",
        staticmethod(lambda: ["ipc:///first.sock", "ipc:///second.sock"]),
    )
    second = FakeKiCad([make_document("/p/", "x")])

    def factory(socket_path):
        if socket_path == "ipc:///first.sock":
            raise ConnectionError("connection refused")
        return second

    install_fake_kipy(monkeypatch, factory)
    client = KiCadIpc()

    assert client.connect("") is True
    assert client.connected is True
    assert client.socket_path == "ipc:///second.sock"
    assert second.doc_type == DocumentType.DOCTYPE_SCHEMATIC


def test_connect_rejects_older_than_10_99(monkeypatch):
    monkeypatch.setattr(
        KiCadIpc, "candidate_sockets", staticmethod(lambda: ["ipc:///a.sock"])
    )
    fake = FakeKiCad(
        [make_document("/p/", "x")],
        version=KiCadVersion(9, 0, 0, "9.0.0"),
    )
    install_fake_kipy(monkeypatch, lambda socket_path: fake)
    client = KiCadIpc()

    assert client.connect("") is False
    assert client.connected is False
    assert "10.99" in client.last_error
    assert fake.closed is True


def test_connect_matches_preferred_path(monkeypatch):
    monkeypatch.setattr(
        KiCadIpc, "candidate_sockets", staticmethod(lambda: ["ipc:///a.sock"])
    )
    fake = FakeKiCad([make_document("/a/", "a"), make_document("/b/", "b")])
    install_fake_kipy(monkeypatch, lambda socket_path: fake)
    client = KiCadIpc()

    assert client.connect("/b/b.kicad_sch") is True
    assert client.document.project.name == "b"
    assert client.detected_path == "/b/b.kicad_sch"


def test_detected_path_is_the_attached_document(monkeypatch):
    monkeypatch.setattr(
        KiCadIpc, "candidate_sockets", staticmethod(lambda: ["ipc:///a.sock"])
    )
    fake = FakeKiCad([make_document("/p/", "x")])
    install_fake_kipy(monkeypatch, lambda socket_path: fake)
    client = KiCadIpc()

    assert client.connect("") is True
    assert client.detected_path == "/p/x.kicad_sch"
    # sheet_path is cleared so queries cover every sheet
    assert client.document.sheet_path.path_human_readable == ""
    assert isinstance(client.schematic, Schematic)
    assert client.get_open_schematics()[0].project.name == "x"


def test_connect_preferred_path_mismatch_returns_false(tmp_path, monkeypatch):
    monkeypatch.setattr(
        KiCadIpc, "candidate_sockets", staticmethod(lambda: ["ipc:///a.sock"])
    )
    fake = FakeKiCad([make_document("/a/", "a")])
    install_fake_kipy(monkeypatch, lambda socket_path: fake)
    client = KiCadIpc()

    assert client.connect("/b/b.kicad_sch") is False
    assert client.connected is False
    assert "different schematic" in client.last_error
    assert fake.closed is True


# ---------------------------------------------------------------------------
# send()
# ---------------------------------------------------------------------------

def test_send_delegates_to_kipy_client(monkeypatch):
    fake = FakeKiCad()
    client = KiCadIpc()
    client._kicad = fake

    result = client.send("CMD", "RESP")

    assert fake._client.sent == [("CMD", "RESP")]
    assert result == "response"


def test_send_failure_sets_last_error_and_raises(monkeypatch):
    fake = FakeKiCad()

    def _boom(command, response_type):
        raise RuntimeError("socket closed")

    fake._client.send = _boom
    client = KiCadIpc()
    client._kicad = fake

    with pytest.raises(RuntimeError):
        client.send("CMD", "RESP")

    assert "socket closed" in client.last_error
