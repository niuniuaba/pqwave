"""KiCad-specific SchematicBridge implementation.

Uses kicad-cli for netlist export and ngspice for simulation.
Connection, cross-probe and back-annotation run over the KiCad IPC API
through :class:`~pqwave.bridge.kicad.ipc.KiCadIpc` and
:class:`~pqwave.bridge.kicad.probe.KiCadProbe`; kicad-python (kipy) is
imported lazily so file-based simulation does not need it at module
import time.
"""

import logging
import os
import re
import shutil
import subprocess
from typing import TYPE_CHECKING, Optional

from pqwave.bridge.schem_bridge import SchematicBridge, NetlistFix, resolve_ngspice
from pqwave.bridge.kicad.fixes import (
    StripSlashes, FixDiodePins, FixBJTPins, MoveControlBlock,
)
from pqwave.bridge.netlist_postprocessor import NetlistPostProcessor
from pqwave.models.state import ApplicationState

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pqwave.bridge.kicad.ipc import KiCadIpc

_log = logging.getLogger(__name__)

#: Fallback location of a source-built KiCad (``kicad-cli`` next to the
#: local build tree). Tests monkeypatch this constant.
_SOURCE_KICAD_CLI = os.path.expanduser("~/Apps/kicad/bin/kicad-cli")


class KiCadBridge(SchematicBridge):
    """SchematicBridge for KiCad Eeschema.

    Simulation pipeline:
      1. Export SPICE netlist via kicad-cli
      2. Post-process (slash stripping, diode/BJT pin fixes, control block)
      3. Run ngspice -b -r output.raw
      4. Load .raw results

    Cross-probe and back-annotation go through the KiCad IPC API
    (KiCad 10.99+ with the API server enabled) and are independent of
    the simulation capability: a bridge can be connected for simulation
    with ``has_ipc`` false.
    """

    def __init__(self, kicad_cli_path: str = "", ngspice_path: str = "",
                 ipc: "KiCadIpc | None" = None):
        super().__init__()
        self._kicad_cli = kicad_cli_path
        self._ngspice = ngspice_path
        self._connected_path: str | None = None

        # IPC connection and cross-probe delegate. Imported here rather than
        # at module scope: kipy is optional for file-based simulation, so
        # importing this module must not require it.
        if ipc is None:
            from pqwave.bridge.kicad.ipc import KiCadIpc
            ipc = KiCadIpc()
        self._ipc = ipc
        from pqwave.bridge.kicad.probe import KiCadProbe
        self._probe = KiCadProbe(self._ipc)

        # IPC back-annotation state (lazy-initialised)
        self._last_ipc_error: str | None = None  # diagnostic for last IPC failure
        self._dc_ids: dict[str, str] = {}  # lower net name → KIID (DC annotate)
        self._cursor_ids: dict[str, tuple[str | None, int, int]] = {}  # lower → (KIID|None, x, y)
        self._net_positions_cache: dict[str, tuple[int, int]] | None = None

    # ---- SchematicBridge implementation ----

    def _sim_dir(self, sch_path: str) -> str:
        """Return the simulation output directory (next to the schematic)."""
        sch_dir = os.path.dirname(os.path.abspath(sch_path))
        sim_dir = os.path.join(sch_dir, "simulation")
        os.makedirs(sim_dir, exist_ok=True)
        return sim_dir

    def _sch_basename(self, sch_path: str) -> str:
        return os.path.splitext(os.path.basename(sch_path))[0]

    def export_netlist(self, sch_path: str) -> str:
        """Export SPICE netlist from a .kicad_sch file via kicad-cli."""
        kicad_cli = self._resolve_kicad_cli()
        sim_dir = self._sim_dir(sch_path)
        basename = self._sch_basename(sch_path)
        cir_path = os.path.join(sim_dir, f"{basename}.cir")

        result = subprocess.run(
            [kicad_cli, "sch", "export", "netlist", "--format", "spice",
             "-o", cir_path, sch_path],
            capture_output=True, text=True, timeout=30,
            env=self._kicad_env(kicad_cli),
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"kicad-cli failed with code {result.returncode}: {result.stderr}"
            )
        if not os.path.isfile(cir_path):
            raise RuntimeError(
                f"kicad-cli exited 0 but no output at {cir_path}: {result.stderr}"
            )
        with open(cir_path, "r") as f:
            return f.read()

    def get_netlist_fixes(self) -> list[NetlistFix]:
        """Return KiCad-specific fixes in the correct order."""
        return [StripSlashes(), FixDiodePins(), FixBJTPins(), MoveControlBlock()]

    def probe_net(self, net_name: str) -> bool:
        """Highlight *net_name* in Eeschema; False when not acknowledged."""
        return self._probe.probe_net(net_name)

    def probe_part(self, ref: str, pin: Optional[str] = None) -> bool:
        """Select *ref* (optionally a pin) in Eeschema."""
        return self._probe.probe_part(ref, pin)

    def clear_probe(self) -> bool:
        """Clear Eeschema's selection and net highlight."""
        return self._probe.clear()

    def detect_tool(self) -> Optional[str]:
        try:
            return self._resolve_kicad_cli()
        except FileNotFoundError:
            return None

    def is_tool_running(self) -> bool:
        """Check if a KiCad process is running via pgrep or pidof."""
        for cmd in (["pgrep", "-x", "kicad"], ["pidof", "kicad"]):
            try:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=5
                )
                if result.returncode == 0:
                    return True
            except (FileNotFoundError, subprocess.TimeoutExpired):
                continue
        return False

    def get_watch_extensions(self) -> list[str]:
        return [".kicad_sch"]

    # ---- Connection state ----

    @property
    def connected_path(self) -> Optional[str]:
        return self._connected_path

    def get_status(self) -> dict:
        """Return current connection state for the control bar.

        Never raises: an unresolved ``kicad-cli`` is reported as ``""`` and
        IPC fields are ``None`` when no session is attached. ``can_simulate``
        is true only when both a schematic is connected and ``kicad-cli``
        resolves.
        """
        try:
            kicad_cli = self._resolve_kicad_cli()
        except Exception as e:
            _log.debug("kicad-cli not resolved for status: %s", e)
            kicad_cli = ""
        return {
            "connected": self._connected_path is not None,
            "path": self._connected_path,
            "kicad_cli": kicad_cli,
            "can_simulate": self._connected_path is not None and bool(kicad_cli),
            "has_ipc": self._has_ipc(),
            "socket": getattr(self._ipc, "socket_path", None),
            "version": getattr(self._ipc, "version", None),
        }

    def connect(self, sch_path: str = "") -> bool:
        """Attach the bridge to a schematic and, when possible, to Eeschema.

        The two capabilities are independent:

        * An explicit *sch_path* only needs to exist and to have ``kicad-cli``
          available for simulation. If the open Eeschema document is a
          different schematic, IPC stays unattached but the connection
          succeeds for file-based simulation.
        * Without a path, IPC is mandatory: the schematic open in Eeschema
          is auto-detected, and ``False`` is returned when no session can be
          attached.
        """
        # A failed reconnect must not keep reporting the previous schematic.
        self._connected_path = None
        explicit = os.path.abspath(sch_path) if sch_path else ""
        if explicit and not os.path.isfile(explicit):
            _log.error("Schematic not found: %s", sch_path)
            return False

        try:
            self._resolve_kicad_cli()
            cli_ok = True
        except FileNotFoundError:
            cli_ok = False
            _log.warning(
                "kicad-cli not found — IPC-only connection, simulation "
                "will be unavailable"
            )

        ipc_ok = self._ipc.connect(explicit)
        if ipc_ok:
            self._last_ipc_error = None
            self._connected_path = explicit or self._ipc.detected_path
            _log.info("Connected to %s (IPC attached)", self._connected_path)
            return True

        self._last_ipc_error = self._ipc.last_error
        if explicit:
            if cli_ok:
                self._connected_path = explicit
                _log.info(
                    "Connected to %s for simulation; IPC unavailable: %s",
                    explicit, self._last_ipc_error,
                )
                return True
            _log.error("Cannot connect to %s: %s", explicit, self._last_ipc_error)
            return False

        _log.error(
            "No schematic given and none auto-detected over IPC: %s",
            self._last_ipc_error,
        )
        return False

    def disconnect(self) -> bool:
        """Clear connection state and cursor annotation texts (full forget)."""
        self.clear_cursor_annotations(forget_positions=True)
        self._net_positions_cache = None
        try:
            self._ipc.close()
        except Exception as e:
            _log.debug("IPC close error: %s", e)
        self._connected_path = None
        return True

    # ---- Simulation pipeline ----

    def simulate(self, sch_path: str, raw_output: Optional[str] = None) -> dict:
        """Run the full pipeline: export → post-process → ngspice → .raw.

        Output files go into a ``simulation/`` subdirectory next to the
        schematic (matching xschem's local-netlist-dir convention).
        """
        sim_dir = self._sim_dir(sch_path)
        basename = self._sch_basename(sch_path)

        netlist = self.export_netlist(sch_path)
        context = self._build_context(sch_path)

        processor = NetlistPostProcessor(self.get_netlist_fixes())
        fix_info = [
            entry["detail"]
            for entry in processor.dry_run(netlist, context)
        ]
        fixed = processor.process(netlist, context)

        # Write the post-processed netlist into simulation/ dir
        cir_path = os.path.join(sim_dir, f"{basename}.cir")
        with open(cir_path, "w") as f:
            f.write(fixed)

        if raw_output is None:
            raw_output = os.path.join(sim_dir, f"{basename}.raw")

        ngspice = self._resolve_ngspice()
        result = subprocess.run(
            [ngspice, "-b", "-r", raw_output, cir_path],
            capture_output=True, text=True, timeout=300,
        )
        raw_ok = result.returncode == 0 and os.path.exists(raw_output)
        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "raw_file": raw_output if raw_ok else None,
            "netlist": fixed,
            "fix_info": fix_info,
        }

    # ---- Sim.Pins extraction ----

    def _build_context(self, sch_path: str) -> dict:
        """Build the context dict for NetlistFix.apply()."""
        return {"sim_pins": self.extract_sim_pins(sch_path)}

    def extract_sim_pins(self, sch_path: str) -> dict[str, dict[str, str]]:
        """Parse Sim.Pins from a .kicad_sch S-expression file.

        Returns a dict mapping reference designators to pin mappings:
          {"Q1": {"1": "E", "2": "B", "3": "C"}, ...}
        """
        try:
            with open(sch_path, "r") as f:
                content = f.read()
        except OSError:
            return {}

        result = {}
        symbol_blocks = re.findall(
            r"\(\s*symbol\b.*?\(\s*pin\b", content, re.DOTALL
        )
        for block in symbol_blocks:
            ref_m = re.search(r'\(\s*property\s+"Reference"\s+"(\S+)"', block)
            pins_m = re.search(r'\(\s*property\s+"Sim\.Pins"\s+"([^"]+)"', block)
            if ref_m and pins_m:
                ref = ref_m.group(1)
                sim_pins = self._parse_sim_pins_value(pins_m.group(1))
                if sim_pins:
                    result[ref] = sim_pins
        return result

    def _parse_sim_pins_value(self, text: str) -> dict[str, str]:
        """Parse a Sim.Pins value string like "1=K 2=A" into a dict."""
        result = {}
        for part in text.split():
            if "=" in part:
                pin_num, pin_name = part.split("=", 1)
                result[pin_num.strip()] = pin_name.strip()
        return result

    # ---- Tool resolution ----

    def _resolve_kicad_cli(self) -> str:
        """Resolve ``kicad-cli``, preferring explicit configuration.

        Order: constructor arg → ``state._kicad_config["kicad_cli"]`` →
        ``state.tool_paths["kicad_cli"]`` → ``$PATH`` → the local source
        build. A candidate is used only when the file exists.
        """
        if self._kicad_cli and os.path.isfile(self._kicad_cli):
            return self._kicad_cli
        state = ApplicationState()
        configured = (getattr(state, "_kicad_config", None) or {}).get("kicad_cli", "")
        if configured and os.path.isfile(configured):
            return configured
        custom = state.tool_paths.get("kicad_cli", "")
        if custom and os.path.isfile(custom):
            return custom
        found = shutil.which("kicad-cli")
        if found:
            return found
        if os.path.isfile(_SOURCE_KICAD_CLI):
            return _SOURCE_KICAD_CLI
        raise FileNotFoundError(
            "kicad-cli not found. Install KiCad 8.0+ or set the path in "
            "Settings > External Converter Paths."
        )

    def _kicad_env(self, cli: str) -> dict[str, str]:
        """Return a subprocess environment for the *cli* executable.

        A source-built KiCad keeps its shared libraries in ``<prefix>/lib``
        without installing a loader configuration, so ``kicad-cli`` needs
        that directory on ``LD_LIBRARY_PATH``. Only a prefix that actually
        contains the KiCad libraries is modified; a system install is used
        as-is. The caller's ``os.environ`` is never mutated.
        """
        env = os.environ.copy()
        prefix = os.path.dirname(os.path.dirname(os.path.realpath(cli)))
        lib_dir = os.path.join(prefix, "lib")
        try:
            entries = os.listdir(lib_dir)
        except OSError:
            return env
        if not any(
            name.startswith(("libkigal.so", "libkicommon.so"))
            for name in entries
        ):
            return env
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = (
            f"{lib_dir}{os.pathsep}{existing}" if existing else lib_dir
        )
        return env

    def _resolve_ngspice(self) -> str:
        return resolve_ngspice(self._ngspice)

    # ---- IPC back-annotation (KiCad 10+ with IPC API enabled) ----
    # Text item geometry (nanometres).
    _TEXT_SIZE_NM = 1_270_000  # 1.27 mm
    _TEXT_STROKE_NM = 127_000  # 0.127 mm
    _TEXT_OFFSET_NM = 2_540_000  # 2.54 mm below the label
    _FALLBACK_X_NM = 10_000_000
    _FALLBACK_Y_NM = -10_000_000
    _LS_UNLOCKED = 1  # LockedState.LS_UNLOCKED
    _HA_LEFT = 1  # TextAttributes.HA_LEFT
    _VA_CENTER = 2  # TextAttributes.VA_CENTER

    @staticmethod
    def _proto_modules():
        """Import the kipy protobuf modules through the IPC layer.

        ``ipc.py`` is the only module allowed to import ``kipy``; a local
        import also keeps file-based simulation usable without kipy.
        """
        from pqwave.bridge.kicad.ipc import (
            base_types_pb2, editor_commands_pb2, kicad_types, schematic_types_pb2,
        )
        return base_types_pb2, editor_commands_pb2, kicad_types, schematic_types_pb2

    def _has_ipc(self) -> bool:
        """Check whether a KiCad IPC session is attached."""
        return self._ipc.connected

    def _item_header(self, base_types_pb2):
        """Build an ItemHeader targeting the attached schematic document."""
        header = base_types_pb2.ItemHeader()
        document = self._ipc.document
        if document is not None:
            header.document.CopyFrom(document)
        return header

    # ---- annotation text helpers ----

    def _make_text(self, schematic_types_pb2, kiid, x: int, y: int, value: str):
        """Build a SchematicText annotation at ``(x, y)`` nm."""
        text = schematic_types_pb2.SchematicText()
        if kiid is not None:
            text.id.value = kiid
        text.locked = self._LS_UNLOCKED
        text.exclude_from_sim = True
        text.text.text = value
        text.text.position.x_nm = x
        text.text.position.y_nm = y
        text.text.attributes.size.x_nm = self._TEXT_SIZE_NM
        text.text.attributes.size.y_nm = self._TEXT_SIZE_NM
        text.text.attributes.stroke_width.value_nm = self._TEXT_STROKE_NM
        text.text.attributes.horizontal_alignment = self._HA_LEFT
        text.text.attributes.vertical_alignment = self._VA_CENTER
        return text

    def _read_text_positions(self, kiids: list[str]) -> dict[str, tuple[int, int]]:
        """Return ``KIID → (x, y)`` for the schematic texts that still exist.

        KiCad omits missing items from the response and does not preserve
        request order, so results are keyed by the item's own KIID.
        """
        bt, ec, _kt, st = self._proto_modules()
        request = ec.GetItemsById()
        request.header.CopyFrom(self._item_header(bt))
        for kiid in kiids:
            request.items.add().value = kiid
        response = self._ipc.send(request, ec.GetItemsResponse)

        positions: dict[str, tuple[int, int]] = {}
        for item_any in response.items:
            text = st.SchematicText()
            if item_any.Unpack(text) and text.id.value:
                positions[text.id.value] = (
                    text.text.position.x_nm, text.text.position.y_nm)
        return positions

    def _track_created(self, response, order, plan, ids, cursor: bool) -> None:
        """Record KIIDs for texts created by a CreateItems response."""
        _bt, ec, _kt, st = self._proto_modules()
        for index, result in enumerate(response.created_items):
            if index >= len(order):
                break
            lower = order[index]
            if result.status.code != ec.ISC_OK:
                _log.warning(
                    "KiCad rejected annotation for %s: code=%d %s",
                    lower, result.status.code, result.status.error_message)
                continue
            created = st.SchematicText()
            if not result.item.Unpack(created) or not created.id.value:
                _log.warning("Created annotation for %s has no KIID", lower)
                continue
            x, y, _value = plan[lower]
            ids[lower] = (created.id.value, x, y) if cursor else created.id.value

    def _annotate_failed(self, context: str, exc: BaseException) -> bool:
        """Record a failure, closing the IPC only for transport errors."""
        from pqwave.bridge.kicad.ipc import is_connection_error

        self._last_ipc_error = self._ipc.last_error or str(exc)
        if is_connection_error(exc):
            try:
                self._ipc.close()
            except Exception as close_exc:  # pragma: no cover - defensive
                _log.debug("IPC close error: %s", close_exc)
        _log.warning("KiCad %s failed: %s", context, exc)
        return False

    # ---- update-in-place lifecycle ----

    def _annotate(self, voltages: dict[str, float], ids: dict) -> bool:
        """Create, update in place or delete annotation texts for *voltages*.

        *ids* is ``_dc_ids`` (net → KIID) or ``_cursor_ids``
        (net → (KIID | None, x, y)). It is mutated only after each command
        succeeds, so a failed send leaves the tracked IDs intact for retry.
        """
        if not self._has_ipc():
            self._last_ipc_error = (
                self._ipc.last_error
                or "KiCad IPC is not connected to a schematic"
            )
            _log.info("KiCad IPC API not available — skipping back-annotation")
            return False

        bt, ec, _kt, st = self._proto_modules()
        cursor = ids is self._cursor_ids
        wanted = {name.lower(): name for name in voltages}

        # Nets no longer reported: delete their texts, then drop the entries.
        delete_kiids: list[str] = []
        drop_keys: list[str] = []
        for lower, entry in list(ids.items()):
            if lower in wanted:
                continue
            kiid = entry[0] if cursor else entry
            if kiid:
                delete_kiids.append(kiid)
            drop_keys.append(lower)

        # Nets already tracked: re-read each text's current position so a
        # text the user moved stays where the user put it.
        tracked: dict[str, tuple[str, str]] = {}  # lower → (KIID, new text)
        remembered: dict[str, tuple[int, int]] = {}  # cursor recreate anchors
        for lower, name in wanted.items():
            entry = ids.get(lower)
            if entry is None:
                continue
            if cursor:
                kiid, x, y = entry
                remembered[lower] = (x, y)
            else:
                kiid = entry
            if kiid:
                tracked[lower] = (kiid, f"{voltages[name]:.4g}V")

        try:
            current = (
                self._read_text_positions([kiid for kiid, _ in tracked.values()])
                if tracked else {}
            )
        except Exception as exc:
            return self._annotate_failed("reading annotation positions", exc)

        to_update: dict[str, tuple[str, int, int, str]] = {}
        for lower, (kiid, value) in tracked.items():
            position = current.get(kiid)
            if position is not None:
                to_update[lower] = (kiid, position[0], position[1], value)
            # Missing from the response: the user deleted the item. The KIID
            # is dropped when the replacement is created below.

        # Movable texts without a read-back position need a placement source.
        resolve = [
            wanted[lower] for lower in wanted
            if lower not in to_update and lower not in remembered
        ]
        try:
            resolved = self._net_positions(resolve) if resolve else {}
        except Exception as exc:
            return self._annotate_failed("resolving net positions", exc)

        to_create: dict[str, tuple[int, int, str]] = {}
        for index, (lower, name) in enumerate(wanted.items()):
            if lower in to_update:
                continue
            if lower in remembered:
                x, y = remembered[lower]
            elif lower in resolved:
                x = resolved[lower][0]
                y = resolved[lower][1] - self._TEXT_OFFSET_NM
            else:
                x = self._FALLBACK_X_NM
                y = self._FALLBACK_Y_NM - index * self._TEXT_OFFSET_NM
            to_create[lower] = (x, y, f"{voltages[name]:.4g}V")

        try:
            if delete_kiids:
                request = ec.DeleteItems()
                request.header.CopyFrom(self._item_header(bt))
                for kiid in delete_kiids:
                    request.item_ids.add().value = kiid
                self._ipc.send(request, ec.DeleteItemsResponse)
            for lower in drop_keys:
                ids.pop(lower, None)

            if to_update:
                request = ec.UpdateItems()
                request.header.CopyFrom(self._item_header(bt))
                for kiid, x, y, value in to_update.values():
                    request.items.add().Pack(self._make_text(st, kiid, x, y, value))
                self._ipc.send(request, ec.UpdateItemsResponse)
                for lower, (kiid, x, y, _value) in to_update.items():
                    ids[lower] = (kiid, x, y) if cursor else kiid

            if to_create:
                order = list(to_create)
                request = ec.CreateItems()
                request.header.CopyFrom(self._item_header(bt))
                for x, y, value in to_create.values():
                    request.items.add().Pack(self._make_text(st, None, x, y, value))
                response = self._ipc.send(request, ec.CreateItemsResponse)
                self._track_created(response, order, to_create, ids, cursor)
        except Exception as exc:
            return self._annotate_failed("back-annotation", exc)
        return True

    def annotate_dc(self, voltages: dict[str, float]) -> bool:
        """Stamp DC operating-point values onto the schematic as text items.

        Texts already tracked are updated in place at their current position;
        texts the user deleted are recreated; texts for nets that are gone
        are deleted.

        Requires KiCad 10+ with IPC API enabled. Returns False when IPC is
        unavailable or a command fails.
        """
        return self._annotate(voltages, self._dc_ids)

    def annotate_cursor_values(self, voltages: dict[str, float]) -> bool:
        """Stamp cursor trace values near net labels, updating in-place.

        Uses a separate ``_cursor_ids`` map from DC annotations so the two
        modes do not interfere. Positions survive ``clear_cursor_annotations``
        so texts re-appear where they were.
        """
        return self._annotate(voltages, self._cursor_ids)

    # ---- clearing ----

    def clear_cursor_annotations(self, forget_positions: bool = False) -> bool:
        """Remove cursor texts from the schematic.

        By default positions are remembered so texts can be re-created at the
        same spot; ``forget_positions=True`` drops them (disconnect/exit).
        """
        if not self._has_ipc():
            # IPC down — still clear local state on full forget.
            if forget_positions:
                self._cursor_ids.clear()
            return False
        if not self._cursor_ids:
            return True

        bt, ec, _kt, _st = self._proto_modules()
        kiids = [entry[0] for entry in self._cursor_ids.values() if entry[0]]
        try:
            if kiids:
                request = ec.DeleteItems()
                request.header.CopyFrom(self._item_header(bt))
                for kiid in kiids:
                    request.item_ids.add().value = kiid
                self._ipc.send(request, ec.DeleteItemsResponse)
        except Exception as exc:
            return self._annotate_failed("clearing cursor annotations", exc)

        if forget_positions:
            self._cursor_ids.clear()
        else:
            # Keep positions, clear KIIDs only.
            self._cursor_ids = {
                lower: (None, x, y)
                for lower, (_kiid, x, y) in self._cursor_ids.items()
            }
        return True

    def clear_dc_annotations(self) -> bool:
        """Remove DC annotation text from the schematic (``_dc_ids`` only).

        Cursor back-annotation texts follow their own lifecycle (cleared on
        cursor-off / disconnect / exit).
        """
        if not self._has_ipc():
            _log.info("KiCad IPC API not available — skipping clear")
            return False
        if not self._dc_ids:
            return True

        bt, ec, _kt, _st = self._proto_modules()
        try:
            request = ec.DeleteItems()
            request.header.CopyFrom(self._item_header(bt))
            for kiid in self._dc_ids.values():
                request.item_ids.add().value = kiid
            self._ipc.send(request, ec.DeleteItemsResponse)
        except Exception as exc:
            # Preserve IDs for retry on the next annotate.
            return self._annotate_failed("clearing DC annotations", exc)

        _log.info("Cleared %d annotations from schematic", len(self._dc_ids))
        self._dc_ids.clear()
        return True

    # ---- net position resolution ----

    def _net_positions(self, net_names: list[str]) -> dict[str, tuple[int, int]]:
        """Return ``lower net name → (x_nm, y_nm)`` for annotation placement.

        Label positions win (the visual anchor, matching xschem's lab_pin
        approach); unlabelled nets fall back to the bounding-box centre of
        their wire/junction items. Results are cached for the session and
        cleared on disconnect.
        """
        if not self._has_ipc():
            return {}
        from pqwave.bridge.kicad.ipc import is_connection_error

        bt, ec, kt, st = self._proto_modules()
        names = list(dict.fromkeys(net_names))
        cache = self._net_positions_cache
        if cache is None:
            cache = self._net_positions_cache = {}

        positions: dict[str, tuple[int, int]] = {}
        to_query: list[str] = []
        for name in names:
            lower = name.lower()
            if lower in cache:
                positions[lower] = cache[lower]
            else:
                to_query.append(name)
        if not to_query:
            return positions

        header = self._item_header(bt)
        targets = {name.lower() for name in to_query}

        # Pass 1: label anchors.
        try:
            request = ec.GetItems()
            request.header.CopyFrom(header)
            for label_type in (
                kt.KOT_SCH_GLOBAL_LABEL,
                kt.KOT_SCH_HIER_LABEL,
                kt.KOT_SCH_LABEL,
            ):
                request.types.append(label_type)
            response = self._ipc.send(request, ec.GetItemsResponse)
            for item_any in response.items:
                for label_cls in (
                    st.GlobalLabel, st.HierarchicalLabel, st.LocalLabel,
                ):
                    label = label_cls()
                    if not item_any.Unpack(label):
                        continue
                    lower = label.text.text.strip().lower()
                    if lower in targets and lower not in positions:
                        positions[lower] = (
                            label.position.x_nm, label.position.y_nm)
                    break
        except Exception as exc:
            if is_connection_error(exc):
                raise
            _log.warning("KiCad label lookup failed: %s", exc)

        # Pass 2: wire/junction bounding-box centre for unlabelled nets.
        missing = {
            name.lower() for name in to_query
            if name.lower() not in positions
        }
        schematic = self._ipc.schematic
        if missing and schematic is not None:
            try:
                net_kiids = self._net_item_ids(schematic, missing)
                if net_kiids:
                    positions.update(self._bbox_centres(net_kiids))
            except Exception as exc:
                if is_connection_error(exc):
                    raise
                _log.warning("KiCad wire lookup failed: %s", exc)

        for lower, position in positions.items():
            cache[lower] = position
        _log.info("Got positions for %d/%d nets", len(positions), len(names))
        return positions

    @staticmethod
    def _net_item_ids(schematic, wanted: set[str]) -> dict[str, list[str]]:
        """Map net lower-case name → up to six of its member item KIIDs."""
        net_kiids: dict[str, list[str]] = {}
        for net in schematic.get_netlist():
            lower = net.name.lower()
            if lower not in wanted or lower in net_kiids:
                continue
            kiids: list[str] = []
            for sheet in net.sheets:
                for kiid in sheet.items:
                    kiids.append(kiid.value)
                    if len(kiids) >= 6:
                        break
                if len(kiids) >= 6:
                    break
            if kiids:
                net_kiids[lower] = kiids
        return net_kiids

    def _bbox_centres(
        self, net_kiids: dict[str, list[str]]
    ) -> dict[str, tuple[int, int]]:
        """Centre of each net's junction/wire/bus-entry item positions."""
        bt, ec, _kt, st = self._proto_modules()
        request = ec.GetItemsById()
        request.header.CopyFrom(self._item_header(bt))
        owner: dict[str, str] = {}
        for lower, kiids in net_kiids.items():
            for kiid in kiids:
                request.items.add().value = kiid
                owner[kiid] = lower
        response = self._ipc.send(request, ec.GetItemsResponse)

        points: dict[str, list[tuple[int, int]]] = {}
        for item_any in response.items:
            for item_cls, position_of in (
                (st.Junction, lambda item: item.position),
                (st.BusEntry, lambda item: item.position),
                (st.SchematicLine, lambda item: item.start),
            ):
                item = item_cls()
                if not item_any.Unpack(item):
                    continue
                net_lower = owner.get(item.id.value)
                if net_lower is not None:
                    point = position_of(item)
                    points.setdefault(net_lower, []).append(
                        (point.x_nm, point.y_nm))
                break

        centres: dict[str, tuple[int, int]] = {}
        for lower, pts in points.items():
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            centres[lower] = ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)
        return centres
