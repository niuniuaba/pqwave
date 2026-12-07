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


class TestSpiceMenuActions:
    """Netlist > SPICE and Simulation > ngspice must not claim success when
    ``lepton-netlist`` fails.

    The real ``menu-additions.scm`` is loaded into Guile with stub
    ``(schematic ...)`` / ``(lepton ...)`` modules and a fake
    ``lepton-netlist`` executable on PATH, so the Scheme control flow runs
    unchanged.  Regression for the bug where a failed export still showed
    "SPICE netlist written".
    """

    @staticmethod
    def _repo_root():
        from pathlib import Path
        return Path(__file__).resolve().parents[2]

    @classmethod
    def _run_action(cls, tmp_path, action, fake_netlist, sch_name="c.sch",
                    fake_ngspice=None):
        import os
        import shutil
        import subprocess
        from pathlib import Path

        guile = shutil.which("guile")
        if guile is None:
            pytest.skip("guile not installed")

        root = cls._repo_root()
        stubs = tmp_path / "stubs"
        bin_dir = tmp_path / "bin"
        work = tmp_path / "work"
        for d in (stubs / "schematic", stubs / "lepton", bin_dir, work):
            d.mkdir(parents=True, exist_ok=True)

        (stubs / "schematic" / "menu.scm").write_text(
            "(define-module (schematic menu))\n"
            "(export %main-menu-list)\n"
            "(define %main-menu-list\n"
            "  (list (list \"_File\" (list (list \"Quit\" 'quit #f)))\n"
            "        (list \"_Netlist\" (list (list \"1 net\" 'net #f)))\n"
            "        (list \"_Help\" (list (list \"About\" 'about #f)))))\n"
        )
        (stubs / "schematic" / "dialog.scm").write_text(
            "(define-module (schematic dialog))\n"
            "(export schematic-message-dialog schematic-error-dialog)\n"
            "(define (schematic-message-dialog message)\n"
            "  (format #t \"MESSAGE:~A\\n\" message))\n"
            "(define* (schematic-error-dialog text #:key secondary-text title)\n"
            "  (format #t \"ERROR:~A\\nSECONDARY:~A\\n\"\n"
            "          text (or secondary-text \"\")))\n"
        )
        (stubs / "lepton" / "page.scm").write_text(
            "(define-module (lepton page))\n"
            "(export active-page page-filename)\n"
            "(define (active-page) (getenv \"PQWAVE_TEST_SCH\"))\n"
            "(define (page-filename p) p)\n"
        )
        (stubs / "lepton" / "log.scm").write_text(
            "(define-module (lepton log))\n"
        )

        fake = bin_dir / "lepton-netlist"
        fake.write_text(fake_netlist)
        fake.chmod(0o755)
        if fake_ngspice is not None:
            ngspice = bin_dir / "ngspice"
            ngspice.write_text(fake_ngspice)
            ngspice.chmod(0o755)

        sch = work / sch_name
        sch.write_text("v 20220529 2\n")

        runner = tmp_path / "run.scm"
        runner.write_text(
            f'(load "{root}/pqwave/bridge/lepton/menu-additions.scm")\n'
            f"({action})\n"
        )

        env = dict(os.environ)
        env["GUILE_LOAD_PATH"] = str(stubs)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["PQWAVE_TEST_SCH"] = str(sch)
        env["GUILE_AUTO_COMPILE"] = "0"
        proc = subprocess.run(
            [guile, "--no-auto-compile", "-s", str(runner)],
            capture_output=True, text=True, timeout=60, env=env,
        )
        return proc, work

    @staticmethod
    def _fake_failure():
        return (
            "#!/bin/sh\n"
            "echo 'fatal: invalid attribute' >&2\n"
            "exit 1\n"
        )

    @staticmethod
    def _fake_success():
        return (
            "#!/bin/sh\n"
            'out=""\n'
            'while [ $# -gt 0 ]; do\n'
            '  case "$1" in\n'
            '    -o) out="$2"; shift 2 ;;\n'
            '    *) shift ;;\n'
            "  esac\n"
            "done\n"
            "printf '* netlist\\n.end\\n' > \"$out\"\n"
        )

    def test_failure_shows_error_and_removes_stale_netlist(self, tmp_path):
        stale = tmp_path / "work" / "simulation" / "c.cir"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("* stale netlist\n")

        proc, work = self._run_action(tmp_path, "&spice-netlist",
                                      self._fake_failure())

        assert proc.returncode == 0, proc.stderr
        assert "ERROR:" in proc.stdout
        assert "MESSAGE:" not in proc.stdout, proc.stdout
        assert "invalid attribute" in proc.stdout, proc.stdout
        assert not (work / "simulation" / "c.cir").exists(), (
            "a failed export must not leave a stale netlist behind")

    def test_success_reports_written_file(self, tmp_path):
        # A path with a space and a single quote exercises shell quoting.
        proc, work = self._run_action(
            tmp_path, "&spice-netlist", self._fake_success(),
            sch_name="it's a dir.sch")

        assert proc.returncode == 0, proc.stderr
        assert "MESSAGE:" in proc.stdout, proc.stdout
        assert "ERROR:" not in proc.stdout, proc.stdout
        assert (work / "simulation" / "it's a dir.cir").read_text() == (
            "* netlist\n.end\n")
        assert not (work / "simulation" / "it's a dir.netlist.log").exists()

    @staticmethod
    def _fake_ngspice_failure():
        return (
            "#!/bin/sh\n"
            "echo 'ngspice: fatal: no such device vds' >&2\n"
            "exit 1\n"
        )

    @staticmethod
    def _fake_ngspice_success():
        return (
            "#!/bin/sh\n"
            'cir="$2"\n'
            'printf "raw data\\n" > "${cir%.cir}.raw"\n'
        )

    def test_simulation_failure_writes_log_referenced_by_dialog(self, tmp_path):
        proc, work = self._run_action(
            tmp_path, "&sim-ngspice", self._fake_success(),
            fake_ngspice=self._fake_ngspice_failure())

        assert proc.returncode == 0, proc.stderr
        assert "ERROR:" in proc.stdout
        log = work / "simulation" / "c.sim.log"
        assert "Full log: " + str(log) in proc.stdout, proc.stdout
        assert log.exists()
        assert "no such device vds" in log.read_text()

    def test_simulation_success_removes_log(self, tmp_path):
        proc, work = self._run_action(
            tmp_path, "&sim-ngspice", self._fake_success(),
            fake_ngspice=self._fake_ngspice_success())

        assert proc.returncode == 0, proc.stderr
        assert "MESSAGE:" in proc.stdout, proc.stdout
        assert (work / "simulation" / "c.raw").exists()
        assert not (work / "simulation" / "c.sim.log").exists()

    @staticmethod
    def _fake_success_with_write():
        return (
            "#!/bin/sh\n"
            'out=""\n'
            'while [ $# -gt 0 ]; do\n'
            '  case "$1" in\n'
            '    -o) out="$2"; shift 2 ;;\n'
            '    *) shift ;;\n'
            "  esac\n"
            "done\n"
            'cat > "$out" <<\'NL\'\n'
            "* netlist\n"
            ".control\n"
            "set appendwrite\n"
            "dc vd 0 1 0.1\n"
            "write 'rel out.raw' i(vd)\n"
            "unset appendwrite\n"
            "exit\n"
            ".endc\n"
            "R1 1 0 1k\n"
            ".end\n"
            "NL\n"
        )

    @staticmethod
    def _fake_ngspice_emulating_write():
        return (
            "#!/bin/sh\n"
            "# $2 is the netlist (argv: -b <cir>)\n"
            "f=$(sed -n \"s/.*write '\\([^']*\\)'.*/\\1/p\" \"$2\" | tail -1)\n"
            '[ -n "$f" ] && printf "raw data\\n" > "$f"\n'
        )

    def test_relative_write_is_redirected_to_simulation(self, tmp_path):
        """A control block that writes a relative path (after ``exit`` our
        injected write is dead) must land in simulation/, not next to the
        schematic."""
        proc, work = self._run_action(
            tmp_path, "&sim-ngspice", self._fake_success_with_write(),
            fake_ngspice=self._fake_ngspice_emulating_write())

        assert proc.returncode == 0, proc.stderr
        assert "MESSAGE:" in proc.stdout, proc.stdout
        raw = work / "simulation" / "c.raw"
        assert raw.exists()
        cir = (work / "simulation" / "c.cir").read_text()
        assert f"write '{raw}' i(vd)" in cir
        assert "rel out.raw" not in cir
        assert not (work / "rel.raw").exists()

    def test_ngspice_not_run_when_export_fails(self, tmp_path):
        marker = tmp_path / "ngspice-ran"
        ngspice = tmp_path / "bin" / "ngspice"
        ngspice.parent.mkdir(parents=True, exist_ok=True)
        ngspice.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 0\n")
        ngspice.chmod(0o755)

        proc, work = self._run_action(tmp_path, "&sim-ngspice",
                                      self._fake_failure())

        assert proc.returncode == 0, proc.stderr
        assert "ERROR:" in proc.stdout
        assert "SPICE netlist failed" in proc.stdout
        assert not marker.exists(), "ngspice must not run on a failed export"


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

    def test_relative_write_target_redirected(self):
        """A user control block that writes a relative file would write next
        to the schematic; redirect it instead of adding a dead write."""
        netlist = (
            "* n\n.control\n  set appendwrite\n  dc vd 0 1 0.1\n"
            "  write rel.raw i(vd)\n  exit\n.endc\nR1 1 0 1k\n.end\n"
        )
        out = LeptonBridge._inject_raw_write(netlist, "/sim/c.raw")
        assert "write '/sim/c.raw' i(vd)" in out
        assert "write rel.raw" not in out
        assert "write '/sim/c.raw' all" not in out

    def test_quoted_write_target_with_space_redirected(self):
        netlist = (
            "* n\n.control\n  write 'my out.raw' i(vd)\n  exit\n"
            ".endc\n.end\n"
        )
        out = LeptonBridge._inject_raw_write(netlist, "/sim/c.raw")
        assert "write '/sim/c.raw' i(vd)" in out
        assert "my out.raw" not in out

    def test_injected_write_precedes_cleanup(self):
        netlist = (
            "* n\n.control\n  dc vd 0 1 0.1\n  destroy all\n  exit\n"
            ".endc\n.end\n"
        )
        out = LeptonBridge._inject_raw_write(netlist, "/sim/c.raw")
        assert out.index("write '/sim/c.raw' all") < out.index("destroy all")
