# Per-trace line style — design

**Status:** approved in conversation; line style only, markers deferred
**Date:** 2026-12-14
**Authoritative version:** this file is the single authoritative design for this change.

## Intent

Overlaid traces differ only by colour today. When the palette repeats, or when the
printout is greyscale, or when the reader is colour-blind, two curves cannot be told
apart. The request: choose a line style (solid / dash / dot / dash-dot / dash-dot-dot)
per trace in the trace property editor, so an overlay stays legible.

## Verified current state

- `Trace` (`pqwave/models/trace.py:37-66`) holds `color` and `line_width`, no style.
- Pens are built from those two fields in four places in
  `pqwave/ui/trace_manager.py` (analog line 2081; digital step 1870 and its empty
  case 1858; bus top+bottom 1980) and rebuilt in three places in
  `pqwave/ui/main_window.py` (dialog apply 4867/4880, REPL apply 5000/5015, project
  restore 7007).
- Project state stores `line_width` per trace (`Trace.to_per_file_dict` /
  `from_per_file_dict`, and the restore path at `main_window.py:6998-7001`).
- View templates store per-trace `color` (`pqwave/session/api.py:1958-1978`,
  restored at 2026-2038), not width or style.
- The PNG export path plots with matplotlib (`pqwave/session/api.py:2387-2406`).
- `pqwave/models/` has no Qt imports; `pqwave/session/api.py` is Qt-free.
- The legend sample draws line and symbol from the item's pen opts
  (`pyqtgraph/graphicsItems/LegendItem.py:368-397`), so a dashed pen shows in the
  legend with no extra code.

## Goals

1. Per-trace line style selectable in Edit Trace Properties, applied on Apply like
   colour and width.
2. Every pen-building path honours the style: analog, digital step, bus (both rails),
   property-dialog apply, REPL apply, project restore.
3. Persisted per trace in project files and per-file state; unknown/legacy values load
   as solid.
4. Scriptable: `set_trace(..., style=...)` in the REPL/API.
5. PNG export matches what is on screen.
6. View templates carry `line_style` alongside `color`, so a saved overlay recipe
   reproduces the comparison.

## Non-goals

- **Markers.** Deferred on 2026-12-14. Measured paint cost was small (+0.8 ms at
  ~1.2k displayed points, +3.1 ms at 5k, offscreen 1200×700, pyqtgraph 0.14.0), but
  Tier 3 (≥500K points) draws through `PlotCurveItem`, which has no symbol support,
  and one marker per displayed point turns a dense waveform into a bead chain. The
  useful version needs a zoom-aware scatter layer (~half a day), not a field.
- Auto-cycling styles across overlay traces. The user wants manual control.
- A style parameter on `add()`; `set_trace(style=...)` covers it.
- Style in the `marks` overlay or digital rendering paths outside the trace pens.

## Approaches considered

1. **String token on `Trace` + one pen helper in the UI layer (chosen).** JSON stays
   readable, matplotlib mapping is local, and models stay Qt-free.
2. Qt `PenStyle` integer on `Trace` (rejected). Pulls Qt into `models/`, makes saved
   projects opaque, and relies on enum values that carry no meaning to a reader.
3. Auto-assign styles by trace index (rejected). Different feature; removes the
   per-trace control that was asked for.

## Design

**Model.** `Trace.line_style: str = "solid"`, tokens `solid | dash | dot | dashdot |
dashdotdot`. Serialized as `line_style` in `to_dict` and `to_per_file_dict`; loaders
use `data.get("line_style", "solid")`, so existing project files open unchanged.

**UI mapping.** New module `pqwave/ui/trace_style.py`:

- `LINE_STYLES: list[tuple[str, str, Qt.PenStyle]]` — token, dialog label, Qt style.
- `pen_style(token: str) -> Qt.PenStyle` — unknown token falls back to solid and logs
  a warning (load path must not raise).
- `trace_pen(trace: Trace) -> QPen` — `pg.mkPen(color=trace.color,
  width=trace.line_width, style=pen_style(trace.line_style))`.

All seven pen-construction sites switch to `trace_pen(trace)` (or, where only a
partial update is intended, rebuild with the current style). The bus bottom rail
reuses the same pen object it is given today.

**Dialog.** A "Line style" `QComboBox` after "Line width", populated from
`LINE_STYLES`. `_update_trace_properties` selects the row matching
`trace_obj.line_style` (falling back to the plot item's current pen style when the
model trace is missing); `_apply_trace_properties` writes the token to the model and
rebuilds the pen from all three fields.

**REPL/API.** `SessionAPI.set_trace(..., style=None)` forwards `style` through the
mutation callback; `main_window._on_session_mutation` passes it to
`_set_trace_properties(style=...)`; the `set_trace` command signature and help text
gain `style`. An invalid token raises `ValueError` listing the valid tokens — this is
user input at the boundary, not a load path.

**Templates.** `save_template` stores `line_style` per trace next to `color`;
`load_template` restores it through the same `set_trace` mutation.

**Export.** `session/api.py` gains a module-level
`_MPL_LINESTYLE = {"solid": "-", "dash": "--", "dot": ":", "dashdot": "-.",
"dashdotdot": (0, (3, 1, 1, 1, 1, 1))}` and both `plot()` calls pass
`linestyle=_MPL_LINESTYLE.get(trace.line_style, "-")`.

## Calls made by the builder

- Old/unknown token on load: solid plus a warning; never an exception.
- Dialog labels are plain words (Solid, Dash, Dot, Dash-dot, Dash-dot-dot); no drawn
  preview — the legend sample shows the actual pattern after Apply.
- `line_style` is not added to `AxisConfig` or any global setting.

## Test plan

`pqwave/tests/test_trace_line_style.py` (offscreen Qt, fixture `tests/bridge.raw`):

1. `Trace` round-trips `line_style` through `to_dict`/`from_dict` and
   `to_per_file_dict`/`from_per_file_dict`; a legacy dict without the key loads
   `"solid"`.
2. Dialog Apply with "Dash" sets the plot item pen style to `Qt.PenStyle.DashLine`
   and `trace_obj.line_style == "dash"`; reopening the dialog shows Dash selected.
3. `_set_trace_properties(name, style="dot")` updates model and pen; an invalid
   token raises `ValueError`.
4. `_MPL_LINESTYLE` covers every token in `LINE_STYLES`.
5. Bus rails: covered by the shared pen helper; no VCD fixture is added.
