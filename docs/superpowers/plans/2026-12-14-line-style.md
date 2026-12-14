# Per-trace line style Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user pick a line style (solid / dash / dot / dash-dot / dash-dot-dot) per trace in Edit Trace Properties, honoured everywhere the trace is drawn, saved and exported.

**Architecture:** A string token `line_style` on `Trace`, mapped to a Qt pen in one new UI helper (`pqwave/ui/trace_style.py`). Every pen-construction site calls that helper instead of building `pg.mkPen` inline. The model stays Qt-free; the matplotlib export keeps its own token→linestyle dict.

**Tech Stack:** Python 3.13 (venv), PyQt6, pyqtgraph 0.14.0, pytest (offscreen Qt), matplotlib for PNG export.

**Spec:** `docs/superpowers/specs/2026-12-14-line-style-design.md`

## Global Constraints

- Tokens are exactly `solid`, `dash`, `dot`, `dashdot`, `dashdotdot`; default `solid`.
- `pqwave/models/` must not import Qt; `pqwave/session/api.py` must not import `pqwave.ui`.
- Load paths never raise on an unknown token: fall back to solid and log a warning.
- Run tests with the venv and a clean PYTHONPATH: `env -u PYTHONPATH venv/bin/python -m pytest …`
- Commit messages are conventional (`feat:`, `test:`, `fix:`) with no attribution trailer (project setting).

## Review Focus

- An existing project/state file has no `line_style` key → it must open as solid, never `KeyError` (test in Task 1).
- A hand-edited file carries a bogus style token → solid plus a warning, app stays usable (test in Task 2).
- Changing colour or width after choosing a dash must keep the dash (test in Task 4).
- The REPL/API rejects a bad style with a clear error rather than silently ignoring it (test in Task 3).
- The exported PNG must match the screen (test in Task 5).

---

### Task 1: Model field and serialization

**Files:**
- Modify: `pqwave/models/trace.py:37-66` (dataclass), `119-196` (dicts)
- Test: `pqwave/tests/test_trace_line_style.py` (new)

**Interfaces:**
- Produces: `Trace.line_style: str = "solid"`; `to_dict()`, `to_per_file_dict()`, `from_dict()`, `from_per_file_dict()` carry the key `line_style`.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
from pqwave.models.trace import Trace, AxisAssignment

def _trace(**kw):
    return Trace(name="v(out)", expression="v(out)",
                 x_data=np.array([0.0, 1.0]), y_data=np.array([0.0, 1.0]), **kw)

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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'line_style'`

- [ ] **Step 3: Add the field and serialization**

Add `line_style: str = "solid"` after `line_width` in the dataclass; emit `'line_style': self.line_style` in both `to_dict` and `to_per_file_dict`; read it with `data.get("line_style", "solid")` in both classmethods.

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/trace.py pqwave/tests/test_trace_line_style.py
git commit -m "feat: add line_style field to Trace with legacy-safe serialization"
```

---

### Task 2: Pen helper and all creation/restore paths

**Files:**
- Create: `pqwave/ui/trace_style.py`
- Modify: `pqwave/ui/trace_manager.py:1858`, `1870`, `1980`, `2081`
- Modify: `pqwave/ui/main_window.py:6999`, `7007`
- Test: `pqwave/tests/test_trace_line_style.py`

**Interfaces:**
- Consumes: `Trace.line_style` (Task 1).
- Produces: `LINE_STYLES: list[tuple[str, str, Qt.PenStyle]]` (token, label, style); `pen_style(token: str) -> Qt.PenStyle`; `trace_pen(trace: Trace) -> QPen`.

- [ ] **Step 1: Write the failing tests**

```python
from PyQt6.QtCore import Qt
from pqwave.ui.trace_style import pen_style, trace_pen, LINE_STYLES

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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -v`
Expected: FAIL — `ModuleNotFoundError: pqwave.ui.trace_style`

- [ ] **Step 3: Create `pqwave/ui/trace_style.py` and switch the pen sites**

`LINE_STYLES` rows: `("solid", "Solid", Qt.PenStyle.SolidLine)`, `("dash", "Dash", Qt.PenStyle.DashLine)`, `("dot", "Dot", Qt.PenStyle.DotLine)`, `("dashdot", "Dash-dot", Qt.PenStyle.DashDotLine)`, `("dashdotdot", "Dash-dot-dot", Qt.PenStyle.DashDotDotLine)`. `pen_style` looks up the token, logs `logger.warning("unknown line style %r; using solid", token)` and returns solid when absent (case-insensitive match is fine). `trace_pen` returns `pg.mkPen(color=trace.color, width=trace.line_width, style=pen_style(trace.line_style))`.

Replace each inline `pg.mkPen(color=trace.color, width=trace.line_width)` at `trace_manager.py:1858/1870/1980/2081` with `trace_pen(trace)`. In `main_window.py:7007` use `trace_pen(st)`, and add `target.line_style = saved_t.get("line_style", "solid")` next to the width restore at 6999.

- [ ] **Step 4: Run the new tests and the existing trace tests**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py pqwave/tests/test_trace_prop.py pqwave/tests/test_trace_alias.py -v`
Expected: PASS (new 6 + existing suites)

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/trace_style.py pqwave/ui/trace_manager.py pqwave/ui/main_window.py pqwave/tests/test_trace_line_style.py
git commit -m "feat: draw every trace pen from a per-trace line style"
```

---

### Task 3: REPL/API `style` parameter and view templates

**Files:**
- Modify: `pqwave/session/api.py:2239-2276` (`set_trace`), `1960-1978` (`save_template`), `2014-2038` (`load_template`), `3074-3090` (`set_trace` command)
- Modify: `pqwave/ui/main_window.py:710-718` (dispatch), `4904-5037` (`_set_trace_properties`)
- Test: `pqwave/tests/test_trace_line_style.py`

**Interfaces:**
- Consumes: `pen_style`, `trace_pen` (Task 2).
- Produces: `MainWindow._set_trace_properties(..., style: str | None = None) -> bool`; `SessionAPI.set_trace(..., style: str | None = None) -> dict`; templates store and restore `"line_style"`.

- [ ] **Step 1: Write the failing tests**

Use the `window` fixture from Task 4's block (same file); `window.session_api` is the public accessor for the `SessionAPI`.

```python
def test_set_trace_properties_applies_style(window, app):
    assert window._set_trace_properties("v(ac_p)", style="dot")
    _var, item, _axis = window.trace_manager.traces[0]
    assert item.opts["pen"].style() == Qt.PenStyle.DotLine
    assert window._state_trace_for_row(0).line_style == "dot"

def test_set_trace_properties_rejects_unknown_style(window, app):
    with pytest.raises(ValueError, match="solid"):
        window._set_trace_properties("v(ac_p)", style="wavy")

def test_template_round_trips_line_style(window):
    window._set_trace_properties("v(ac_p)", style="dashdot")
    window.session_api.save_template("ls_test")
    window._set_trace_properties("v(ac_p)", style="solid")
    window.session_api.load_template("ls_test")
    assert window._state_trace_for_row(0).line_style == "dashdot"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -k "set_trace_properties or template" -v`
Expected: FAIL — `TypeError: _set_trace_properties() got an unexpected keyword argument 'style'`

- [ ] **Step 3: Thread the parameter through**

- `_set_trace_properties`: accept `style=None`; resolve it through `pen_style` and raise `ValueError(f"unknown line style {style!r}; valid: solid, dash, dot, dashdot, dashdotdot")` when it is not a known token (check membership in `LINE_STYLES` before calling `pen_style`, which falls back silently by design). Set `trace_obj.line_style`, rebuild the pen with `trace_pen(trace_obj)` (or from the current pen's colour/width plus the new style when `trace_obj is None`), apply to `plot_item` and `bus_bot`.
- `_on_session_mutation` `"set_trace"` branch: pass `style=kwargs.get("style")`.
- `SessionAPI.set_trace`: add `style=None`, forward in the mutation kwargs and echo in the result dict (same shape as `color`).
- `_cmd_set_trace` in `api.py:3074`: add `style=None` to the signature and help string; pass it on.
- `save_template`: add `"line_style": t.line_style` to each `trace_expressions` entry. `load_template`: after the colour restore, read `style = te.get("line_style")` and, when set, set it on the matched model trace and call `self._on_mutation("set_trace", name=te["expr"], style=style)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py pqwave/tests/test_api*.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pqwave/session/api.py pqwave/ui/main_window.py pqwave/tests/test_trace_line_style.py
git commit -m "feat: set trace line style from the REPL and view templates"
```

---

### Task 4: Line style control in the property dialog

**Files:**
- Modify: `pqwave/ui/main_window.py:4646-4768` (build dialog), `4785-4902` (update/apply)
- Test: `pqwave/tests/test_trace_line_style.py`

**Interfaces:**
- Consumes: `LINE_STYLES`, `pen_style`, `trace_pen` (Task 2); `Trace.line_style` (Task 1); `_set_trace_properties(style=...)` (Task 3).
- Produces: `dialog.style_combo` (a `QComboBox`, `itemData` = token).

- [ ] **Step 1: Write the failing tests**

The file needs the module-scope fixtures copied from `pqwave/tests/test_trace_prop.py`: `_FIXTURE`, `app`, `window` (loads `tests/bridge.raw`, plots `v(ac_p)`), `open_dialog`, `button`, and `_GREEN` / `_GREEN_RGB`.

```python
@pytest.mark.parametrize("style_label,expected_style,expected_token", [
    ("Solid", Qt.PenStyle.SolidLine, "solid"),
    ("Dash", Qt.PenStyle.DashLine, "dash"),
    ("Dot", Qt.PenStyle.DotLine, "dot"),
    ("Dash-dot", Qt.PenStyle.DashDotLine, "dashdot"),
    ("Dash-dot-dot", Qt.PenStyle.DashDotDotLine, "dashdotdot"),
])
def test_dialog_applies_line_style(window, app, style_label, expected_style, expected_token):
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -k dialog -v`
Expected: FAIL — `AttributeError: 'QDialog' object has no attribute 'style_combo'`

- [ ] **Step 3: Build the combo and wire update/apply**

- In `edit_trace_properties`, after the width row, add `dialog.style_combo = QComboBox()` populated from `LINE_STYLES` (`addItem(label, token)`) under a `QLabel("Line style:")`.
- `_update_trace_properties`: select the row whose `itemData` equals `trace_obj.line_style`; leave row 0 selected when `trace_obj` is missing.
- `_apply_trace_properties`: read `new_style = dialog.style_combo.currentData()`; when it differs from `trace_obj.line_style` (or a colour/width changed), write `trace_obj.line_style = new_style` and rebuild one pen with `trace_pen(trace_obj)` — falling back to `pg.mkPen(color=<chosen>, width=<chosen>, style=pen_style(new_style))` when `trace_obj` is `None`. Apply that single pen to `plot_item` and `bus_bot`, and keep the existing model updates for colour and width.

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py pqwave/tests/test_trace_prop.py -v`
Expected: PASS, including the existing "Close commits nothing" test

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/main_window.py pqwave/tests/test_trace_line_style.py
git commit -m "feat: choose a line style in the trace property editor"
```

---

### Task 5: Matplotlib export matches the screen

**Files:**
- Modify: `pqwave/session/api.py:2387-2406`
- Test: `pqwave/tests/test_trace_line_style.py`

**Interfaces:**
- Produces: `_MPL_LINESTYLE: dict[str, object]` in `pqwave/session/api.py`, covering every token.

- [ ] **Step 1: Write the failing test**

```python
from pqwave.session.api import _MPL_LINESTYLE
from pqwave.ui.trace_style import LINE_STYLES

def test_export_linestyle_covers_every_token():
    assert set(_MPL_LINESTYLE) == {token for token, _l, _s in LINE_STYLES}
    assert _MPL_LINESTYLE["dot"] == ":"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -k export -v`
Expected: FAIL — `ImportError: cannot import name '_MPL_LINESTYLE'`

- [ ] **Step 3: Add the mapping and use it in both `plot()` calls**

`{"solid": "-", "dash": "--", "dot": ":", "dashdot": "-.", "dashdotdot": (0, (3, 1, 1, 1, 1, 1))}`; pass `linestyle=_MPL_LINESTYLE.get(trace.line_style, "-")` in both loops.

- [ ] **Step 4: Run the full new test file**

Run: `env -u PYTHONPATH venv/bin/python -m pytest pqwave/tests/test_trace_line_style.py -v`
Expected: PASS (all tasks' tests)

- [ ] **Step 5: Commit**

```bash
git add pqwave/session/api.py pqwave/tests/test_trace_line_style.py
git commit -m "feat: honour trace line style in PNG export"
```
