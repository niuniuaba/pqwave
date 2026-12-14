"""Map a trace's stored line-style token to a Qt pen.

The token lives on ``Trace.line_style`` so the model stays Qt-free and the
saved project files stay readable.  This module is the only place where a
token becomes a ``Qt.PenStyle``.
"""

import logging
from typing import List, Tuple

import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPen

from pqwave.models.trace import Trace

logger = logging.getLogger(__name__)

#: ``(token, dialog label, Qt pen style)`` in menu order.
LINE_STYLES: List[Tuple[str, str, "Qt.PenStyle"]] = [
    ("solid", "Solid", Qt.PenStyle.SolidLine),
    ("dash", "Dash", Qt.PenStyle.DashLine),
    ("dot", "Dot", Qt.PenStyle.DotLine),
    ("dashdot", "Dash-dot", Qt.PenStyle.DashDotLine),
    ("dashdotdot", "Dash-dot-dot", Qt.PenStyle.DashDotDotLine),
]

_BY_TOKEN = {token: style for token, _label, style in LINE_STYLES}
_SOLID = Qt.PenStyle.SolidLine


def pen_style(token: str) -> Qt.PenStyle:
    """Return the Qt pen style for *token*.

    Unknown or empty tokens fall back to solid and log a warning.  This is
    the load path, so it must never raise on a hand-edited project file.
    """
    if not token:
        return _SOLID
    style = _BY_TOKEN.get(token.lower())
    if style is None:
        logger.warning("unknown line style %r; using solid", token)
        return _SOLID
    return style


def trace_pen(trace: Trace) -> QPen:
    """Build the pen a trace is drawn with: colour, width and style."""
    return pg.mkPen(
        color=trace.color,
        width=trace.line_width,
        style=pen_style(trace.line_style),
    )
