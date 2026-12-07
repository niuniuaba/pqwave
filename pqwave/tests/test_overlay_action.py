"""Overlay action: one trace per selected dataset, skips reported not fatal."""

import pqwave.ui.main_window as main_window_module
from pqwave.ui.main_window import MainWindow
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
