# Multi-source curve overlay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load every plot (and every nested-sweep series) as its own dataset, let curves from several datasets coexist on one panel with source-qualified legend labels, and keep those bindings across reloads and project moves.

**Architecture:** `RawFile` normalises each plot into one dataset per curve; `Dataset` gains stable provenance; `ApplicationState` becomes a key-based registry that upserts; `TraceManager` evaluates against `Dataset` objects and addresses traces by `(dataset_key, expression, y_axis)`.

**Tech Stack:** Python 3.13, NumPy, PyQt6/pyqtgraph, spicelib, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-multi-source-overlay-design.md`

## Global Constraints

- Use the repo venv: `venv/bin/python -m pytest ...`. The shell's mise Python is 3.15.2 and imports the wrong NumPy.
- Tests run offscreen; `pqwave/tests/conftest.py` owns the single `QApplication`.
- `pqwave/models/` must not import Qt.
- Preserve `RawFile`'s view/memmap behaviour; do not add full-file copies.
- Dataset key format is exactly `<source_id>#<plot_index>.<series_index>`.
- Trace identity is exactly `(dataset_key, expression, y_axis)`; legacy traces have `dataset_key == ""`.
- `dataset_idx` is local to one `RawFile`. Never renumber it when another dataset is removed.
- `ApplicationState.add_dataset` upserts by key.
- Old project JSON and per-file state must still load; a missing `dataset_key` means legacy.
- Do not change ViewBox log mode or the tiered rendering rules in `CLAUDE.md`.
- Commit after each task with a conventional message; no attribution line (disabled globally).

## Review Focus

- A DC plot whose axis resets but has no block-constant parameter must stay **one** dataset (Task 1).
- Two source files with the same basename must stay distinguishable in the combo and legend (Task 4).
- An overlay expression that fails in one dataset must skip only that dataset (Task 10).
- Changing X with overlay traces must never give a trace another dataset's X data (Task 7).
- Reopening or reloading the same file must not duplicate datasets or keys (Tasks 4 and 8).

---

### Task 1: Series split functions

**Files:**
- Create: `pqwave/models/series_split.py`
- Test: `pqwave/tests/test_series_split.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class SeriesSlice: start: int; stop: int; label: str`
  - `split_plot_into_series(plotname: str, variables: list[dict], data: np.ndarray) -> list[SeriesSlice]`
  - `constant_series_label(variables: list[dict], block: np.ndarray, axis_col: int) -> str`
- `variables` entries are the existing dicts `{"index", "name", "type"}`; `data` is `(n_points, n_variables)`.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
from pqwave.models.series_split import split_plot_into_series

VARS = [
    {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
    {"index": 1, "name": "i(vd)", "type": "current"},
    {"index": 2, "name": "v(g)", "type": "voltage"},
]
VARS4 = [
    {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
    {"index": 1, "name": "i(vd)", "type": "current"},
    {"index": 2, "name": "v(d)", "type": "voltage"},
    {"index": 3, "name": "v(g)", "type": "voltage"},
]

def test_single_dc_plot_gets_one_slice_with_parameter_label():
    data = np.array([[0.0, 0.0, 4.5], [10.0, -1.0, 4.5], [20.0, -2.0, 4.5]])
    slices = split_plot_into_series("DC transfer characteristic", VARS, data)
    assert len(slices) == 1
    assert (slices[0].start, slices[0].stop) == (0, 3)
    assert slices[0].label == "v(g) = 4.5 V"

def test_nested_sweep_splits_at_axis_resets():
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (0.0, 10.0, 20.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 3), (3, 6)]
    assert [s.label for s in slices] == ["v(g) = 4.5 V", "v(g) = 6.5 V"]

def test_reversed_nest_labels_by_the_second_sweep():
    rows = [[vg, -0.1 * vd, vd, vg] for vd in (0.0, 10.0) for vg in (4.5, 6.5)]
    slices = split_plot_into_series("DC transfer characteristic", VARS4, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 2), (2, 4)]
    assert [s.label for s in slices] == ["v(d) = 0 V", "v(d) = 10 V"]

def test_descending_sweep_splits_too():
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (20.0, 10.0, 0.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 3), (3, 6)]

def test_reset_without_a_block_constant_parameter_is_not_split():
    rows = [[x, x + k, 2 * x + k] for k in (0, 1) for x in (0.0, 1.0, 2.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert len(slices) == 1

def test_non_dc_plot_is_not_split_and_has_no_label():
    rows = [[0.0, 0.0, 4.5], [1.0, 1.0, 4.5], [2.0, 2.0, 4.5]]
    slices = split_plot_into_series("Transient Analysis", VARS, np.array(rows))
    assert len(slices) == 1
    assert slices[0].label == ""

def test_multiple_constants_are_listed_then_capped():
    variables = [
        {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
        {"index": 1, "name": "v(t)", "type": "voltage"},
        {"index": 2, "name": "v(g)", "type": "voltage"},
        {"index": 3, "name": "v(b)", "type": "voltage"},
        {"index": 4, "name": "v(s)", "type": "voltage"},
    ]
    block = np.array([[0.0, 25.0, 4.5, 0.0, 0.0]] * 3)
    from pqwave.models.series_split import constant_series_label
    assert constant_series_label(variables, block, axis_col=0) == (
        "v(t) = 25 V, v(g) = 4.5 V, v(b) = 0 V, …"
    )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_series_split.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'pqwave.models.series_split'`.

- [ ] **Step 3: Implement `pqwave/models/series_split.py`**

Use `_REL_TOL = 1e-9`, `_MAX_LABELS = 3`, and `_UNITS = {"voltage": "V", "current": "A", "time": "s", "frequency": "Hz"}`.

`constant_series_label`: for each variable column except `axis_col`, treat it as constant when `np.ptp(col) <= _REL_TOL * max(1.0, np.max(np.abs(col)))`; format `f"{name} = {value:g} {unit}"` (omit the unit when unknown), join with `", "`, cap at three and append `", …"` when more.

`split_plot_into_series`: return one full slice with `label=""` when the plotname does not start with `dc` (series labels are meaningful only for DC sweeps); otherwise use `axis_col = variables[0]["index"]`, take `d0 = data[1, axis_col] - data[0, axis_col]`, and mark boundaries where `(data[i, axis_col] - data[i-1, axis_col]) * d0 < 0`. With no boundary, return one slice with the full-block `constant_series_label(...)`. With boundaries, build contiguous blocks of at least two points; select **one** parameter column: a non-axis column that is constant in every block and whose block means are not all equal (the second swept source; when several qualify, take the last in file order, because a dependent column can be coincidentally constant in degenerate data). If no column qualifies, return one full slice. Otherwise return one `SeriesSlice` per block labelled from that parameter column, falling back to `f"series {k+1}"`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_series_split.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/series_split.py pqwave/tests/test_series_split.py
git commit -m "feat: split nested DC sweeps into series"
```

---

### Task 2: Parse every plot into curve datasets

**Files:**
- Modify: `pqwave/models/rawfile.py`
- Create: `pqwave/tests/raw_fixtures.py`
- Test: `pqwave/tests/test_rawfile_multi_plot.py`

**Interfaces:**
- Consumes: `split_plot_into_series`.
- Produces: `RawFile(filename: str, source_id: str | None = None)`; `RawFile.source_id: str`; dataset dicts gain `key`, `source_plot_index`, `series_index`, `series_label`, `source_label`, `source_path`, `label`.

- [ ] **Step 1: Write the test helper and failing tests**

`pqwave/tests/raw_fixtures.py` (helpers, not collected by pytest):

```python
import struct

def write_binary_raw(path, plots):
    """plots: [{"title", "plotname", "variables": [(name, type)], "rows": [[...]]}]"""
    with open(path, "wb") as f:
        for p in plots:
            hdr = (f"Title: {p['title']}\nDate: test\nPlotname: {p['plotname']}\n"
                   f"Flags: {p.get('flags', 'real')}\n"
                   f"No. Variables: {len(p['variables'])}\n"
                   f"No. Points: {len(p['rows'])}\nVariables:\n")
            for i, (name, typ) in enumerate(p["variables"]):
                hdr += f"\t{i}\t{name}\t{typ}\n"
            hdr += "Binary:\n"
            f.write(hdr.encode())
            for row in p["rows"]:
                f.write(struct.pack("<" + "d" * len(row), *row))

def dc_plot(title, vg, n=3):
    return {
        "title": title,
        "plotname": "DC transfer characteristic",
        "variables": [("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")],
        "rows": [[float(k * 10), -0.1 * k * 10 * vg, vg] for k in range(n)],
    }
```

Tests:

```python
import numpy as np
from pqwave.models.rawfile import RawFile
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def test_every_plot_becomes_a_dataset(tmp_path):
    path = tmp_path / "multi.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5), dc_plot("C", 10.0)])
    rf = RawFile(str(path), source_id="src1")
    assert len(rf.datasets) == 3
    assert [d["key"] for d in rf.datasets] == ["src1#0.0", "src1#1.0", "src1#2.0"]
    assert [d["title"] for d in rf.datasets] == ["A", "B", "C"]
    assert [d["series_label"] for d in rf.datasets] == [
        "v(g) = 4.5 V", "v(g) = 6.5 V", "v(g) = 10 V"
    ]
    assert all(d["data"].shape[0] == 3 for d in rf.datasets)

def test_nested_plot_is_split_into_one_dataset_per_block(tmp_path):
    path = tmp_path / "nested.raw"
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (0.0, 10.0, 20.0)]
    write_binary_raw(path, [{
        "title": "nested", "plotname": "DC transfer characteristic",
        "variables": [("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")],
        "rows": rows,
    }])
    rf = RawFile(str(path), source_id="src1")
    assert len(rf.datasets) == 2
    assert [d["key"] for d in rf.datasets] == ["src1#0.0", "src1#0.1"]
    assert [d["series_label"] for d in rf.datasets] == ["v(g) = 4.5 V", "v(g) = 6.5 V"]
    assert [d["data"].shape[0] for d in rf.datasets] == [3, 3]

def test_dataset_keys_use_the_given_source_id(tmp_path):
    path = tmp_path / "one.raw"
    write_binary_raw(path, [dc_plot("A", 4.5)])
    rf = RawFile(str(path), source_id="abc123")
    assert rf.datasets[0]["key"] == "abc123#0.0"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_rawfile_multi_plot.py -v`
Expected: FAIL — `len(rf.datasets) == 1` and missing keys.

- [ ] **Step 3: Implement all-plot parsing in `pqwave/models/rawfile.py`**

- Add `import uuid`; `__init__(self, filename, source_id=None)` sets `self.source_id = source_id or uuid.uuid4().hex`.
- Add `_parse_plot_header_bytes(load_path: str, plot) -> tuple[list[dict], bool]`: open `load_path`, read `plot._fpos_header` to `plot._fpos_data`, call the existing `_parse_header_variables` on that slice. If the private offsets are absent, fall back to `plot.get_trace_names()` plus the first plot's corrected names by index.
- In `parse()`, replace the single `_plots[0]` block with a loop over `enumerate(self.raw_data._plots)`. For each plot: read its corrected variables and `is_ac` via the helper; map each corrected name to `plot.get_trace_names()[i]` by position; `plot.read_trace_data(sp_names)`; build `data` exactly as today (keep the 500 MB memmap branch per plot); call `split_plot_into_series(plot.get_raw_properties().get("Plotname", ""), variables, data)`; for each slice append a dataset dict with `data=data[s.start:s.stop]` and the fields in the Interfaces block. `source_label = os.path.basename(filename)`, `source_path = os.path.abspath(filename)`, `label = f"{source_label} · {s.label}"` when `s.label` is non-empty else `source_label`.
- Keep `_extract_spicelib_step_info()` before releasing `self.raw_data`, and keep `self._name_map` from the first plot for `get_step_trace_data`.
- Do not change `get_variable_data`/`get_num_points`; they already index `self.datasets`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_rawfile_multi_plot.py -v`
Expected: PASS (3 tests). Then run `venv/bin/python -m pytest pqwave/tests/test_basic.py -q` to confirm the single-plot path still works.

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/rawfile.py pqwave/tests/raw_fixtures.py pqwave/tests/test_rawfile_multi_plot.py
git commit -m "feat: parse every raw plot as a curve dataset"
```

---

### Task 3: Dataset provenance and data access

**Files:**
- Modify: `pqwave/models/dataset.py`
- Test: `pqwave/tests/test_dataset_model.py`

**Interfaces:**
- Produces on `Dataset`: `key`, `source_plot_index`, `series_index`, `series_label`, `source_label`, `label`, `source_path`, `get_variable_data(name: str) -> np.ndarray | None`.

- [ ] **Step 1: Write the failing test**

```python
import numpy as np
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def test_dataset_carries_provenance_and_column_access(tmp_path):
    path = tmp_path / "one.raw"
    write_binary_raw(path, [dc_plot("A", 4.5)])
    rf = RawFile(str(path), source_id="src1")
    ds = Dataset(rf, 0)
    assert ds.key == "src1#0.0"
    assert ds.source_plot_index == 0 and ds.series_index == 0
    assert ds.series_label == "v(g) = 4.5 V"
    assert ds.source_label == "one.raw"
    assert ds.label == "one.raw · v(g) = 4.5 V"
    np.testing.assert_allclose(ds.get_variable_data("v(g)"), [4.5, 4.5, 4.5])
    assert ds.get_variable_data("missing") is None
    assert ds.n_points == 3
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv/bin/python -m pytest pqwave/tests/test_dataset_model.py -v`
Expected: FAIL — `AttributeError: 'Dataset' object has no attribute 'key'`.

- [ ] **Step 3: Implement**

In `Dataset.__init__`, copy the six metadata fields from the dataset dict with sensible defaults (`key=""`, indices 0, labels `""`); set `self.label = dataset_dict.get("label") or self.source_label`. Add `get_variable_data(name)` that resolves through `self.get_variable(name)` (so complex derived names work) and returns `var.data` or `None`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv/bin/python -m pytest pqwave/tests/test_dataset_model.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/dataset.py pqwave/tests/test_dataset_model.py
git commit -m "feat: add dataset provenance and column access"
```

---

### Task 4: Key-based dataset registry

**Files:**
- Modify: `pqwave/models/state.py`
- Test: `pqwave/tests/test_dataset_registry.py`

**Interfaces:**
- `SourceFile.id: str = ""`, round-tripped by `to_dict`/`from_dict`.
- `ApplicationState.add_dataset(dataset) -> int` upserts by `dataset.key`.
- `ApplicationState._refresh_dataset_labels() -> None`.
- `ApplicationState.remove_dataset(idx) -> bool` removes traces by key; no `dataset_idx` renumbering.
- `ApplicationState.get_traces_for_dataset(idx) -> list[Trace]` matches by key.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
from pqwave.models.state import ApplicationState, SourceFile
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.models.trace import Trace
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def _ds(tmp_path, name, vg, source_id, title=None):
    path = tmp_path / name
    write_binary_raw(path, [dc_plot(title or name, vg)])
    return Dataset(RawFile(str(path), source_id=source_id), 0), path

def test_add_dataset_upserts_the_same_key(tmp_path):
    state = ApplicationState()
    ds1, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    assert state.add_dataset(ds1) == 0
    assert state.add_dataset(ds2) == 0
    assert len(state.datasets) == 1
    assert state.datasets[0] is ds2

def test_same_basename_gets_parent_directory_in_source_label(tmp_path):
    state = ApplicationState()
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    ds1, _ = _ds(tmp_path / "a", "out.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path / "b", "out.raw", 6.5, "s2")
    state.add_dataset(ds1); state.add_dataset(ds2)
    assert state.datasets[0].source_label == "a/out.raw"
    assert state.datasets[1].source_label == "b/out.raw"

def test_identical_labels_are_suffixed(tmp_path):
    state = ApplicationState()
    path = tmp_path / "out.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 4.5)])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0)); state.add_dataset(Dataset(rf, 1))
    assert state.datasets[0].label.endswith("v(g) = 4.5 V")
    assert state.datasets[1].label.endswith("v(g) = 4.5 V (2)")

def test_remove_uses_key_not_local_index(tmp_path):
    state = ApplicationState()
    ds1, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path, "b.raw", 6.5, "s2")
    state.add_dataset(ds1); state.add_dataset(ds2)
    state.register_panel("p"); state.active_panel_id = "p"
    t1 = Trace(name="i", expression="i(vd)", x_data=np.array([1.0]), y_data=np.array([2.0]), dataset_key="s1#0.0")
    t2 = Trace(name="i", expression="i(vd)", x_data=np.array([1.0]), y_data=np.array([2.0]), dataset_key="s2#0.0")
    state.panels["p"].traces = [t1, t2]
    assert state.remove_dataset(0)
    assert state.panels["p"].traces == [t2]
    assert state.datasets[0] is ds2

def test_source_file_id_round_trip():
    sf = SourceFile(path="/x/a.raw", file_type="raw", id="abc")
    assert SourceFile.from_dict(sf.to_dict()).id == "abc"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_dataset_registry.py -v`
Expected: FAIL — missing `id`, no upsert, removal renumbers.

- [ ] **Step 3: Implement in `pqwave/models/state.py`**

- `SourceFile`: add `id: str = ""`; `to_dict` adds `"id"`; `from_dict` reads `id=data.get("id", "")`.
- `add_dataset`: if `dataset.key` matches an existing entry, replace it in place; else append. Call `_refresh_dataset_labels()` before returning the index.
- `_refresh_dataset_labels`: compute basenames; for any basename shared by more than one distinct `source_path`, set `source_label` to `os.path.basename(os.path.dirname(path)) + "/" + basename`. Set `label = f"{source_label} · {series_label}"` when `series_label` is non-empty, else `source_label`. Then walk the registry in order and append ` (2)`, ` (3)` to repeated labels.
- `remove_dataset`: get `ds = self.datasets[idx]`; for every panel keep traces where `t.dataset_key != ds.key` when both are set, and apply the old `t.dataset_idx != idx` rule only to legacy traces with `dataset_key == ""`. Pop the dataset and clamp `current_dataset_idx`. Delete the renumbering loop.
- `get_traces_for_dataset`: resolve the `Dataset`, match by key (legacy fallback by index).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_dataset_registry.py -v`
Expected: PASS (5 tests). Also run `venv/bin/python -m pytest pqwave/tests/test_multi_dataset_loading.py -q`.

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/state.py pqwave/tests/test_dataset_registry.py
git commit -m "feat: make the dataset registry key-based and upserting"
```

---

### Task 5: Trace identity and serialization

**Files:**
- Modify: `pqwave/models/trace.py`
- Test: `pqwave/tests/test_trace_identity.py`

**Interfaces:**
- Produces: `Trace.dataset_key: str = ""`; `trace_identity(trace: Trace) -> tuple[str, str, str]` returning `(dataset_key, expression, y_axis.value)`.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
from pqwave.models.trace import Trace, trace_identity

def test_trace_key_round_trips():
    t = Trace(name="i(vd)", expression="i(vd)", x_data=np.array([1.0]),
              y_data=np.array([2.0]), dataset_key="s1#0.0",
              metadata={"x_var": "v(d)"})
    t2 = Trace.from_dict(t.to_dict())
    assert t2.dataset_key == "s1#0.0"
    assert t2.metadata["x_var"] == "v(d)"

def test_legacy_dict_defaults_to_empty_key():
    t = Trace(name="x", expression="x", x_data=np.array([1.0]), y_data=np.array([2.0]))
    d = t.to_dict(); d.pop("dataset_key")
    assert Trace.from_dict(d).dataset_key == ""

def test_identity_is_key_expression_axis():
    t = Trace(name="i(vd)", expression="i(vd)", x_data=np.array([1.0]),
              y_data=np.array([2.0]), dataset_key="s1#0.0")
    assert trace_identity(t) == ("s1#0.0", "i(vd)", "Y1")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_identity.py -v`
Expected: FAIL — unexpected keyword `dataset_key`.

- [ ] **Step 3: Implement**

Add `dataset_key: str = ""` to the dataclass. Add it to `to_dict`, `to_per_file_dict`, `from_dict` (`data.get("dataset_key", "")`), and `from_per_file_dict` (same default). Add the module-level `trace_identity` helper.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_identity.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/models/trace.py pqwave/tests/test_trace_identity.py
git commit -m "feat: give traces a stable dataset identity"
```

---

### Task 6: TraceManager evaluates against a Dataset

**Files:**
- Modify: `pqwave/ui/trace_manager.py`
- Modify: `pqwave/ui/panel_grid.py` (copy `active_dataset` instead of `current_dataset`)
- Test: `pqwave/tests/test_trace_manager_dataset.py`

**Interfaces:**
- `set_active_dataset(dataset: Dataset) -> None`; sets `active_dataset`, `raw_file = dataset.raw_file`, `current_dataset = dataset.dataset_idx`.
- `add_trace(..., dataset: Dataset | None = None)`; uses `dataset` or `active_dataset`.
- `add_trace_from_variable(..., dataset: Dataset | None = None)` passes it through.
- Duplicate rule uses `trace_identity` over `self.state_traces`; `Trace.dataset_key = ds.key`; `Trace.metadata["x_var"] = x_var_name`.

- [ ] **Step 1: Write the failing tests**

Use the offscreen Qt setup from `pqwave/tests/profile_viewbox_drag.py`:

```python
import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.ui.trace_manager import TraceManager
from pqwave.ui.plot_widget import PlotWidget
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def _tm(qapp, tmp_path):
    state = ApplicationState()
    state.register_panel("p"); state.active_panel_id = "p"
    pw = PlotWidget(); legend = pg.LegendItem()
    legend.setParentItem(pw.plotItem.vb)
    tm = TraceManager(pw, legend, state, panel_id="p")
    path = tmp_path / "multi.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5)])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0)); state.add_dataset(Dataset(rf, 1))
    return state, tm

def test_same_expression_coexists_once_per_dataset(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert t1 is not None and t2 is not None
    assert t1.dataset_key == "s1#0.0" and t2.dataset_key == "s1#1.0"
    assert len(tm.state_traces) == 2

def test_duplicate_within_one_dataset_is_refused(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is not None
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is None
    assert len(tm.state_traces) == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_manager_dataset.py -v`
Expected: FAIL — `set_active_dataset`/`dataset` missing.

- [ ] **Step 3: Implement**

- Add `self.active_dataset: Dataset | None = None`; implement `set_active_dataset`.
- In `add_trace`, resolve `ds = dataset or self.active_dataset`; when `ds` is set use `ds.get_variable_names()`, `ds.get_variable_data(x_var)`, `ds.n_points`, and `ExprEvaluator(ds.raw_file, ds.dataset_idx)`. Keep the existing `raw_file` path as fallback when `ds is None` (VCD and legacy callers).
- Build the duplicate set from `self.state_traces` with `trace_identity` (VCD traces have an empty key and keep the old expression rule).
- Set `dataset_key=ds.key` and `metadata={"x_var": x_var_name}` on the new `Trace`.
- In `panel_grid.py`, replace the `set_current_dataset(panel.trace_manager.current_dataset)` copy with `set_active_dataset(panel.trace_manager.active_dataset)`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_manager_dataset.py -v`
Expected: PASS. Then run `venv/bin/python -m pytest pqwave/tests/test_integration.py -q`.

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/trace_manager.py pqwave/ui/panel_grid.py pqwave/tests/test_trace_manager_dataset.py
git commit -m "feat: evaluate traces against their own dataset"
```

---

### Task 7: Legend qualifiers and dataset-aware addressing

**Files:**
- Modify: `pqwave/ui/trace_manager.py`
- Test: `pqwave/tests/test_trace_addressing.py`

**Interfaces:**
- `TraceManager._legend_qualifier(trace: Trace, group: list[Trace]) -> str` returns `""` or a leading `" · <text>"`.
- `update_x_variable(x_var_name: str)` resolves X per trace's dataset and updates `metadata["x_var"]`.
- `remove_trace_by_variable_name(variable_name: str, dataset_key: str | None = None) -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
from pqwave.models.trace import Trace

# Reuse _tm(...) from test_trace_manager_dataset.py (copy the helper).

def test_legend_uses_short_label_when_series_differ(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm._legend_qualifier(t1, [t1, t2]) == " · v(g) = 4.5 V"
    assert tm._legend_qualifier(t2, [t1, t2]) == " · v(g) = 6.5 V"

def test_legend_falls_back_to_source_when_series_collide(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    state.datasets[1].series_label = state.datasets[0].series_label
    state.datasets[1].label = "multi.raw · v(g) = 4.5 V (2)"
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm._legend_qualifier(t1, [t1, t2]) == " · multi.raw · v(g) = 4.5 V"
    assert tm._legend_qualifier(t2, [t1, t2]) == " · multi.raw · v(g) = 4.5 V (2)"

def test_change_x_reads_each_trace_dataset(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    tm.update_x_variable("i(vd)")
    np.testing.assert_allclose(t1.x_data, state.datasets[0].get_variable_data("i(vd)"))
    np.testing.assert_allclose(t2.x_data, state.datasets[1].get_variable_data("i(vd)"))

def test_remove_by_key_removes_exactly_one(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm.remove_trace_by_variable_name("i(vd)", dataset_key="s1#1.0")
    assert [t.dataset_key for t in tm.state_traces] == ["s1#0.0"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_addressing.py -v`
Expected: FAIL — `_legend_qualifier` missing; X change uses only one dataset; removal ignores the key.

- [ ] **Step 3: Implement**

- `_legend_qualifier`: group size 1 → `""`. Otherwise, if every group member's dataset has a non-empty `series_label` and all labels in the group are distinct, return `" · " + trace_dataset.series_label`; else return `" · " + trace_dataset.label`. Resolve datasets by `dataset_key` from `self.state.datasets`; when a key is missing, use the expression so the legend still renders.
- `_refresh_legend`: build the expression groups once, then call `_legend_qualifier` per trace and keep the existing `[D]`, `[BUS:n]`, `@ Y1/Y2` suffixes.
- `update_x_variable`: remove the single upfront lookup; iterate `enumerate(self.traces)` against `self.state_traces`, resolve each trace's dataset by key (fallback to the active dataset), read X with `ds.get_variable_data(x_var_name)`, skip and log when absent or length-mismatched, update `trace.x_data` and `metadata["x_var"]`, then update the plot item exactly as today.
- `remove_trace_by_variable_name`: add the optional `dataset_key`; compare with `trace.dataset_key` when provided. Keep first-match legacy behaviour without a key.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_trace_addressing.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/trace_manager.py pqwave/tests/test_trace_addressing.py
git commit -m "feat: qualify legends and address traces by dataset"
```

---

### Task 8: Refresh bound traces after a dataset upsert

**Files:**
- Modify: `pqwave/ui/trace_manager.py`
- Test: `pqwave/tests/test_reload_refresh.py`

**Interfaces:**
- `refresh_traces_for_keys(keys: set[str]) -> None`.
- Rebuilds analog traces from their stored `expression` and `metadata["x_var"]`; drops traces whose dataset or series disappeared; leaves FFT, digital and bus traces untouched.

- [ ] **Step 1: Write the failing test**

```python
import numpy as np

def test_refresh_updates_trace_data_after_upsert(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)  # two datasets, s1#0.0 and s1#0.1
    t = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    new_y = np.full(3, -99.0)
    state.datasets[0]._data[:, 1] = new_y  # mutate the dataset in place
    tm.refresh_traces_for_keys({"s1#0.0"})
    np.testing.assert_allclose(t.y_data, new_y)

def test_refresh_drops_a_trace_whose_dataset_is_gone(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    state.datasets.pop(0)
    tm.refresh_traces_for_keys({"s1#0.0"})
    assert tm.state_traces == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv/bin/python -m pytest pqwave/tests/test_reload_refresh.py -v`
Expected: FAIL — `refresh_traces_for_keys` missing.

- [ ] **Step 3: Implement**

For each state trace whose `dataset_key` is in `keys` and whose `trace_type == "analog"` and whose expression is not an FFT: resolve the dataset by key; re-evaluate `ExprEvaluator(ds.raw_file, ds.dataset_idx).evaluate(trace.expression)`; read X with `ds.get_variable_data(trace.metadata["x_var"])`; if either is missing or lengths differ, mark the trace for removal. Apply `x_data`/`y_data` on success. Remove marked traces from the panel state, then call `self.rebuild_from_state()` once.

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv/bin/python -m pytest pqwave/tests/test_reload_refresh.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/trace_manager.py pqwave/tests/test_reload_refresh.py
git commit -m "feat: refresh bound traces when a dataset is reloaded"
```

---

### Task 9: Window-level dataset list, selection and multi-file load

**Files:**
- Modify: `pqwave/ui/main_window.py`
- Modify: `pqwave/ui/control_panel.py` only if the combo needs a wider size hint
- Test: `pqwave/tests/test_main_window_datasets.py`

**Interfaces:**
- `_active_dataset() -> Dataset | None` returns `state.current_dataset`.
- `_load_raw_file(filename: str, source_id: str | None = None)`.
- `_update_dataset_combo`, `_on_dataset_changed(index)`, `_get_variable_groups` use `state.datasets` / `state.current_dataset`.
- `_on_close_dataset` delegates to `state.remove_dataset` and rebuilds.

- [ ] **Step 1: Write the failing tests**

```python
from pqwave.ui.main_window import MainWindow
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def test_two_files_are_both_listed(qapp, tmp_path):
    a = tmp_path / "a.raw"; b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a)); w._load_raw_file(str(b))
    assert w.control_panel.dataset_combo.count() == 2
    assert "a.raw" in w.control_panel.dataset_combo.itemText(0)
    assert "b.raw" in w.control_panel.dataset_combo.itemText(1)

def test_selecting_a_dataset_changes_the_variable_source(qapp, tmp_path):
    a = tmp_path / "a.raw"; b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a)); w._load_raw_file(str(b))
    w._on_dataset_changed(1)
    assert w.trace_manager.active_dataset.key == w.state.datasets[1].key
    assert w._get_variable_groups()

def test_close_dataset_removes_only_its_traces(qapp, tmp_path):
    a = tmp_path / "a.raw"; b = tmp_path / "b.raw"
    write_binary_raw(a, [dc_plot("A", 4.5)])
    write_binary_raw(b, [dc_plot("B", 6.5)])
    w = MainWindow(str(a)); w._load_raw_file(str(b))
    w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=w.state.datasets[1])
    w._on_dataset_changed(0)
    w._on_close_dataset()
    assert len(w.state.datasets) == 1
    assert w.state.datasets[0].source_label == "b.raw"
    assert len(w.trace_manager.state_traces) == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_main_window_datasets.py -v`
Expected: FAIL — combo lists only the newest file; selection indexes `raw_file`.

- [ ] **Step 3: Implement**

- `_load_raw_file`: resolve or create the `SourceFile` **before** `RawFile`; reuse an existing entry's `id`; when creating one, use the `source_id` argument if given, otherwise `uuid.uuid4().hex`; then `RawFile(filename, source_id=sid)`. For each dataset index, record whether `state.datasets` already contains that key, call `state.add_dataset(Dataset(...))`, and collect replaced keys. After the loop, call `refresh_traces_for_keys(replaced_keys)` on every panel.
- `_update_dataset_combo`: iterate `state.datasets` and use `Dataset.label`.
- `_on_dataset_changed`: guard the index; `ds = state.datasets[index]`; `state.set_current_dataset(index)`; for every panel `set_active_dataset(ds)`; refresh variable combo/tree/status label.
- `_get_variable_groups` and every dataset-scoped call site now use `ds = self._active_dataset()`: replace `self.raw_file.get_variable_names(self.state.current_dataset_idx)` with `ds.get_variable_names()`, and `self.raw_file.get_variable_data(name, self.state.current_dataset_idx)` with `ds.get_variable_data(name)`. The affected functions are `_update_variable_combo`, `_update_var_tree`, `_on_add_trace_to_axis`, `_update_cursor_readouts` area, `_on_rename_vector`, `_open_fft_dialog`, `_open_bode_dialog`, `_open_nyquist_dialog`, `_open_histogram_dialog`, `_open_power_dialog`, and `_open_polar_dialog`. Where a function still needs an `ExprEvaluator`, pass `ds.raw_file, ds.dataset_idx`.
- `_on_close_dataset`: call `state.remove_dataset(idx)`, rebuild panels, update the combo and variable list, and clamp the selection.
- Remove the trailing `SourceFile` append block in `_load_raw_file`; it is now done up front.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_main_window_datasets.py -v`
Expected: PASS (3 tests). Then run `venv/bin/python -m pytest pqwave/tests/test_integration.py pqwave/tests/test_settings.py -q`.

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/main_window.py pqwave/ui/control_panel.py pqwave/tests/test_main_window_datasets.py
git commit -m "feat: list and select datasets across files"
```

---

### Task 10: Overlay dialog and action

**Files:**
- Create: `pqwave/ui/overlay_dialog.py`
- Modify: `pqwave/ui/control_panel.py` (add the `Overlay…` button and `overlay_requested` signal)
- Modify: `pqwave/ui/main_window.py` (wire the signal, apply the overlay)
- Test: `pqwave/tests/test_overlay_action.py`

**Interfaces:**
- `OverlayDialog(datasets: list[Dataset], expression: str, x_var: str, parent=None)`; methods `selected_datasets()`, `expression()`, `x_variable()`, `axis()`.
- `MainWindow._apply_overlay(expr: str, x_var: str, axis: str, datasets: list[Dataset]) -> tuple[list[Trace], list[tuple[Dataset, str]]]` returns added traces and `(dataset, reason)` skips.

- [ ] **Step 1: Write the failing test**

```python
def test_apply_overlay_adds_one_trace_per_dataset_and_reports_skips(qapp, tmp_path):
    # Build the window and two datasets as in Task 9.
    added, skipped = w._apply_overlay(
        "i(vd)", "v-sweep", "Y1", [w.state.datasets[0], w.state.datasets[1]]
    )
    assert len(added) == 2
    assert [t.dataset_key for t in added] == [
        w.state.datasets[0].key, w.state.datasets[1].key
    ]
    assert skipped == []
    # A variable absent from the second dataset is skipped, not fatal.
    added, skipped = w._apply_overlay(
        "i(vd)", "v(missing)", "Y1", [w.state.datasets[1]]
    )
    assert added == []
    assert len(skipped) == 1 and skipped[0][0].key == w.state.datasets[1].key
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv/bin/python -m pytest pqwave/tests/test_overlay_action.py -v`
Expected: FAIL — `_apply_overlay` missing.

- [ ] **Step 3: Implement**

- `OverlayDialog`: expression and X `QLineEdit`s, a Y1/Y2 `QComboBox`, and one `QCheckBox` per dataset showing `Dataset.label`, checked by default. `selected_datasets()` returns the checked entries. No evaluation in the dialog.
- `ControlPanel`: add `overlay_requested = pyqtSignal()` and an `Overlay…` `QPushButton` beside the Add Trace buttons.
- `MainWindow`: connect the signal to `_on_overlay_requested`, which reads the current expression and X, builds the dialog, and on accept calls `_apply_overlay`. `_apply_overlay` loops over the datasets, calls `add_trace(..., dataset=ds, error_out=err)`, collects successes and `(ds, err[0])` skips, and shows one summary `QMessageBox` only when there are skips.
- Do not swallow the successful traces when one fails.

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv/bin/python -m pytest pqwave/tests/test_overlay_action.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/overlay_dialog.py pqwave/ui/control_panel.py pqwave/ui/main_window.py pqwave/tests/test_overlay_action.py
git commit -m "feat: add the dataset overlay action"
```

---

### Task 11: SessionAPI overlay and dataset-aware addressing

**Files:**
- Modify: `pqwave/session/api.py`
- Modify: `pqwave/ui/main_window.py` (`_on_session_mutation` handles `add_overlay` and the new `dataset` argument)
- Test: `pqwave/tests/test_api_overlay.py`

**Interfaces:**
- `SessionAPI.add_overlay(expr, datasets=None, x=None, axis="Y1") -> dict`.
  Headless: `added: [{expression, dataset_key, axis}]` and `skipped: [{dataset_key, reason}]`.
  GUI: `{"status": "dispatched", "requested": [<dataset keys>]}` — application is
  asynchronous, so no outcome keys are claimed.
- `SessionAPI.remove/hide/show/set_trace(..., dataset=None)`, where `dataset` is a key or a global index.
- `SessionAPI.datasets()` entries include `idx`, `key`, `label`, `title`, `plotname`, `n_points`.

- [ ] **Step 1: Write the failing tests**

```python
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.session.api import SessionAPI
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def _session(tmp_path):
    state = ApplicationState()
    path = tmp_path / "m.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5)])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0)); state.add_dataset(Dataset(rf, 1))
    state.register_panel("p"); state.active_panel_id = "p"
    return SessionAPI(state), state

def test_add_overlay_headless(tmp_path):
    api, state = _session(tmp_path)
    result = api.add_overlay("i(vd)", datasets="all", x="v-sweep")
    assert len(result["added"]) == 2
    assert [t["dataset_key"] for t in result["added"]] == ["s1#0.0", "s1#1.0"]

def test_remove_requires_disambiguation(tmp_path):
    api, state = _session(tmp_path)
    api.add_overlay("i(vd)", datasets="all", x="v-sweep")
    try:
        api.remove("i(vd)")
    except ValueError as exc:
        assert "s1#0.0" in str(exc) or "ambiguous" in str(exc).lower()
    else:
        raise AssertionError("ambiguous remove must fail")
    api.remove("i(vd)", dataset="s1#1.0")
    assert [t.dataset_key for t in state.traces] == ["s1#0.0"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_api_overlay.py -v`
Expected: FAIL — no `add_overlay`; `remove` does not accept `dataset`.

- [ ] **Step 3: Implement**

- `datasets()`: add the fields above.
- `add_overlay`: resolve the selection (`None` → current, `"all"` → all, otherwise keys/indices), resolve `x` (default `_resolve_x_var()`), and either emit `_on_mutation("add_overlay", expr=..., datasets=[keys], x=..., axis=...)` and return `{"status": "dispatched", "requested": [keys]}`, or, headless, evaluate per dataset, append `Trace(dataset_key=ds.key, metadata={"x_var": x})`, and collect skips with reasons.
- `remove/hide/show/set_trace`: add `dataset=None`; resolve to a key. `remove/hide/show` raise `ValueError` listing the matching keys when more than one trace matches and no dataset is given; `set_trace` restricts its match to that dataset. Match with `trace_identity`; set_trace matches rows to state traces by index for the key check.
- Update the `@api_command` wrappers and signatures: `add_overlay(expr, datasets=None, x=None, axis='Y1')`, `remove(trace_identifier, dataset=None)`, `show(expr, dataset=None)`, `hide(expr, dataset=None)`, `set_trace(name, height=None, width=None, color=None, alias=None, dataset=None)`.
- In `_on_session_mutation`, handle `add_overlay` by resolving keys to datasets and calling `_apply_overlay`; forward `dataset` on remove/hide/show/set_trace.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_api_overlay.py -v`
Expected: PASS (2 tests). Then run `venv/bin/python -m pytest pqwave/tests/test_api_commands.py -q`.

- [ ] **Step 5: Commit**

```bash
git add pqwave/session/api.py pqwave/ui/main_window.py pqwave/tests/test_api_overlay.py
git commit -m "feat: add overlay and keyed addressing to the session API"
```

---

### Task 12: Project persistence and relocation

**Files:**
- Modify: `pqwave/ui/main_window.py` (`_load_project`, `_restore_traces_from_data`)
- Modify: `pqwave/models/state.py` if the SourceFile round-trip needs the id (Task 4 already does)
- Test: `pqwave/tests/test_project_relocation.py`

**Interfaces:**
- `_load_project` calls `_load_raw_file(sf.path, source_id=sf.id)`, generating an id for sources that have none.
- `_restore_traces_from_data` maps each saved `dataset_key` to a dataset and passes `dataset=ds` to `add_trace`; the X variable comes from `metadata["x_var"]` when present, else the panel's `x_var`.
- Saved visual properties are applied by `trace_identity`, with a positional fallback for legacy traces.

- [ ] **Step 1: Write the failing test**

```python
import json, shutil

def test_moved_project_reconnects_traces(qapp, tmp_path):
    src = tmp_path / "src"; src.mkdir()
    raw = src / "a.raw"
    write_binary_raw(raw, [dc_plot("A", 4.5)])
    w = MainWindow(str(raw))
    w.trace_manager.add_trace("i(vd)", "v-sweep", dataset=w.state.datasets[0])
    project = src / "proj.json"
    w._save_project(str(project))
    w.close()

    moved = tmp_path / "moved"
    shutil.copytree(src, moved)
    w2 = MainWindow()
    w2._load_project(str(moved / "proj.json"))
    assert len(w2.state.datasets) == 1
    assert len(w2.trace_manager.state_traces) == 1
    assert w2.trace_manager.state_traces[0].dataset_key == w2.state.datasets[0].key
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv/bin/python -m pytest pqwave/tests/test_project_relocation.py -v`
Expected: FAIL — the key is path-derived or the trace is restored against the wrong dataset.

- [ ] **Step 3: Implement**

- `_load_project`: iterate the JSON `source_files` list (a local copy, not `state.source_files`, which `_load_raw_file` appends to); if `sf.id` is empty assign `uuid.uuid4().hex`; call `_load_raw_file(sf.path, source_id=sf.id)`.
- `SourceFile.to_dict` already persists `id` (Task 4).
- `_restore_traces_from_data`: build `by_key = {ds.key: ds for ds in state.datasets}`; for each saved trace, `ds = by_key.get(t_data.get("dataset_key", ""))`; fall back to `state.current_dataset` for legacy. Pass `dataset=ds`, and use `t_data.get("metadata", {}).get("x_var") or x_var`.
- Apply saved properties by `trace_identity`; if no identity match, fall back to the previous positional/expression logic.
- Confirm `reload` (`_on_session_mutation` action `reload`) goes through `_load_raw_file` and therefore upserts and refreshes.

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv/bin/python -m pytest pqwave/tests/test_project_relocation.py -v`
Expected: PASS. Then run `venv/bin/python -m pytest pqwave/tests/test_api_templates.py -q`.

- [ ] **Step 5: Commit**

```bash
git add pqwave/ui/main_window.py pqwave/tests/test_project_relocation.py
git commit -m "feat: persist dataset keys across project moves"
```

---

### Task 13: Regression and acceptance

**Files:**
- No production changes expected.
- Test: run the affected suites and the manual acceptance case.

- [ ] **Step 1: Run the focused suites**

```bash
venv/bin/python -m pytest \
  pqwave/tests/test_series_split.py \
  pqwave/tests/test_rawfile_multi_plot.py \
  pqwave/tests/test_dataset_model.py \
  pqwave/tests/test_dataset_registry.py \
  pqwave/tests/test_trace_identity.py \
  pqwave/tests/test_trace_manager_dataset.py \
  pqwave/tests/test_trace_addressing.py \
  pqwave/tests/test_reload_refresh.py \
  pqwave/tests/test_main_window_datasets.py \
  pqwave/tests/test_overlay_action.py \
  pqwave/tests/test_api_overlay.py \
  pqwave/tests/test_project_relocation.py \
  -q
```

Expected: all pass.

- [ ] **Step 2: Run the existing regression suites most likely to break**

```bash
venv/bin/python -m pytest \
  pqwave/tests/test_basic.py \
  pqwave/tests/test_integration.py \
  pqwave/tests/test_multi_dataset_loading.py \
  pqwave/tests/test_multi_panel_smoke.py \
  pqwave/tests/test_api_commands.py \
  pqwave/tests/test_expr_evaluator.py \
  pqwave/tests/test_mc_collection.py \
  pqwave/tests/test_mc_integration.py \
  pqwave/tests/test_mc_api_commands.py \
  pqwave/tests/test_complex_switch.py \
  -q
```

Expected: all pass. Fix any regression before proceeding; do not weaken assertions.

- [ ] **Step 3: Manual acceptance (worked example)**

Open `/home/wing/Data/EDA/lepton-eda/HPA600R120PC-G/output_characteristics.raw`. Expect 15 datasets (the file currently repeats each Vg three times, labelled `… (2)`, `… (3)`), X = `v(d)`, overlay `-i(vd)` across all datasets. Confirm five distinct Vg labels per repetition, 0–20 V and roughly 0–63 A. The 5.5 V curve sitting below the datasheet's ~48 A is the expected model finding.

- [ ] **Step 4: Commit any test-only adjustments**

If Step 2 required test updates, commit them:

```bash
git add pqwave/tests
git commit -m "test: update regressions for multi-source overlay"
```

## Self-Review Notes

- Spec coverage: all-plot parsing (Task 2), series split (Tasks 1–2), dataset metadata (Task 3), registry/upsert/removal (Task 4), trace identity/legend/addressing (Tasks 5–7), upsert refresh (Task 8), multi-file UI (Task 9), overlay UI/API (Tasks 10–11), persistence/relocation (Task 12), acceptance (Task 13).
- Type consistency: `Dataset.get_variable_data(name)` is used by Tasks 6–9; `set_active_dataset` by Tasks 6 and 9; `refresh_traces_for_keys` by Tasks 8–9; `trace_identity` by Tasks 5–7 and 11; `_apply_overlay` by Tasks 10–11.
- Review Focus tests: reset-without-parameter (Task 1), same basename (Task 4), overlay skip (Task 10), per-dataset X (Task 7), reopen/upsert (Tasks 4 and 8; relocation also Task 12).
