"""Overlay action: one trace per selected dataset, skips reported not fatal."""

import numpy as np
from PyQt6.QtCore import Qt

import pqwave.ui.main_window as main_window_module
from pqwave.ui.main_window import MainWindow
from pqwave.ui.overlay_dialog import OverlayDialog
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


class _SilentBox:
    """Absorb the summary dialog so the test does not block offscreen."""

    messages = []

    @classmethod
    def warning(cls, *args, **kwargs):
        cls.messages.append((args, kwargs))
        return None


def test_apply_overlay_adds_one_trace_per_dataset_and_reports_skips(
    qapp, tmp_path, monkeypatch
):
    # Build the window and two datasets as in Task 9.
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))

    monkeypatch.setattr(main_window_module, "QMessageBox", _SilentBox)

    added, skipped = w._apply_overlay(
        "i(vd)", "v-sweep", "Y1", [w.state.datasets[0], w.state.datasets[1]]
    )
    assert len(added) == 2
    assert [t.dataset_key for t in added] == [
        w.state.datasets[0].key, w.state.datasets[1].key
    ]
    assert skipped == []
    # A missing X variable is skipped, not fatal. Use an expression that is not
    # already present so the duplicate rule cannot satisfy the skip instead.
    added, skipped = w._apply_overlay(
        "-i(vd)", "v(missing)", "Y1", [w.state.datasets[1]]
    )
    assert added == []
    assert len(skipped) == 1 and skipped[0][0].key == w.state.datasets[1].key
    assert "missing" in skipped[0][1].lower()
    w.close()
    w.deleteLater()


def _positive_dc(title, scale):
    """DC plot whose -i(vd) is strictly positive at every point."""
    return {
        "title": title,
        "plotname": "DC transfer characteristic",
        "variables": [
            ("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage"),
        ],
        "rows": [
            [10.0, -10.0 * scale, 4.5],
            [20.0, -20.0 * scale, 4.5],
            [30.0, -30.0 * scale, 4.5],
        ],
    }


def test_overlay_traces_keep_their_own_data_in_log_y(qapp, tmp_path, monkeypatch):
    """Same expression in two datasets: log Y must not collapse them into one.

    Both overlay traces share the expression string '-i(vd)'. The log-mode
    update used to resolve each plot item by expression alone, so the second
    item was refilled with the first dataset's data.
    """
    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [_positive_dc("A", 4.5)])
    write_binary_raw(b, [_positive_dc("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    monkeypatch.setattr(main_window_module, "QMessageBox", _SilentBox)

    added, skipped = w._apply_overlay(
        "-i(vd)", "v-sweep", "Y1", [w.state.datasets[0], w.state.datasets[1]]
    )
    assert (len(added), skipped) == (2, [])

    tm = w.trace_manager
    tm.set_log_modes(False, True, False)
    tm.update_traces_for_log_mode()

    expected = [np.log10(np.abs(t.y_data) + 1e-300) for t in added]
    rendered = [item.getData()[1] for _, item, _ in tm.traces]
    assert len(rendered) == 2
    assert not np.allclose(rendered[0], rendered[1]), (
        "overlay traces rendered identical data after switching Y to log"
    )
    for got, want in zip(rendered, expected):
        np.testing.assert_allclose(got, want)

    w.close()
    w.deleteLater()


def test_log_y_drops_non_positive_points_from_x_too(qapp, tmp_path):
    """Y<=0 points cannot be drawn in log Y; X must drop the same indices.

    A linear-X trace kept its full X array while the Y array was filtered,
    which made setData raise on a shape mismatch.
    """
    raw = tmp_path / "a.raw"
    write_binary_raw(raw, [dc_plot("A", 4.5)])  # -i(vd) = 0, 4.5, 9
    w = MainWindow(str(raw))
    w._load_initial_files()
    tm = w.trace_manager
    tm.add_trace("-i(vd)", "v-sweep", dataset=w.state.datasets[0])

    tm.set_log_modes(False, True, False)
    tm.update_traces_for_log_mode()

    x, y = tm.traces[0][1].getData()
    np.testing.assert_allclose(x, [10.0, 20.0])
    np.testing.assert_allclose(y, np.log10([4.5, 9.0]))

    w.close()
    w.deleteLater()


def test_overlay_dialog_is_modeless_top_level_window(qapp):
    dialog = OverlayDialog([], "", "")
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    assert dialog.windowType() == Qt.WindowType.Window
    assert dialog.windowFlags() & Qt.WindowType.WindowCloseButtonHint
    dialog.deleteLater()


def test_overlay_dialog_has_its_own_drag_strip(qapp):
    dialog = OverlayDialog([], "", "")
    assert dialog.title_bar.window() is dialog
    assert dialog.title_bar.isVisibleTo(dialog)
    dialog.deleteLater()


def test_overlay_requested_shows_a_modeless_dialog(qapp, tmp_path):
    raw = tmp_path / "a.raw"
    write_binary_raw(raw, [dc_plot("A", 4.5)])
    w = MainWindow(str(raw))
    w._load_initial_files()

    w._on_overlay_requested()

    dialogs = w.findChildren(OverlayDialog)
    assert len(dialogs) == 1
    assert dialogs[0].isVisible()
    assert dialogs[0].windowModality() == Qt.WindowModality.NonModal
    dialogs[0].close()
    w.close()
    w.deleteLater()


def test_overlay_accept_and_close_emit_once(qapp):
    accepted_dialog = OverlayDialog([], "", "")
    accepted = []
    accepted_dialog.accepted.connect(lambda: accepted.append(True))
    accepted_dialog._accept()
    accepted_dialog._accept()
    assert accepted == [True]

    closed_dialog = OverlayDialog([], "", "")
    rejected = []
    closed_dialog.rejected.connect(lambda: rejected.append(True))
    closed_dialog.close()
    closed_dialog.close()
    assert rejected == [True]
    accepted_dialog.deleteLater()
    closed_dialog.deleteLater()
