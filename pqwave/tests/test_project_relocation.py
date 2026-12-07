"""A saved project reconnects its traces after the whole folder is moved.

Dataset keys embed the stable ``SourceFile.id`` (``<source_id>#<plot>.<series>``),
so the saved project must reuse that id on load instead of minting a new one.
Otherwise the restored traces point at keys the reloaded datasets no longer
carry.
"""

import json
import os
import shutil

from pqwave.models.state import ApplicationState
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot
from pqwave.ui.main_window import MainWindow


def test_moved_project_reconnects_traces(qapp, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    raw = src / "a.raw"
    write_binary_raw(raw, [dc_plot("A", 4.5)])

    # ApplicationState is a process-wide singleton. The suite's autouse reset
    # clears datasets and traces but not source_files or panels, so without
    # this, sources left by earlier test files would be written into this
    # project by _save_project and then reloaded from here (their tmp dirs
    # still exist), inflating the dataset count.
    state = ApplicationState()
    state.clear_datasets()
    state.source_files.clear()
    state.panels.clear()
    state.panel_order.clear()

    w = MainWindow(str(raw))
    # MainWindow only schedules the initial load on a QTimer, so drive it here.
    w._load_initial_files()
    w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=w.state.datasets[0])
    project = src / "proj.json"
    w._save_project(str(project))
    w.close()

    moved = tmp_path / "moved"
    shutil.copytree(src, moved)

    # ApplicationState is a process-wide singleton that survives w.close(), so
    # stale datasets would let the assertions below pass for the wrong reason.
    # Panel state leaks the same way and would make _restore_panels_from_dict
    # close w2's own panel while keeping the first window's entry.
    w.state.clear_datasets()
    w.state.source_files.clear()
    w.state.panels.clear()
    w.state.panel_order.clear()

    saved = json.loads((moved / "proj.json").read_text(encoding="utf-8"))
    saved_source_id = saved["source_files"][0]["id"]
    assert saved_source_id  # SourceFile.to_dict persists the stable id

    w2 = MainWindow()
    w2._load_project(str(moved / "proj.json"))

    assert len(w2.state.datasets) == 1
    assert len(w2.trace_manager.state_traces) == 1

    ds = w2.state.datasets[0]
    moved_root = os.path.realpath(str(moved))
    assert os.path.realpath(ds.source_path).startswith(moved_root + os.sep)
    assert w2.state.source_files[0].id == saved_source_id
    assert ds.key.startswith(saved_source_id + "#")
    assert w2.trace_manager.state_traces[0].dataset_key == ds.key
