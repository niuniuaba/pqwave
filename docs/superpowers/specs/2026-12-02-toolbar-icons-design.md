# Toolbar icon set — design

**Status:** approved approach (bundled monochrome set), design pending sign-off
**Date:** 2026-12-02

## Intent

The main toolbar should read as part of the desktop theme and each icon should
state its action unambiguously. Under Omarchy/Nord the toolbar currently shows
Qt Fusion's coloured bitmap icons (folder, monitor, floppy, life-buoy); under
Yaru it shows colourful magnifiers. Neither is acceptable.

## Why the current code fails

`MenuManager._create_toolbar()` (pqwave/ui/menu_manager.py:750) requests
freedesktop icon names via `QIcon.fromTheme()` and silently falls back to
`QStyle.standardIcon()`. Measured in this checkout's Qt:

- Under Omarchy `QIcon.themeName()` is `''`, search paths are `[':/icons']`,
  and every requested name is absent → all 15 buttons use Fusion's bundled
  coloured pixmaps.
- Under Yaru the names resolve but render coloured, and several are missing
  anyway (`window-new`, `select-rectangular`, `view-grid`, `cursor-cross`,
  `go-top`, `go-bottom`).
- Several fallbacks are semantically wrong regardless of theme: cursor toggles
  use `go-first/last/top/bottom`, crosshair uses `SP_DialogHelpButton`
  (life-buoy), grid uses `SP_FileDialogDetailedView`.

The clean monochrome toolbar used as reference is that application's own
bundled set; no installed theme reproduces it.

## Goals

- One visual language for all toolbar icons on every distro.
- Icons tint to the application palette, so they read correctly on Nord,
  Fusion light/dark, and any future palette.
- Each action is distinguishable at 24 px; cursor A/B and X/Y are explicit.

## Non-goals

- Menu-bar icons, dialog icons, or window/taskbar icons.
- Runtime live re-tinting when the application palette changes after startup
  (the app applies qt6ct once at startup and does not switch palettes live).
- Redesigning the toolbar layout or adding text labels.

## Anti-goals

- Shipping a second icon style that depends on the host theme.
- Copying GPL icon sets (pqwave is MIT).

## Approaches considered

1. **Bundle our own SVG set (chosen).** Consistent everywhere, palette-tinted,
   full semantic control. Cost: own and maintain 16 SVGs plus a small loader.
2. **Fix system-theme resolution only.** Set the icon theme from qt6ct/gsettings
   and add Breeze/Adwaita fallbacks. Minimal code, but appearance varies by
   distro, missing names stay missing, and it does not fix the semantics.
3. **Hybrid:** bundled icons for non-standard actions, system icons elsewhere.
   Less artwork, but two visual languages side by side.

## Design

### Assets

`pqwave/ui/icons/*.svg`, each a 24×24 viewBox using
`fill="none" stroke="currentColor" stroke-width="2"
stroke-linecap="round" stroke-linejoin="round"`.
`currentColor` is a substitution token, not a CSS feature.

| Action key | File | Shape |
|---|---|---|
| `open_file` | `open.svg` | folder outline, open flap |
| `open_new_window` | `new-window.svg` | window outline + plus badge |
| `save_current_state` | `save.svg` | floppy disk outline |
| `save_as_data_file` | `save-as.svg` | floppy + pencil badge |
| `zoom_in_toolbar` | `zoom-in.svg` | dashed selection rect + plus |
| `zoom_out_toolbar` | `zoom-out.svg` | dashed selection rect + minus |
| `zoom_to_fit_toolbar` | `zoom-fit.svg` | four corner brackets + inner rect |
| `auto_range_x_toolbar` | `auto-range-x.svg` | right arrow into vertical wall |
| `auto_range_y_toolbar` | `auto-range-y.svg` | down arrow into horizontal floor |
| `zoom_box_toolbar` | `zoom-box.svg` | dashed rect + diagonal pencil |
| `toggle_grids_toolbar` | `grid.svg` | 3×3 dot grid |
| `toggle_cross_hair_toolbar` | `crosshair.svg` | crosshair + centre dot |
| `toggle_x_cursor_a` | `cursor-x-a.svg` | vertical line + letter A |
| `toggle_x_cursor_b` | `cursor-x-b.svg` | vertical line + letter B |
| `toggle_y_cursor_A` | `cursor-y-a.svg` | horizontal line + letter A |
| `toggle_y_cursor_B` | `cursor-y-b.svg` | horizontal line + letter B |

Letters are drawn as stroke paths, not `<text>`, so rendering does not depend on
installed fonts.

### Loader

New module `pqwave/ui/icons.py`:

- `TOOLBAR_ICONS: dict[str, str]` maps action key → SVG basename.
- `load_icon(name: str, color: QColor, disabled_color: QColor) -> QIcon` reads the
  SVG text, replaces `currentColor` with `#RRGGBB`, renders pixmaps at 16, 20,
  24, 32, 48, and 64 px with `QSvgRenderer`, and adds them for `QIcon.Mode.Normal`
  and `QIcon.Mode.Disabled`.
- Rendered icons are cached per `(name, normal_hex, disabled_hex)`.
- A missing or invalid asset logs a warning and falls back to the existing
  `QStyle` standard icon, so the toolbar never loses a button.

### Wiring

`MenuManager._create_toolbar()` obtains colours from the live application
palette:

- normal: `QPalette.ColorRole.WindowText`
- disabled: same role in the `Disabled` colour group

and calls `load_icon()` instead of `_make_icon()`. The freedesktop theme-name
and `StandardPixmap` arguments are removed from `add_action()`; the action key
selects the asset. Checkable buttons keep one icon colour; Fusion's checked
frame indicates state.

### Packaging

Add to `[tool.setuptools.package-data]`:

```toml
"pqwave.ui" = ["icons/*.svg"]
```

### Verification

- `pytest pqwave/tests/test_toolbar_icons.py`
  - every mapped asset exists, is non-empty, and reports `QSvgRenderer.isValid()`;
  - `load_icon()` returns a non-null icon with a non-null 24 px pixmap;
  - a sampled opaque pixel matches the requested tint colour;
  - an unknown name returns the `QStyle` fallback, non-null.
- Launch the app under Omarchy and visually confirm 16 monochrome, light-grey
  icons with distinct semantics; confirm A/B and X/Y cursors are distinguishable.

## Left to the builder

Exact path coordinates of each SVG, the cache key shape, and whether the loader
keeps a module-level `QIcon` cache or a per-provider one. None change the
contract above.
