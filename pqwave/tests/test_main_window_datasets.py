"""Window-level dataset list, selection and multi-file load.

Constructing MainWindow only schedules the initial file load on a QTimer, so
these tests drive `_load_initial_files` directly where they need the first file
present before a second one is appended.
"""

from pqwave.ui.main_window import MainWindow
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


def test_two_files_are_both_listed(qapp, tmp_path):
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    assert w.control_panel.dataset_combo.count() == 2
    assert "a.raw" in w.control_panel.dataset_combo.itemText(0)
    assert "b.raw" in w.control_panel.dataset_combo.itemText(1)


def test_selecting_a_dataset_changes_the_variable_source(qapp, tmp_path):
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    w._on_dataset_changed(1)
    assert w.trace_manager.active_dataset.key == w.state.datasets[1].key
    assert w._get_variable_groups()


def test_close_dataset_removes_only_its_traces(qapp, tmp_path):
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=w.state.datasets[1])
    w._on_dataset_changed(0)
    w._on_close_dataset()
    assert len(w.state.datasets) == 1
    assert w.state.datasets[0].source_label == "b.raw"
    assert len(w.trace_manager.state_traces) == 1
