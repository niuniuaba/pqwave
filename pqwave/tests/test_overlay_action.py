"""Overlay action: one trace per selected dataset, skips reported not fatal."""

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
