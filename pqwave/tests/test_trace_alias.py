#!/usr/bin/env python3
"""Trace aliases must be visible in the legend and survive re-editing.

Regression: the alias was written to ``Trace.name`` and ``plot_item.opts
['name']``, but ``TraceManager._legend_base_name`` rebuilt the legend label
from ``trace.expression``.  Every legend refresh therefore discarded the
alias, and the property dialog could not find the model trace on a second
edit because it matched ``Trace.name`` (now the alias) against the source
expression.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QListWidget, QPushButton  # noqa: E402

from pqwave.models.trace import AxisAssignment  # noqa: E402
from pqwave.ui.main_window import MainWindow  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FIXTURE = os.path.join(_ROOT, "tests", "bridge.raw")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def window(app):
    assert os.path.exists(_FIXTURE), f"missing fixture file {_FIXTURE}"
    w = MainWindow(_FIXTURE)
    w._load_initial_files()
    w.show()
    app.processEvents()
    if not w.trace_manager.traces:
        assert w.trace_manager.add_trace(
            "v(ac_p)", w.state.current_x_var, AxisAssignment.Y1), "add_trace failed"
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def _legend_text(tm):
    _var, item, _axis = tm.traces[0]
    label = tm.legend.getLabel(item)
    assert label is not None, "legend has no label for the first trace"
    return label.text


def _apply_dialog(window, app, alias):
    window.edit_trace_properties()
    app.processEvents()
    dialog = window._trace_props_dialog
    assert dialog is not None and dialog.isVisible(), "dialog did not open"
    dialog.alias_edit.setText(alias)
    for btn in dialog.findChildren(QPushButton):
        if btn.text() == "Apply":
            btn.click()
            break
    else:
        raise AssertionError("no Apply button in the trace property dialog")
    app.processEvents()
    return dialog


def test_alias_appears_in_the_legend(window, app):
    _apply_dialog(window, app, "MyAlias")
    assert _legend_text(window.trace_manager) == "MyAlias @ Y1"


def test_alias_survives_a_legend_refresh(window, app):
    _apply_dialog(window, app, "Kept")
    # Cursor-value updates and selection changes rebuild the label through the
    # same helper that previously used the expression.
    window.trace_manager.update_legend_cursor_values(None, None)
    app.processEvents()
    assert _legend_text(window.trace_manager) == "Kept @ Y1"
    window.trace_manager._refresh_legend()
    app.processEvents()
    assert _legend_text(window.trace_manager) == "Kept @ Y1"


def test_dialog_shows_the_current_alias(window, app):
    _apply_dialog(window, app, "Shown")
    window.edit_trace_properties()
    app.processEvents()
    dialog = window._trace_props_dialog
    assert dialog.alias_edit.text() == "Shown"
    labels = [dialog.findChild(QListWidget).item(i).text()
              for i in range(dialog.findChild(QListWidget).count())]
    assert any("Shown" in text for text in labels), \
        f"alias missing from the trace list: {labels}"


def test_second_rename_replaces_the_first(window, app):
    _apply_dialog(window, app, "First")
    _apply_dialog(window, app, "Second")
    assert _legend_text(window.trace_manager) == "Second @ Y1"
    names = [t.name for t in window.state.traces]
    assert names == ["Second"], f"stale alias left in state: {names}"
    assert window.state.traces[0].expression == "v(ac_p)"


def test_set_trace_by_expression_after_alias(window, app):
    _apply_dialog(window, app, "Before")
    assert window._set_trace_properties(name="v(ac_p)", alias="After") is True
    app.processEvents()
    assert _legend_text(window.trace_manager) == "After @ Y1"


def test_set_trace_by_alias_after_alias(window, app):
    _apply_dialog(window, app, "ByAlias")
    assert window._set_trace_properties(name="ByAlias", alias="Renamed") is True
    app.processEvents()
    assert _legend_text(window.trace_manager) == "Renamed @ Y1"


def test_remove_trace_after_alias_clears_state(window, app):
    _apply_dialog(window, app, "Doomed")
    assert window.trace_manager.remove_trace_by_variable_name("v(ac_p)")
    app.processEvents()
    assert window.trace_manager.traces == []
    assert window.trace_manager.state_traces == [], \
        "aliased trace left a ghost behind in state"


def _overlay_window(qapp, tmp_path, monkeypatch):
    """Window with two datasets and one overlaid trace per dataset."""
    import pqwave.ui.main_window as main_window_module
    from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

    class _SilentBox:
        @classmethod
        def warning(cls, *args, **kwargs):
            return None

    a = tmp_path / "a.raw"
    b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a))
    w._load_initial_files()
    w._load_raw_file(str(b))
    monkeypatch.setattr(main_window_module, "QMessageBox", _SilentBox)
    added, skipped = w._apply_overlay(
        "-i(vd)", "v-sweep", "Y1", [w.state.datasets[0], w.state.datasets[1]]
    )
    assert (len(added), skipped) == (2, [])
    qapp.processEvents()
    return w


def _legend_texts(tm):
    texts = []
    for _var, item, _axis in tm.traces:
        label = tm.legend.getLabel(item)
        texts.append(label.text if label is not None else None)
    return texts


def test_overlay_labels_keep_the_qualifier_without_aliases(
    qapp, tmp_path, monkeypatch
):
    w = _overlay_window(qapp, tmp_path, monkeypatch)
    try:
        texts = _legend_texts(w.trace_manager)
        assert all(" · " in text for text in texts), texts
    finally:
        w.close()
        w.deleteLater()


def test_alias_replaces_the_qualifier_in_the_legend(qapp, tmp_path, monkeypatch):
    w = _overlay_window(qapp, tmp_path, monkeypatch)
    try:
        datasets = list(w.state.datasets)
        assert w._set_trace_properties(
            name="-i(vd)", alias="Low", dataset=datasets[0].key
        )
        assert w._set_trace_properties(
            name="-i(vd)", alias="High", dataset=datasets[1].key
        )
        qapp.processEvents()
        assert _legend_texts(w.trace_manager) == ["Low @ Y1", "High @ Y1"]
    finally:
        w.close()
        w.deleteLater()


def test_digital_recreate_after_alias(window, app):
    _apply_dialog(window, app, "Digital")
    tm = window.trace_manager
    trace = tm.state_traces[0]
    trace.trace_type = "digital"
    _var, old_item, _axis = tm.traces[0]
    tm.recreate_all_digital()
    app.processEvents()
    assert tm.traces[0][1] is not old_item, \
        "aliased digital trace was skipped by recreate_all_digital"
    assert _legend_text(tm).startswith("Digital "), \
        f"alias lost during recreate: {_legend_text(tm)!r}"
