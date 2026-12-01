"""Tests for Lepton-EDA bridge."""

import os
import subprocess

import pytest
from pqwave.bridge.lepton.bridge import LeptonBridge


class TestLeptonBridge:
    def test_get_netlist_fixes_returns_empty(self):
        bridge = LeptonBridge()
        assert bridge.get_netlist_fixes() == []

    def test_get_watch_extensions_returns_sch(self):
        bridge = LeptonBridge()
        assert bridge.get_watch_extensions() == [".sch"]

    def test_detect_tool_returns_path_when_installed(self):
        bridge = LeptonBridge()
        path = bridge.detect_tool()
        assert path is not None
        assert "lepton-netlist" in path

    def test_is_tool_running_returns_bool(self):
        bridge = LeptonBridge()
        assert isinstance(bridge.is_tool_running(), bool)

    def test_simulate_with_invalid_sch_raises(self):
        bridge = LeptonBridge()
        with pytest.raises(Exception):
            bridge.simulate("/nonexistent/file.sch")


class TestLeptonBridgeNetlistExport:
    def test_export_two_stage_amp(self):
        import os
        bridge = LeptonBridge()
        sch = "/home/wing/Apps/lepton-eda.git/examples/TwoStageAmp/TwoStageAmp.sch"
        if not os.path.exists(sch):
            pytest.skip("TwoStageAmp example not available")
        netlist = bridge.export_netlist(sch)
        assert ".end" in netlist
        assert "/Vbase1" not in netlist
        assert "Q1" in netlist or "Q2" in netlist

    @pytest.mark.skip(reason="requires full filesystem access")
    def test_simulate_two_stage_amp(self):
        bridge = LeptonBridge()
        sch = "/home/wing/Apps/lepton-eda.git/examples/TwoStageAmp/TwoStageAmp.sch"
        result = bridge.simulate(sch)
        assert result["returncode"] == 0
        assert result["raw_file"] is not None
        assert ".end" in result["netlist"]


class TestSchemeServerDeployment:
    def test_check_scheme_server_returns_status(self):
        from pqwave.bridge.lepton.cross_probe import check_scheme_server
        status = check_scheme_server()
        assert "installed" in status
        assert "additions_path" in status
        assert "server_scm_path" in status
        assert "menu_scm_path" in status
        assert "needs_update" in status

    def test_bundled_menu_additions_exists(self):
        import os
        from pathlib import Path
        p = Path(__file__).parent.parent.parent / "pqwave" / "bridge" / "lepton" / "menu-additions.scm"
        assert os.path.exists(str(p))

    def test_bundled_scm_exists(self):
        from pqwave.bridge.lepton.cross_probe import _get_package_scm_path
        import os
        assert os.path.exists(_get_package_scm_path())


class TestLeptonSimulateRawHandling:
    """ngspice 47 quirks: a ``.control`` write is the only way it produces
    data, and an ``-r`` target colliding with that write is discarded."""

    def _bridge(self, tmp_path, monkeypatch):
        sch = tmp_path / "c.sch"
        sch.write_text("* schematic\n")
        bridge = LeptonBridge()
        monkeypatch.setattr(bridge, "export_netlist", lambda p: "* n\n.end\n")
        monkeypatch.setattr(bridge, "_resolve_ngspice", lambda: "/usr/bin/ngspice")
        return bridge, sch

    def test_keeps_raw_written_by_control_block(self, tmp_path, monkeypatch):
        bridge, sch = self._bridge(tmp_path, monkeypatch)
        raw = tmp_path / "simulation" / "c.raw"

        def fake_run(cmd, **kwargs):
            raw.parent.mkdir(parents=True, exist_ok=True)
            raw.write_text("control-block data")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(
            "pqwave.bridge.lepton.bridge.subprocess.run", fake_run
        )
        result = bridge.simulate(str(sch))
        assert result["raw_file"] == str(raw)
        assert not os.path.exists(str(raw) + ".ngspice-tmp")

    def test_moves_ngspice_dash_r_output_into_place(self, tmp_path, monkeypatch):
        bridge, sch = self._bridge(tmp_path, monkeypatch)

        def fake_run(cmd, **kwargs):
            # cmd = [ngspice, -b, -r, <tmp_raw>, <cir>]
            with open(cmd[3], "w") as fh:
                fh.write("plain-netlist data")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(
            "pqwave.bridge.lepton.bridge.subprocess.run", fake_run
        )
        result = bridge.simulate(str(sch))
        raw = tmp_path / "simulation" / "c.raw"
        assert result["raw_file"] == str(raw)
        assert raw.read_text() == "plain-netlist data"


class TestInjectRawWrite:
    def test_inline_control_writes_before_endc(self):
        netlist = (
            "* circuit\n.control\n  ac dec 10 1 1k\n  plot v(out)\n"
            ".endc\n.end\n"
        )
        out = LeptonBridge._inject_raw_write(netlist, "/tmp/a b.raw")
        assert "write '/tmp/a b.raw' all" in out
        assert out.lower().rindex("write '") < out.lower().rindex(".endc")
        assert out.count(".control") == 1

    def test_included_control_appends_block_before_end(self):
        netlist = "* circuit\n.INCLUDE ./Simulation.cmd\nR1 1 0 1k\n.end\n"
        out = LeptonBridge._inject_raw_write(netlist, "/tmp/a.raw")
        assert ".control\n  write '/tmp/a.raw' all\n.endc" in out
        assert out.lower().rindex(".endc") < out.lower().rindex("\n.end")

    def test_idempotent(self):
        netlist = "* circuit\n.control\n  op\n.endc\n.end\n"
        once = LeptonBridge._inject_raw_write(netlist, "/tmp/a.raw")
        twice = LeptonBridge._inject_raw_write(once, "/tmp/a.raw")
        assert once == twice
