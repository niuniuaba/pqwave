"""Lepton-EDA SchematicBridge implementation."""

import os
import shutil
import subprocess
from typing import Optional

from pqwave.bridge.schem_bridge import SchematicBridge, NetlistFix, resolve_ngspice
from pqwave.bridge.netlist_postprocessor import NetlistPostProcessor
from pqwave.models.state import ApplicationState


class LeptonBridge(SchematicBridge):
    """SchematicBridge for lepton-eda.

    Uses lepton-netlist -g spice-sdb for netlist export and ngspice
    for simulation. Cross-probe and back-annotation are handled by
    LeptonCrossProbeClient communicating with pqwave-server.scm running
    inside lepton-schematic.
    """

    def __init__(self, lepton_netlist_path: str = "", ngspice_path: str = ""):
        super().__init__()
        self._lepton_netlist = lepton_netlist_path
        self._ngspice = ngspice_path

    # ---- SchematicBridge implementation ----

    def export_netlist(self, sch_path: str) -> str:
        """Export SPICE netlist from a .sch file via lepton-netlist."""
        lepton_netlist = self._resolve_lepton_netlist()
        sch_abs = os.path.abspath(sch_path)
        result = subprocess.run(
            [lepton_netlist, "-g", "spice-sdb", "-o", "-", sch_abs],
            capture_output=True, text=True, timeout=30,
            cwd=os.path.dirname(sch_abs),
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"lepton-netlist failed with code {result.returncode}: {result.stderr}"
            )
        return result.stdout

    def get_netlist_fixes(self) -> list[NetlistFix]:
        """Lepton-eda spice-sdb backend produces clean SPICE -- no fixes needed."""
        return []

    def probe_net(self, net_name: str) -> None:
        self._ensure_cross_probe().probe_net(net_name)

    def probe_part(self, ref: str, pin: Optional[str] = None) -> None:
        self._ensure_cross_probe().probe_part(ref, pin)

    def clear_probe(self) -> None:
        self._ensure_cross_probe().clear()

    def detect_tool(self) -> Optional[str]:
        try:
            return self._resolve_lepton_netlist()
        except FileNotFoundError:
            return None

    def is_tool_running(self) -> bool:
        for cmd in (["pgrep", "-x", "lepton-schematic"], ["pidof", "lepton-schematic"]):
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    return True
            except (FileNotFoundError, subprocess.TimeoutExpired):
                continue
        # lepton-schematic runs as ``guile -s .../lepton-schematic``, so the
        # process name is ``guile`` and the checks above miss it.  The Scheme
        # server only listens while lepton-schematic is running: use that.
        import socket as _socket
        state = ApplicationState()
        port = getattr(state, "_lepton_config", {}).get("port", 9424)
        try:
            sock = _socket.create_connection(("127.0.0.1", port), timeout=0.5)
            sock.close()
            return True
        except OSError:
            return False

    def get_watch_extensions(self) -> list[str]:
        return [".sch"]

    # ---- Simulation pipeline ----

    def simulate(self, sch_path: str, raw_output: Optional[str] = None) -> dict:
        """Run full pipeline: export -> post-process -> ngspice -> .raw.

        Places netlist and .raw output alongside the schematic in a
        ``simulation/`` subdirectory, matching xschem's behaviour.
        """
        # Clear floating labels before export so they don't interfere.
        self._ensure_cross_probe().send_command("$CLEAR:ANNOTATIONS")

        netlist = self.export_netlist(sch_path)
        processor = NetlistPostProcessor(self.get_netlist_fixes())
        fixed = processor.process(netlist)

        sch_dir = os.path.dirname(os.path.abspath(sch_path))
        sim_dir = os.path.join(sch_dir, "simulation")
        os.makedirs(sim_dir, exist_ok=True)

        basename = os.path.splitext(os.path.basename(sch_path))[0]
        cir_path = os.path.join(sim_dir, f"{basename}.cir")
        if raw_output is None:
            raw_output = os.path.join(sim_dir, f"{basename}.raw")
            # Remove stale file so ngspice creates it fresh.
            try:
                os.unlink(raw_output)
            except OSError:
                pass

        # lepton's spice-sdb emits ``.INCLUDE ./Simulation.cmd`` (or an
        # inline ``.control`` block) with commands such as ``ac``/``plot``.
        # In batch mode ngspice ignores ``plot`` and does not fill ``-r``
        # from control-block analyses, so no .raw appears.  Add a ``write``
        # of the current plot to the requested raw path.
        fixed = self._inject_raw_write(fixed, raw_output)

        with open(cir_path, "w") as f:
            f.write(fixed)

        ngspice = self._resolve_ngspice()
        # ngspice 47 prints "binary raw file <path>" for ``-r`` even when the
        # netlist runs its analyses inside a ``.control`` block, and then
        # discards that file.  It also deletes the ``-r`` target when the
        # control block's own ``write`` uses the same path.  Write ``-r``
        # output to a temp name instead: a control-block ``write`` lands at
        # *raw_output* untouched, and plain (.ac/.tran) netlists can be
        # moved into place afterwards.
        tmp_raw = raw_output + ".ngspice-tmp"
        try:
            os.unlink(tmp_raw)
        except OSError:
            pass
        result = subprocess.run(
            [ngspice, "-b", "-r", tmp_raw, cir_path],
            capture_output=True, text=True, timeout=300,
            cwd=sch_dir,
        )
        # A control-block ``write`` produced raw_output directly; otherwise
        # take whatever ngspice put at the temp path (plain .ac/.tran).
        if not (os.path.exists(raw_output) and os.path.getsize(raw_output) > 0):
            if os.path.exists(tmp_raw) and os.path.getsize(tmp_raw) > 0:
                os.replace(tmp_raw, raw_output)
        try:
            os.unlink(tmp_raw)
        except OSError:
            pass
        raw_ok = result.returncode == 0 and os.path.exists(raw_output)
        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "raw_file": raw_output if raw_ok else None,
            "netlist": fixed,
            "fix_info": [],
        }

    # ---- Back-annotation methods ----

    def annotate_dc(self, voltages: dict[str, float]) -> None:
        cp = self._ensure_cross_probe()
        for netname, voltage in voltages.items():
            cp.send_command(f"$ANNOTATE:DC|{netname}|{voltage:.6g}")

    def annotate_label(self, netname: str, text: str, x: int, y: int) -> None:
        cp = self._ensure_cross_probe()
        cp.send_command(f"$ANNOTATE:LABEL|{netname}|{text}|{x}|{y}")

    def clear_annotations(self) -> None:
        """Clear Xa cursor back-annotation labels."""
        self._ensure_cross_probe().send_command("$CLEAR:ANNOTATIONS")

    def clear_dc_stamps(self) -> None:
        """Clear DC operating-point floating-text labels."""
        self._ensure_cross_probe().send_command("$CLEAR:DC")

    # ---- Netlist adaptation ----

    @staticmethod
    def _rewrite_relative_writes(netlist: str, raw_path: str) -> str:
        """Point relative ``write`` file arguments at *raw_path*.

        ngspice resolves a relative ``write`` target against its working
        directory.  ``simulate()`` runs from the schematic directory so
        ``.INCLUDE ./Simulation.cmd`` resolves, which means a script like
        ``write out.raw`` would land next to the schematic while pqwave
        looks in ``simulation/``.
        """
        escaped = raw_path.replace("'", "")
        out = []
        for raw_line in netlist.splitlines(keepends=True):
            line = raw_line.rstrip("\r\n")
            ending = raw_line[len(line):]
            stripped = line.lstrip()
            indent = line[: len(line) - len(stripped)]
            parts = stripped.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "write":
                rest = parts[1]
                arg = rest.lstrip()
                target = None
                tail = ""
                if arg and arg[0] in "'\"":
                    close = arg.find(arg[0], 1)
                    if close > 0:  # keep quoted paths with spaces intact
                        target = arg[: close + 1]
                        tail = arg[close + 1:]
                elif arg:
                    fields = arg.split(None, 1)
                    target = fields[0]
                    tail = f" {fields[1]}" if len(fields) > 1 else ""
                if target:
                    unquoted = target[1:-1] if target[0] in "'\"" else target
                    if unquoted and not unquoted.startswith(("/", "$")):
                        out.append(f"{indent}write '{escaped}'{tail}{ending}")
                        continue
            out.append(raw_line)
        return "".join(out)

    @staticmethod
    def _cleanup_index(netlist: str, endc: int) -> int:
        """Offset of the first ``destroy``/``reset``/``exit`` line before ENDC.

        A write inserted after ``exit`` is dead code, and after ``destroy``/
        ``reset`` there may be no current plot left to write.
        """
        offset = 0
        for line in netlist.splitlines(keepends=True):
            if offset >= endc:
                break
            token = line.lstrip().split(None, 1)
            if token and token[0].lower() in ("destroy", "reset", "exit"):
                return offset
            offset += len(line)
        return endc

    @staticmethod
    def _inject_raw_write(netlist: str, raw_path: str) -> str:
        """Make ngspice batch mode write *raw_path*.

        lepton's spice-sdb output puts analyses in a control block — inline
        or, as in its examples, in ``.INCLUDE ./Simulation.cmd``.  Batch
        mode ignores ``plot`` and does not populate the ``-r`` file for
        control-block analyses, so the raw would never be written.

        When the inline block already contains a ``write``, only its
        relative output paths are redirected (adding a second write would
        be dead code after ``exit``).  Otherwise a ``write`` of the current
        plot is inserted before the block's cleanup (``destroy``/``reset``/
        ``exit``) or its final ``.endc``; with no inline block a separate
        block is added before ``.end`` (covering analyses in an included
        file).
        """
        # ngspice strips single quotes but treats double quotes literally in
        # ``write``, so single-quote the filename (handles spaces).
        escaped = raw_path.replace("'", "")
        command = f"  write '{escaped}' all\n"
        if command in netlist:
            return netlist  # already injected
        lowered = netlist.lower()
        endc = lowered.rfind(".endc")
        if ".control" in lowered and endc >= 0:
            has_write = any(
                (line.lstrip().split(None, 1) or [""])[0].lower() == "write"
                for line in netlist.splitlines()
            )
            if has_write:
                return LeptonBridge._rewrite_relative_writes(netlist, raw_path)
            pos = LeptonBridge._cleanup_index(netlist, endc)
            return netlist[:pos] + command + netlist[pos:]
        block = f"\n.control\n{command}.endc\n"
        # Insert before the final ``.end`` line (not a subcircuit's ``.ends``).
        lines = netlist.splitlines(keepends=True)
        for i in range(len(lines) - 1, -1, -1):
            token = lines[i].strip().lower().split(None, 1)
            if token and token[0] == ".end":
                lines.insert(i, block)
                return "".join(lines)
        return netlist + block

    # ---- Tool resolution ----

    def _resolve_lepton_netlist(self) -> str:
        if self._lepton_netlist and os.path.isfile(self._lepton_netlist):
            return self._lepton_netlist
        state = ApplicationState()
        custom = state.tool_paths.get("lepton_netlist", "")
        if custom and os.path.isfile(custom):
            return custom
        found = shutil.which("lepton-netlist")
        if found:
            return found
        raise FileNotFoundError(
            "lepton-netlist not found. Install lepton-eda or set the path in "
            "Settings > External Converter Paths."
        )

    def _resolve_ngspice(self) -> str:
        return resolve_ngspice(self._ngspice)

    def _ensure_cross_probe(self):
        from pqwave.bridge.lepton.cross_probe import LeptonCrossProbeClient
        if not hasattr(self, "_cross_probe") or self._cross_probe is None:
            self._cross_probe = LeptonCrossProbeClient()
        return self._cross_probe
