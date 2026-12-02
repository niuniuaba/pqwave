"""Bundled monochrome toolbar icons, tinted from the active palette.

Assets live in :data:`ICON_DIR` and use the literal token ``currentColor`` for
their stroke colour. Qt's SVG renderer does not resolve that CSS keyword, so
:func:`load_icon` substitutes a concrete hex colour before rasterising.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

ICON_DIR = Path(__file__).resolve().parent / "icons"

# Sizes stored in each QIcon; Qt picks the closest one for the requested size.
_RASTER_SIZES = (16, 20, 24, 32, 48, 64)

TOOLBAR_ICONS: dict[str, str] = {
    "open_file": "open",
    "open_new_window": "new-window",
    "save_current_state": "save",
    "save_as_data_file": "save-as",
    "zoom_in_toolbar": "zoom-in",
    "zoom_out_toolbar": "zoom-out",
    "zoom_to_fit_toolbar": "zoom-fit",
    "auto_range_x_toolbar": "auto-range-x",
    "auto_range_y_toolbar": "auto-range-y",
    "zoom_box_toolbar": "zoom-box",
    "toggle_grids_toolbar": "grid",
    "toggle_cross_hair_toolbar": "crosshair",
    "toggle_x_cursor_a": "cursor-x-a",
    "toggle_x_cursor_b": "cursor-x-b",
    "toggle_y_cursor_A": "cursor-y-a",
    "toggle_y_cursor_B": "cursor-y-b",
}

_cache: dict[tuple[str, str, str], QIcon] = {}


def _render_svg(svg: str, color: QColor, size: int) -> QPixmap | None:
    """Rasterise ``svg`` with ``color`` at ``size`` px; ``None`` if invalid."""
    data = QByteArray(svg.replace("currentColor", color.name()).encode("utf-8"))
    renderer = QSvgRenderer(data)
    if not renderer.isValid():
        return None
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def load_icon(name: str, color: QColor, disabled_color: QColor) -> QIcon | None:
    """Return the icon ``name`` tinted with ``color`` and ``disabled_color``.

    Returns ``None`` when the asset is missing, lacks the ``currentColor``
    token, or fails to parse; the caller supplies the fallback icon.
    """
    key = (name, color.name(), disabled_color.name())
    cached = _cache.get(key)
    if cached is not None:
        return cached

    try:
        svg = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")
    except OSError:
        return None
    if "currentColor" not in svg:
        return None

    icon = QIcon()
    for size in _RASTER_SIZES:
        normal = _render_svg(svg, color, size)
        disabled = _render_svg(svg, disabled_color, size)
        if normal is None or disabled is None:
            return None
        icon.addPixmap(normal, QIcon.Mode.Normal)
        icon.addPixmap(disabled, QIcon.Mode.Disabled)

    _cache[key] = icon
    return icon
