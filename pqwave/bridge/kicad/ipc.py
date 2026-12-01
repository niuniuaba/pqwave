"""KiCad IPC client: socket discovery, document resolution and raw commands.

This is the only bridge module allowed to import ``kipy``. Later modules use
``KiCadIpc`` and the re-exported ``cross_probe_pb2`` so the dependency stays
in one place.
"""

from __future__ import annotations

import glob
import os
import tempfile
from typing import Any

import kipy
from kipy.errors import ConnectionError as KipyConnectionError
from kipy.kicad import KiCadVersion
from kipy.proto.common import types as kicad_types  # noqa: F401
from kipy.proto.common.commands import editor_commands_pb2  # noqa: F401
from kipy.proto.common.types import base_types_pb2  # noqa: F401
from kipy.proto.common.types.base_types_pb2 import DocumentSpecifier, DocumentType
from kipy.proto.internal import cross_probe_commands_pb2 as cross_probe_pb2  # noqa: F401
from kipy.proto.schematic import schematic_types_pb2  # noqa: F401
from kipy.schematic import Schematic

#: KiCad versions older than this lack the schematic cross-probe handlers.
MIN_KICAD_VERSION = KiCadVersion(10, 99, 0, "")

SCHEMATIC_SUFFIX = ".kicad_sch"
IPC_PREFIX = "ipc://"


def is_connection_error(exc: BaseException) -> bool:
    """True when *exc* means the IPC transport itself failed.

    Only transport failures (socket gone, timeout, OS-level error) justify a
    reconnect. Protocol-level rejections (``kipy.errors.ApiError``) do not.
    """
    return isinstance(exc, (KipyConnectionError, ConnectionError, TimeoutError, OSError))


class KiCadIpc:
    """Thin wrapper around ``kipy.KiCad`` for one attached schematic.

    Construction never touches the network; ``connect()`` discovers a socket,
    resolves the open schematic, gates on the KiCad version and keeps the
    client for later ``send()`` calls.
    """

    def __init__(self, timeout_ms: int = 3000, client_name: str = "pqwave-kicad-bridge"):
        self._timeout_ms = timeout_ms
        self._client_name = client_name
        self._kicad: kipy.KiCad | None = None
        self._document: DocumentSpecifier | None = None
        self._version: KiCadVersion | None = None
        self._socket_path: str | None = None
        self._detected_path: str | None = None
        self.last_error: str | None = None

    # ---- state -----------------------------------------------------------

    @property
    def connected(self) -> bool:
        """True when a socket and an attached schematic are both cached."""
        return self._kicad is not None and self._document is not None

    @property
    def socket_path(self) -> str | None:
        return self._socket_path

    @property
    def version(self) -> str | None:
        return self._version.full_version if self._version is not None else None

    @property
    def document(self) -> DocumentSpecifier | None:
        return self._document

    @property
    def schematic(self) -> Schematic | None:
        kicad = self._kicad
        document = self._document
        if kicad is None or document is None:
            return None
        return Schematic(kicad._client, document)

    @property
    def detected_path(self) -> str | None:
        """Absolute ``.kicad_sch`` path of the attached document."""
        return self._detected_path

    # ---- discovery -------------------------------------------------------

    @staticmethod
    def candidate_sockets() -> list[str]:
        """Sockets to try, in order: env override, default, extra instances."""
        candidates: list[str] = []

        override = os.environ.get("KICAD_API_SOCKET")
        if override:
            candidates.append(override if override.startswith(IPC_PREFIX)
                              else IPC_PREFIX + override)

        temp_root = os.path.join(tempfile.gettempdir(), "kicad")
        candidates.append(IPC_PREFIX + os.path.join(temp_root, "api.sock"))
        for path in sorted(glob.glob(os.path.join(temp_root, "api-*.sock"))):
            candidates.append(IPC_PREFIX + path)

        deduped: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            if candidate not in seen:
                seen.add(candidate)
                deduped.append(candidate)
        return deduped

    # ---- connection ------------------------------------------------------

    def connect(self, preferred_path: str = "") -> bool:
        """Attach to a running KiCad 10.99+ with an open schematic.

        ``preferred_path`` selects among several open schematics; an empty
        string accepts the first one. Returns False and leaves ``last_error``
        set on any failure.
        """
        self.close()
        self.last_error = None
        preferred = os.path.abspath(preferred_path) if preferred_path else ""

        for candidate in self.candidate_sockets():
            try:
                kicad = kipy.KiCad(
                    socket_path=candidate,
                    client_name=self._client_name,
                    timeout_ms=self._timeout_ms,
                )
            except Exception as exc:  # nng/kipy raise several types
                self.last_error = f"could not connect to {candidate}: {exc}"
                continue

            try:
                documents = list(kicad.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC))
            except Exception as exc:
                self._discard(kicad)
                self.last_error = f"could not list open schematics on {candidate}: {exc}"
                continue

            if not documents:
                self._discard(kicad)
                self.last_error = f"no schematic is open in Eeschema ({candidate})"
                continue

            try:
                version = kicad.get_version()
            except Exception as exc:
                self._discard(kicad)
                self.last_error = f"could not read KiCad version on {candidate}: {exc}"
                continue

            if not (version >= MIN_KICAD_VERSION):
                self._discard(kicad)
                self.last_error = (
                    f"KiCad {version.full_version} is too old; the bridge requires "
                    f"KiCad 10.99 or newer"
                )
                continue

            document = self._select_document(documents, preferred)
            if document is None:
                self._discard(kicad)
                self.last_error = (
                    "Eeschema has a different schematic open; open the requested "
                    "schematic or connect without a path"
                )
                return False

            document.ClearField("sheet_path")  # queries must cover every sheet
            self._kicad = kicad
            self._document = document
            self._version = version
            self._socket_path = candidate
            self._detected_path = preferred or os.path.join(
                document.project.path, document.project.name + SCHEMATIC_SUFFIX
            )
            return True

        if self.last_error is None:
            self.last_error = "no KiCad API socket found; is Eeschema running with the API enabled?"
        return False

    def close(self) -> None:
        """Close the client and forget the attached document."""
        if self._kicad is not None:
            self._discard(self._kicad)
        self._kicad = None
        self._document = None
        self._version = None
        self._socket_path = None
        self._detected_path = None

    # ---- commands --------------------------------------------------------

    def send(self, command: Any, response_type: Any) -> Any:
        """Send a raw proto command, recording and re-raising failures."""
        if self._kicad is None:
            self.last_error = "KiCad IPC is not connected"
            raise RuntimeError(self.last_error)
        try:
            return self._kicad._client.send(command, response_type)
        except Exception as exc:
            self.last_error = f"IPC command failed: {exc}"
            raise

    def get_open_schematics(self) -> list[DocumentSpecifier]:
        """Open schematics reported by the connected KiCad, if any."""
        if self._kicad is None:
            return []
        try:
            return list(self._kicad.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC))
        except Exception as exc:
            self.last_error = f"could not list open schematics: {exc}"
            return []

    # ---- helpers ---------------------------------------------------------

    @staticmethod
    def _discard(kicad: kipy.KiCad) -> None:
        try:
            kicad.close()
        except Exception:
            pass

    @staticmethod
    def _select_document(
        documents: list[DocumentSpecifier], preferred_path: str
    ) -> DocumentSpecifier | None:
        if not preferred_path:
            return documents[0]
        for document in documents:
            if KiCadIpc._matches_preferred(document, preferred_path):
                return document
        return None

    @staticmethod
    def _matches_preferred(document: DocumentSpecifier, preferred_path: str) -> bool:
        preferred_dir = os.path.realpath(os.path.dirname(os.path.abspath(preferred_path)))
        project_dir = os.path.realpath(document.project.path).rstrip(os.sep)
        name = os.path.basename(preferred_path)
        if name.endswith(SCHEMATIC_SUFFIX):
            name = name[: -len(SCHEMATIC_SUFFIX)]
        return preferred_dir == project_dir and name == document.project.name
