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

import numpy as np  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402

from pqwave.models.trace import Trace  # noqa: E402
from pqwave.ui.trace_style import LINE_STYLES, pen_style, trace_pen  # noqa: E402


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
