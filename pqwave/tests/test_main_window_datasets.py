"""Window-level dataset list, selection and multi-file load.

Constructing MainWindow only schedules the initial file load on a QTimer, so
these tests drive `_load_initial_files` directly where they need the first file
present before a second one is appended.
"""

from pqwave.ui.main_window import MainWindow
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot, ac_plot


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


def test_failed_open_rolls_back_source_registration(qapp, tmp_path, monkeypatch):
    import pqwave.ui.main_window as main_window_module

    good = tmp_path / "good.raw"
    bad = tmp_path / "bad.raw"
    write_binary_raw(good, [dc_plot("A", 4.5)])
    bad.write_bytes(b"")

    class _SilentBox:
        @staticmethod
        def warning(*args, **kwargs):
            return None

        @staticmethod
        def critical(*args, **kwargs):
            return None

    monkeypatch.setattr(main_window_module, "QMessageBox", _SilentBox)

    w = MainWindow(str(good))
    # ApplicationState is a process-wide singleton and the suite's autouse reset
    # clears datasets/traces but not the source registry; start from a known state.
    w.state.source_files.clear()
    w._load_initial_files()
    w._load_raw_file(str(bad))

    assert len(w.state.source_files) == 1
    assert w.state.source_files[0].path == str(good)
    # Save As Data File must still be considered single-file.
    assert w.menu_manager._save_as_action.isEnabled()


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


def test_ac_complex_derived_variables_are_listed(qapp, tmp_path):
    """AC/complex datasets must expose mag()/real()/imag()/ph() in UI listings."""
    path = tmp_path / "ac.raw"
    write_binary_raw(path, [ac_plot("AC")])
    w = MainWindow(str(path))
    w._load_initial_files()

    listed = [n for names in w._get_variable_groups().values() for n in names]
    assert "mag(v(out))" in listed
    assert "real(v(out))" in listed

    w._update_var_tree()
    root = w._var_tree.topLevelItem(0)
    assert root is not None
    tree_names = [root.child(i).text(0) for i in range(root.childCount())]
    assert "mag(v(out))" in tree_names
    assert "real(v(out))" in tree_names


def test_set_trace_properties_addresses_one_dataset(qapp, tmp_path):
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    ds1, ds2 = w.state.datasets[0], w.state.datasets[1]
    t1 = w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=ds1)
    t2 = w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=ds2)
    assert t1 is not None and t2 is not None

    assert w._set_trace_properties("i(vd)", width=4, dataset=ds1.key)
    assert t1.line_width == 4
    assert t2.line_width != 4
