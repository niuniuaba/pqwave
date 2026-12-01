"""Unit tests for kicad-cli resolution, library environment and simulation.

Hermetic: a fake kicad-cli with a source-install layout is created under
``tmp_path`` and ``subprocess.run`` is monkeypatched, so no KiCad or ngspice
process is started.
"""

import os
import shutil
from types import SimpleNamespace

import pytest

pytest.importorskip("kipy")

from pqwave.bridge.kicad import bridge as bridge_mod  # noqa: E402
from pqwave.bridge.kicad.bridge import KiCadBridge  # noqa: E402
from pqwave.models.state import ApplicationState  # noqa: E402

# ---------------------------------------------------------------------------
# Fakes and helpers
# ---------------------------------------------------------------------------


class FakeIpc:
    """Only the attributes ``get_status`` reads; no socket is opened."""

    def __init__(self):
        self.connected = False
        self.socket_path = None
        self.version = None

    def connect(self, preferred_path: str = "") -> bool:  # pragma: no cover
        return False

    def close(self) -> None:  # pragma: no cover
        self.connected = False


def make_source_install(tmp_path):
    """Create ``<tmp>/bin/kicad-cli`` and ``<tmp>/lib/libkigal.so.1``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "kicad-cli"
    cli.write_text("#!/bin/sh\n")
    cli.chmod(0o755)
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "libkigal.so.1").write_text("")
    return cli, lib_dir


def make_bridge(**kwargs) -> KiCadBridge:
    return KiCadBridge(ipc=FakeIpc(), **kwargs)


def clear_cli_config(monkeypatch) -> None:
    """Make every configured path empty for the current test."""
    state = ApplicationState()
    monkeypatch.setattr(state, "_kicad_config", {}, raising=False)
    monkeypatch.setitem(state.tool_paths, "kicad_cli", "")


# ---------------------------------------------------------------------------
# _resolve_kicad_cli()
# ---------------------------------------------------------------------------


def test_resolve_order_prefers_config_then_tool_paths(tmp_path, monkeypatch):
    cfg_cli = tmp_path / "cfg" / "kicad-cli"
    cfg_cli.parent.mkdir()
    cfg_cli.write_text("")
    tp_cli = tmp_path / "tp" / "kicad-cli"
    tp_cli.parent.mkdir()
    tp_cli.write_text("")

    state = ApplicationState()
    monkeypatch.setattr(
        state, "_kicad_config", {"kicad_cli": str(cfg_cli)}, raising=False
    )
    monkeypatch.setitem(state.tool_paths, "kicad_cli", str(tp_cli))

    bridge = make_bridge()
    assert bridge._resolve_kicad_cli() == str(cfg_cli)


def test_resolve_falls_back_to_source_install(tmp_path, monkeypatch):
    cli, _lib_dir = make_source_install(tmp_path)
    clear_cli_config(monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(bridge_mod, "_SOURCE_KICAD_CLI", str(cli))

    bridge = make_bridge()
    assert bridge._resolve_kicad_cli() == str(cli)


def test_resolve_raises_when_nothing_found(tmp_path, monkeypatch):
    clear_cli_config(monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(
        bridge_mod, "_SOURCE_KICAD_CLI", str(tmp_path / "missing" / "kicad-cli")
    )

    bridge = make_bridge()
    with pytest.raises(FileNotFoundError, match="kicad-cli"):
        bridge._resolve_kicad_cli()


# ---------------------------------------------------------------------------
# _kicad_env()
# ---------------------------------------------------------------------------


def test_env_prepends_source_lib_without_mutating_environ(tmp_path, monkeypatch):
    cli, lib_dir = make_source_install(tmp_path)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/existing")
    before = dict(os.environ)

    bridge = make_bridge()
    env = bridge._kicad_env(str(cli))

    assert env["LD_LIBRARY_PATH"].startswith(str(lib_dir))
    assert env["LD_LIBRARY_PATH"] == f"{lib_dir}{os.pathsep}/existing"
    assert dict(os.environ) == before


def test_env_leaves_system_path_untouched(monkeypatch):
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)

    bridge = make_bridge()
    env = bridge._kicad_env("/usr/bin/kicad-cli")

    assert env == os.environ
    assert "LD_LIBRARY_PATH" not in env


# ---------------------------------------------------------------------------
# export_netlist() / simulate() environment scoping
# ---------------------------------------------------------------------------


def test_export_netlist_passes_env_only_to_kicad_cli(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    cli, lib_dir = make_source_install(tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        out_path = cmd[cmd.index("-o") + 1]
        with open(out_path, "w") as f:
            f.write("* exported\n.end\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", fake_run)

    bridge = make_bridge(kicad_cli_path=str(cli))
    assert bridge.export_netlist(str(sch)) == "* exported\n.end\n"

    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert cmd[0] == str(cli)
    assert kwargs["env"]["LD_LIBRARY_PATH"].startswith(str(lib_dir))


def test_simulate_runs_ngspice_without_kicad_lib_path(tmp_path, monkeypatch):
    sch = tmp_path / "design.kicad_sch"
    sch.write_text("(kicad_sch)")
    cli, lib_dir = make_source_install(tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if "export" in cmd:
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w") as f:
                f.write("* exported\nR1 1 2 1k\n.tran 1u 1m\n.end\n")
        else:
            raw_path = cmd[cmd.index("-r") + 1]
            with open(raw_path, "w") as f:
                f.write("raw")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(
        KiCadBridge, "_resolve_ngspice", lambda self: "/usr/bin/ngspice"
    )

    bridge = make_bridge(kicad_cli_path=str(cli))
    result = bridge.simulate(str(sch))

    assert result["raw_file"] is not None
    assert len(calls) == 2
    export_kwargs = calls[0][1]
    ngspice_kwargs = calls[1][1]
    assert export_kwargs["env"]["LD_LIBRARY_PATH"].startswith(str(lib_dir))
    assert "env" not in ngspice_kwargs


# ---------------------------------------------------------------------------
# get_status()["can_simulate"]
# ---------------------------------------------------------------------------


def test_can_simulate_true_when_connected_and_cli_resolves(monkeypatch):
    monkeypatch.setattr(
        KiCadBridge, "_resolve_kicad_cli", lambda self: "/opt/kicad/bin/kicad-cli"
    )
    bridge = make_bridge()
    bridge._connected_path = "/p/x.kicad_sch"

    status = bridge.get_status()

    assert status["can_simulate"] is True


def test_can_simulate_false_without_cli_or_connection(monkeypatch):
    def missing(self):
        raise FileNotFoundError("kicad-cli not found")

    monkeypatch.setattr(KiCadBridge, "_resolve_kicad_cli", missing)
    bridge = make_bridge()

    # Not connected, no CLI.
    assert bridge.get_status()["can_simulate"] is False

    # Connected, but the CLI does not resolve: still False, never raises.
    bridge._connected_path = "/p/x.kicad_sch"
    assert bridge.get_status()["can_simulate"] is False
