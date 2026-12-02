"""Bundled toolbar icons: assets are present, valid, and palette-tinted."""

from collections import Counter

from PyQt6.QtCore import QByteArray, QSize
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtSvg import QSvgRenderer

from pqwave.ui.icons import ICON_DIR, TOOLBAR_ICONS, load_icon

NORMAL = QColor("#d8dee9")
DISABLED = QColor("#4c566a")


def _dominant_opaque_rgb(pixmap):
    image = pixmap.toImage()
    counts = Counter(
        image.pixelColor(x, y).getRgb()[:3]
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() == 255
    )
    assert counts, "icon rendered no fully opaque pixels"
    return counts.most_common(1)[0][0]


def test_every_toolbar_asset_exists_and_parses():
    assert len(TOOLBAR_ICONS) == 16
    for asset in TOOLBAR_ICONS.values():
        path = ICON_DIR / f"{asset}.svg"
        assert path.is_file(), asset
        text = path.read_text(encoding="utf-8")
        assert "currentColor" in text, asset
        assert QSvgRenderer(QByteArray(text.encode("utf-8"))).isValid(), asset


def test_load_icon_tints_normal_pixmap():
    icon = load_icon("zoom-in", NORMAL, DISABLED)
    assert icon is not None
    assert _dominant_opaque_rgb(icon.pixmap(48, 48)) == (0xD8, 0xDE, 0xE9)


def test_load_icon_tints_disabled_pixmap():
    icon = load_icon("zoom-in", NORMAL, DISABLED)
    assert icon is not None
    disabled = icon.pixmap(48, 48, QIcon.Mode.Disabled)
    assert _dominant_opaque_rgb(disabled) == (0x4C, 0x56, 0x6A)


def test_load_icon_supplies_high_dpi_pixmap():
    icon = load_icon("zoom-in", NORMAL, DISABLED)
    assert icon is not None
    assert icon.pixmap(QSize(24, 24), 2.0).width() == 48


def test_load_icon_unknown_name_returns_none():
    assert load_icon("does-not-exist", NORMAL, DISABLED) is None


def test_toolbar_icons_follow_parent_palette(qapp):
    from PyQt6.QtGui import QPalette
    from PyQt6.QtWidgets import QMainWindow

    from pqwave.ui.menu_manager import MenuManager

    window = QMainWindow()
    palette = window.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#ff8800"))
    window.setPalette(palette)

    manager = MenuManager(window)

    for key in TOOLBAR_ICONS:
        icon = manager.actions[key].icon()
        assert not icon.isNull(), key
    image = manager.actions["zoom_in_toolbar"].icon().pixmap(48, 48)
    assert _dominant_opaque_rgb(image) == (0xFF, 0x88, 0x00)


def test_missing_asset_falls_back_to_style_icon(qapp, monkeypatch):
    from PyQt6.QtWidgets import QMainWindow

    from pqwave.ui import icons as icons_module
    from pqwave.ui.menu_manager import MenuManager

    monkeypatch.setitem(icons_module.TOOLBAR_ICONS, "zoom_in_toolbar", "missing")
    manager = MenuManager(QMainWindow())
    assert not manager.actions["zoom_in_toolbar"].icon().isNull()
