# Bundled Monochrome Toolbar Icons — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the toolbar's host-theme-dependent icons with a bundled, palette-tinted monochrome SVG set whose shapes state each action unambiguously.

**Architecture:** Sixteen 24×24 stroke SVGs live in `pqwave/ui/icons/`. A small loader substitutes the literal `currentColor` token with a palette colour, renders cached pixmaps at six sizes, and returns a `QIcon` with normal and disabled modes. `MenuManager` resolves each action key through that loader; a `QStyle` icon remains only as the missing-asset fallback.

**Tech Stack:** PyQt6 (`QtSvg`, `QtGui`), pytest, setuptools package data.

**Spec:** `docs/superpowers/specs/2026-12-02-toolbar-icons-design.md`

## Global Constraints

- Every asset is a 24×24 `viewBox` SVG with `fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"`; filled dots and letter strokes may override locally.
- `currentColor` is a literal substitution token; Qt's SVG renderer does not resolve the CSS keyword itself.
- Icon colour comes from `QPalette.ColorRole.WindowText` (normal) and the `QPalette.ColorGroup.Disabled` variant — never a hard-coded theme colour.
- pqwave is MIT: do not copy icon paths from GPL sets such as Fityk.
- Tests run headless via `pqwave/tests/conftest.py`; run single files as `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest <path>`.

## Review Focus

1. **High-DPI scaling** — at 200 % the toolbar asks for 24 logical px; the icon must supply a 48 px physical pixmap rather than an upscaled one. Task 1 tests `icon.pixmap(QSize(24, 24), 2.0).width() == 48`.
2. **Non-default palettes** — a light or custom Nord palette must tint correctly; Task 2 builds the toolbar under a distinctive `WindowText` and asserts the rendered colour.
3. **Missing or corrupt asset** — the button must not disappear; Task 1 asserts `None` for an unknown name, Task 2 asserts the `QStyle` fallback is non-null.
4. **Disabled actions** — disabled icons must use the disabled palette colour; Task 1 asserts the disabled pixmap tint.
5. **Checked state legibility** — checkable buttons draw a frame behind the icon; Task 2's visual verification confirms the tinted icon stays legible.

---

### Task 1: Icon assets and palette-tinting loader

**Files:**
- Create: `pqwave/ui/icons.py`
- Create: `pqwave/ui/icons/*.svg` (16 files, names below)
- Modify: `pyproject.toml` (`[tool.setuptools.package-data]`)
- Test: `pqwave/tests/test_toolbar_icons.py`

**Interfaces:**
- Produces:
  - `ICON_DIR: Path` — absolute path to `pqwave/ui/icons/`.
  - `TOOLBAR_ICONS: dict[str, str]` — action key → asset basename, exactly these 16 entries (keys are the toolbar action keys in `MenuManager`):
    `open_file→open`, `open_new_window→new-window`, `save_current_state→save`,
    `save_as_data_file→save-as`, `zoom_in_toolbar→zoom-in`,
    `zoom_out_toolbar→zoom-out`, `zoom_to_fit_toolbar→zoom-fit`,
    `auto_range_x_toolbar→auto-range-x`, `auto_range_y_toolbar→auto-range-y`,
    `zoom_box_toolbar→zoom-box`, `toggle_grids_toolbar→grid`,
    `toggle_cross_hair_toolbar→crosshair`, `toggle_x_cursor_a→cursor-x-a`,
    `toggle_x_cursor_b→cursor-x-b`, `toggle_y_cursor_A→cursor-y-a`,
    `toggle_y_cursor_B→cursor-y-b`.
  - `load_icon(name: str, color: QColor, disabled_color: QColor) -> QIcon | None` — `None` means the asset is missing, unreadable, lacks `currentColor`, or fails `QSvgRenderer.isValid()`.

- [ ] **Step 1: Write the failing tests**

Create `pqwave/tests/test_toolbar_icons.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest pqwave/tests/test_toolbar_icons.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'pqwave.ui.icons'`.

- [ ] **Step 3: Implement `pqwave/ui/icons.py`**

Approach: read the SVG text, replace every `currentColor` with `color.name()`, render with `QSvgRenderer` into a transparent `QPixmap` at 16, 20, 24, 32, 48, 64, add each normal/disabled pixmap to a `QIcon`, and cache by `(name, normal_hex, disabled_hex)`. Use `from __future__ import annotations`; PyQt6's enum members need their fully qualified names.

```python
_RASTER_SIZES = (16, 20, 24, 32, 48, 64)
_cache: dict[tuple[str, str, str], QIcon] = {}

def _render_svg(svg: str, color: QColor, size: int) -> QPixmap | None:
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
```

`load_icon` returns `None` when the file cannot be read, when `"currentColor"` is absent, or when any size fails to render; otherwise it caches and returns the icon. `Qt`, `QRectF`, `QByteArray`, `QPainter`, `QPixmap`, `QColor`, `QIcon` come from `PyQt6.QtCore` / `PyQt6.QtGui`; `QSvgRenderer` from `PyQt6.QtSvg`.

- [ ] **Step 4: Draw the 16 assets in `pqwave/ui/icons/`**

Each file must satisfy the Global Constraints. Shape contract (coordinates are the builder's; keep every stroke inside x/y 2–22):

| File | Shape |
|---|---|
| `open.svg` | folder outline with an open front flap |
| `new-window.svg` | window outline, plus badge at bottom-right |
| `save.svg` | floppy-disk outline: outer rounded rect, top shutter, bottom label |
| `save-as.svg` | smaller floppy plus a diagonal pencil badge at bottom-right |
| `zoom-in.svg` | dashed selection rect, plus sign outside at bottom-right |
| `zoom-out.svg` | dashed selection rect, minus sign outside at bottom-right |
| `zoom-fit.svg` | four corner brackets framing a small inner rounded rect |
| `auto-range-x.svg` | right-pointing arrow ending at a vertical wall on the right |
| `auto-range-y.svg` | down-pointing arrow ending at a horizontal floor at the bottom |
| `zoom-box.svg` | dashed rect with a diagonal pencil crossing its lower-right corner |
| `grid.svg` | 3×3 dot grid: nine filled circles, `fill="currentColor" stroke="none"` |
| `crosshair.svg` | four ticks pointing at a small centre dot, plus an optional centre circle |
| `cursor-x-a.svg` | full-height vertical cursor line at x≈15 and a stroked letter A in the left half |
| `cursor-x-b.svg` | same vertical line, stroked letter B |
| `cursor-y-a.svg` | full-width horizontal cursor line at y≈15 and a stroked letter A above it |
| `cursor-y-b.svg` | same horizontal line, stroked letter B |

Letters are stroke paths, never `<text>`. Check each asset at 24 px: A and B must be distinguishable, and `save` vs `save-as` must not be confused.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest pqwave/tests/test_toolbar_icons.py -v`
Expected: 5 passed.

- [ ] **Step 6: Ship the assets in the package**

In `pyproject.toml`, under `[tool.setuptools.package-data]`, add:

```toml
"pqwave.ui" = ["icons/*.svg"]
```

Verify: `venv/bin/python -c "from pqwave.ui.icons import ICON_DIR; print(ICON_DIR)"` prints the source directory.

- [ ] **Step 7: Commit**

```bash
git add pqwave/ui/icons.py pqwave/ui/icons pqwave/tests/test_toolbar_icons.py pyproject.toml
git commit -m "feat: add bundled monochrome toolbar icons and palette-tinting loader"
```

---

### Task 2: Wire the toolbar to bundled icons

**Files:**
- Modify: `pqwave/ui/menu_manager.py:14-15` (imports), `:743-919` (`_make_icon`, `_create_toolbar`)
- Test: `pqwave/tests/test_toolbar_icons.py` (append)

**Interfaces:**
- Consumes: `TOOLBAR_ICONS` and `load_icon(name, color, disabled_color)` from Task 1.
- Produces: toolbar actions in `MenuManager.actions` keyed by the 16 action keys, each carrying a bundled tinted icon.

- [ ] **Step 1: Write the failing tests**

Append to `pqwave/tests/test_toolbar_icons.py`:

```python
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QMainWindow

from pqwave.ui import icons as icons_module
from pqwave.ui.menu_manager import MenuManager


def test_toolbar_icons_follow_parent_palette(qapp):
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
    monkeypatch.setitem(icons_module.TOOLBAR_ICONS, "zoom_in_toolbar", "missing")
    manager = MenuManager(QMainWindow())
    assert not manager.actions["zoom_in_toolbar"].icon().isNull()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest pqwave/tests/test_toolbar_icons.py -v`
Expected: `test_toolbar_icons_follow_parent_palette` fails (`(0, 0, 0)` or a non-orange Fusion colour); `test_missing_asset_falls_back_to_style_icon` passes already, because the current code always falls back.

- [ ] **Step 3: Implement the wiring**

In `pqwave/ui/menu_manager.py`:

1. Replace the `QIcon` import with `QPalette` in the `PyQt6.QtGui` import line, and add `from pqwave.ui.icons import TOOLBAR_ICONS, load_icon`. Add a module logger `logger = logging.getLogger(__name__)` with `import logging`.
2. Delete `_make_icon` entirely.
3. In `_create_toolbar`, derive colours once from the parent widget's palette:
   `normal = self.parent.palette().color(QPalette.ColorRole.WindowText)` and
   `disabled = self.parent.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText)`.
4. Change `add_action` to `def add_action(key, text, tooltip, fallback, checkable=False, checked=False)` and resolve the icon as:

```python
asset = TOOLBAR_ICONS.get(key)
icon = load_icon(asset, normal, disabled) if asset else None
if icon is None:
    logger.warning("Bundled toolbar icon missing for %s; using QStyle fallback", key)
    icon = style.standardIcon(fallback)
```

5. Update all 16 call sites: drop the freedesktop theme-name string and keep the existing `QStyle.StandardPixmap` as `fallback`. The action key selects the asset.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest pqwave/tests/test_toolbar_icons.py -v`
Expected: 7 passed.

- [ ] **Step 5: Run the surrounding UI tests**

Run: `env -u PYTHONPATH -u PYTHONHOME venv/bin/python -m pytest pqwave/tests/test_keybinding_integration.py pqwave/tests/test_settings.py -v`
Expected: no new failures (the toolbar action names and callbacks are unchanged).

- [ ] **Step 6: Visual verification under Omarchy**

Run `env -u PYTHONPATH -u PYTHONHOME venv/bin/pqwave` and inspect the toolbar:
- 16 icons, all light-grey (`WindowText`), no coloured bitmaps;
- Zoom In/Out are dashed rect ±; Fit is corner brackets; Auto-range X/Y point into an axis wall;
- Grid is a dot grid; crosshair is a crosshair;
- X cursors show a vertical line with A/B; Y cursors show a horizontal line with A/B;
- toggling Grids/Crosshair/Zoom Box leaves the icon legible against the checked frame;
- Save and Save As are distinguishable.

- [ ] **Step 7: Commit**

```bash
git add pqwave/ui/menu_manager.py pqwave/tests/test_toolbar_icons.py
git commit -m "feat: use bundled palette-tinted icons in the main toolbar"
```
