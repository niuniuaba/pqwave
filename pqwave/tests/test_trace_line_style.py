#!/usr/bin/env python3
"""Per-trace line style: model serialization, pen construction and the dialog.

The style is stored as a token string on ``Trace`` (``solid``, ``dash``,
``dot``, ``dashdot``, ``dashdotdot``) and mapped to a Qt pen in
``pqwave.ui.trace_style``.  Load paths must stay backward compatible with
project files written before the field existed.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402

from pqwave.models.trace import AxisAssignment, Trace  # noqa: E402
from pqwave.templates.manager import TemplateManager  # noqa: E402
from pqwave.ui.main_window import MainWindow  # noqa: E402
from pqwave.ui.trace_style import LINE_STYLES, pen_style, trace_pen  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FIXTURE = os.path.join(_ROOT, "tests", "bridge.raw")

# Index 0 is "Default (auto)", 1 is red, 2 is green.
_GREEN = 2
_GREEN_RGB = (0, 255, 0, 255)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def window(app):
    """MainWindow with one trace plotted and the raw file actually loaded."""
    assert os.path.exists(_FIXTURE), f"missing fixture file {_FIXTURE}"
    w = MainWindow(_FIXTURE)
    # Construction only schedules the load on a QTimer; run it directly.
    w._load_initial_files()
    w.show()
    app.processEvents()
    if not w.trace_manager.traces:
        assert w.trace_manager.add_trace(
            "v(ac_p)", w.state.current_x_var, AxisAssignment.Y1
        ), "could not add a trace to the freshly loaded file"
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def open_dialog(window, app):
    """Open the trace-property dialog (it is shown non-blocking) and return it."""
    window.edit_trace_properties()
    app.processEvents()
    dialog = window._trace_props_dialog
    assert dialog is not None and dialog.isVisible(), "dialog did not open"
    return dialog


def button(dialog, text):
    for btn in dialog.findChildren(QPushButton):
        if btn.text() == text:
            return btn
    raise AssertionError(
        f"no {text!r} button in {[b.text() for b in dialog.findChildren(QPushButton)]}"
    )


def _trace(**kw):
    return Trace(
        name="v(out)",
        expression="v(out)",
        x_data=np.array([0.0, 1.0]),
        y_data=np.array([0.0, 1.0]),
        **kw,
    )


def test_line_style_defaults_to_solid():
    assert _trace().line_style == "solid"


def test_line_style_round_trips_both_dicts():
    t = _trace(line_style="dashdot")
    assert Trace.from_dict(t.to_dict()).line_style == "dashdot"
    assert Trace.from_per_file_dict(t.to_per_file_dict()).line_style == "dashdot"


def test_legacy_dict_without_line_style_loads_solid():
    d = _trace().to_per_file_dict()
    del d["line_style"]
    assert Trace.from_per_file_dict(d).line_style == "solid"


def test_pen_style_maps_every_token():
    for token, _label, style in LINE_STYLES:
        assert pen_style(token) is style


def test_pen_style_unknown_token_falls_back_to_solid(caplog):
    assert pen_style("wavy") == Qt.PenStyle.SolidLine
    assert any("wavy" in r.message for r in caplog.records)


def test_trace_pen_carries_colour_width_and_style():
    pen = trace_pen(_trace(color=(255, 0, 0), line_width=3, line_style="dashdot"))
    assert pen.style() == Qt.PenStyle.DashDotLine
    assert pen.width() == 3
    assert pen.color().getRgb()[:3] == (255, 0, 0)


def test_set_trace_properties_applies_style(window, app):
    assert window._set_trace_properties("v(ac_p)", style="dot")
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DotLine
    assert window._state_trace_for_row(0).line_style == "dot"


def test_set_trace_properties_rejects_unknown_style(window, app):
    with pytest.raises(ValueError, match="solid"):
        window._set_trace_properties("v(ac_p)", style="wavy")


def test_set_trace_properties_width_keeps_the_chosen_style(window, app):
    window._set_trace_properties("v(ac_p)", style="dash", width=3)
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DashLine
    assert item.opts["pen"].width() == 3


def test_set_trace_properties_colour_keeps_the_chosen_style(window, app):
    window._set_trace_properties("v(ac_p)", style="dot", color=(255, 0, 0))
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DotLine
    assert item.opts["pen"].color().getRgb()[:3] == (255, 0, 0)


def test_set_trace_properties_colour_alone_keeps_the_chosen_style(window, app):
    window._set_trace_properties("v(ac_p)", style="dashdot")
    window._set_trace_properties("v(ac_p)", color=(255, 0, 0))
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DashDotLine


def test_template_round_trips_line_style(window, app, tmp_path, monkeypatch):
    mgr = TemplateManager(str(tmp_path))
    monkeypatch.setattr(
        type(window.session_api), "_template_manager", lambda self: mgr
    )

    window._set_trace_properties("v(ac_p)", style="dashdot")
    assert window.session_api.save_template("ls_test")["success"]
    # The saved recipe carries the style, not just the colour.
    assert mgr.load("ls_test")["trace_expressions"][0]["line_style"] == "dashdot"

    window._set_trace_properties("v(ac_p)", style="solid")
    window.session_api.load_template("ls_test")
    app.processEvents()
    assert any(t.line_style == "dashdot" for t in window.state.traces)


@pytest.mark.parametrize(
    "style_label,expected_style,expected_token",
    [
        ("Solid", Qt.PenStyle.SolidLine, "solid"),
        ("Dash", Qt.PenStyle.DashLine, "dash"),
        ("Dot", Qt.PenStyle.DotLine, "dot"),
        ("Dash-dot", Qt.PenStyle.DashDotLine, "dashdot"),
        ("Dash-dot-dot", Qt.PenStyle.DashDotDotLine, "dashdotdot"),
    ],
)
def test_dialog_applies_line_style(
    window, app, style_label, expected_style, expected_token
):
    _var, item, _axis = window.trace_manager.traces[0]
    dialog = open_dialog(window, app)
    dialog.style_combo.setCurrentIndex(dialog.style_combo.findText(style_label))
    button(dialog, "Apply").click()
    app.processEvents()
    assert item.opts["pen"].style() == expected_style
    assert window._state_trace_for_row(0).line_style == expected_token


def test_dialog_shows_the_current_style(window, app):
    window._set_trace_properties("v(ac_p)", style="dot")
    dialog = open_dialog(window, app)
    assert dialog.style_combo.currentData() == "dot"


def test_colour_change_keeps_the_chosen_style(window, app):
    window._set_trace_properties("v(ac_p)", style="dashdot")
    dialog = open_dialog(window, app)
    dialog.color_combo.setCurrentIndex(_GREEN)
    button(dialog, "Apply").click()
    app.processEvents()
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DashDotLine
    assert item.opts["pen"].color().getRgb() == _GREEN_RGB


def test_export_linestyle_covers_every_token():
    from pqwave.session.api import _MPL_LINESTYLE

    assert set(_MPL_LINESTYLE) == {token for token, _l, _s in LINE_STYLES}
    assert _MPL_LINESTYLE["dot"] == ":"
