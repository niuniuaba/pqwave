# Multi-source curve overlay — design

**Status:** design for approval (approach and ownership boundary agreed in conversation)
**Date:** 2026-12-07

## Intent

pqwave must be able to put several analysis results on one plot and keep each curve
identifiable, so the user can answer two questions:

1. **Model verification** — does the model reproduce a datasheet's family of curves?
   (e.g. HPA600R120PC-G Fig. 4, output characteristics).
2. **Design verification** — with a trusted model, which design is better, A or B?

Today neither is possible. The request that triggered this design was to reproduce
the output-characteristics figure from `output_characteristics.raw`, whose plots are
one family of Id–Vds curves at five Vg values.

## Why the current code fails

Verified against the checkout, not recalled:

- `RawFile.parse()` reads `self.raw_data._plots[0]` only
  (`pqwave/models/rawfile.py:619`). The sample file contains **15 plots** — five Vg
  values repeated three times — and pqwave exposes **one dataset**. Confirmed by
  running `RawFile` on the file: `datasets: 1`.
- `TraceManager` evaluates against `self.raw_file` plus `current_dataset`, an index
  into *that file's* datasets (`pqwave/ui/trace_manager.py:307-366`). `open_file`
  appends every dataset to `ApplicationState`, but the dataset combo is rebuilt from
  the newest `self.raw_file` only (`pqwave/ui/main_window.py:5474`). Datasets from an
  earlier file survive in `state.datasets` but cannot be reached from the UI, so an
  A/B overlay is impossible even by hand.
- `add_trace()` de-duplicates on the expression string alone
  (`pqwave/ui/trace_manager.py:314`), so the second `i(vd)` — the one from the next
  dataset — is refused as a duplicate.
- The legend label is the expression (`pqwave/ui/trace_manager.py:635`). Five curves
  would all read `i(vd) @ Y1`; A and B would be indistinguishable.
- `_on_dataset_changed` still carries `# TODO: Update traces for new dataset`
  (`pqwave/ui/main_window.py:5566`).
- A nested DC sweep produces one plot whose points are grouped by the second sweep
  variable. A single trace would connect the end of one group to the start of the
  next (a vertical zigzag). Tested on the actual OSDI model: `dc Vd 0 20 1 Vg 4.5 10 2`
  produced 63 points, with `v(v-sweep)` resetting at indices 21 and 42 and `v(g)`
  constant inside each block.

## Goals

- Every plot in a raw file becomes usable data (not only the first).
- A nested DC sweep becomes one curve per second-sweep value.
- Data from several files can be plotted in the same panel without unloading the
  previous file.
- Each curve carries a label derived from its own data: source plus the parameters
  held constant for that curve.
- The same expression can coexist once per dataset; the legend disambiguates.
- One action adds the current expression to several selected datasets.
- The dataset list, SessionAPI and project save/load all see the same dataset set.

## Non-goals

- CSV import or PDF/image digitisation. Deferred; when added it will be another
  source feeding the same dataset model.
- Automatic matching between differently named nets in design A and design B.
- Difference/ratio curves, statistical comparison, yield analysis.
- De-duplicating repeated plots inside a file (the 15-versus-5 issue is upstream
  hygiene, see the contract below).
- Editing axis labels automatically from the chosen variables.

## Anti-goals

- Encoding the A/B distinction in the raw structure, or renaming nets per design.
- A separate comparison file format alongside the raw data.
- One trace that concatenates several series, producing jumps between them.
- A label scheme that silently guesses and cannot be traced back to the data.

## Approaches considered

1. **Dataset-centric normalisation (chosen).** Parse every plot; split nested DC
   plots into series; make one dataset mean one curve. Identity, labels and
   evaluation attach to the dataset. The plot-level overlay action and legend then
   work on a uniform object. Cost: a parser pass, a dataset-identity field, and a
   TraceManager refactor away from `raw_file + index`.
2. **Comparison collection, following the Monte Carlo machinery.** Add a
   `ComparisonSet` (sources plus a style map) rendered like MC spaghetti/envelope.
   Better for curated multi-run statistics, but duplicates MC concepts and adds an
   object model that the two stated jobs do not need.
3. **Minimal parser fix.** Parse all plots, relax the duplicate check, keep manual
   dataset switching. Fastest, but only one file, ambiguous labels, and no A/B — it
   fails both stated jobs.
4. **Put the distinction upstream in ngspice.** Rejected as the primary mechanism:
   ngspice-47 has no user-settable plot name (`Plotname` is the analysis type),
   `set title` inside `.control` does not change the plot `Title`, `.step` is
   unimplemented, and appending runs into one file is brittle (the sample file
   accumulated 15 plots because `appendwrite` precedes the first `write`). Upstream
   keeps only a thin provenance contract (below), because it cannot express which
   curves the user wants compared, how they are paired, or how they are drawn.

## Design

### 1. One dataset = one curve

`RawFile.parse()` iterates **all** plots from `self.raw_data._plots`. For each plot:

- read the variables with the existing byte-level CP1252 correction applied to that
  plot's header (not only the first plot);
- read its traces into a data matrix, as today;
- compute `is_ac_or_complex` from that plot's own `Plotname` and `Flags`;
- take the plot's own `Title`, `Date`, `Plotname`, `Flags`.

A plot is then either one dataset or several series:

- **Split condition (all must hold):**
  - `plotname` is a DC analysis (`plotname.lower().startswith("dc")`);
  - the first variable (index 0, SPICE's axis convention) has at least two points;
  - the sweep direction is well defined and the axis resets against that direction
    at least once (`(x[i] - x[i-1]) * (x[1] - x[0]) < 0`);
  - at least one non-axis variable is constant within every block and takes at
    least two distinct values across blocks.
- **Blocks** are the contiguous row ranges between resets. Each block must have at
  least two points. Each block becomes one dataset whose `data` is a row slice
  (a view where the block is contiguous; ngspice emits contiguous blocks).
- If the split condition fails, the plot stays one dataset and the reason is logged.
  A legitimate non-monotonic sweep therefore does not get split unless it also has a
  block-constant parameter.

Both ngspice nest orders were checked: `dc Vd … Vg …` groups by Vg, and
`dc Vg … Vd …` groups by Vd; the reset rule finds the boundaries in both.

### 2. Dataset metadata

Each dataset dict (and the `Dataset` wrapper) gains:

| Field | Meaning |
|---|---|
| `key` | Stable identity: `<source id>#<plot index>.<series index>`. The source id is a UUID held on the `SourceFile` entry, not the path, so keys survive a project move (§6). |
| `source_plot_index` | Index of the plot in the raw file |
| `series_index` | Series index within the plot, or 0 |
| `series_label` | Parameter text for this curve, e.g. `v(g) = 4.5 V` |
| `source_label` | File basename, e.g. `output_characteristics.raw`. If two registered sources share a basename, the parent directory is prepended (`designA/output_characteristics.raw`). |
| `label` | Display label: `source_label · series_label`, else `source_label` |

`series_label` is derived from every non-axis variable that is constant across the
dataset (relative tolerance `1e-9` of its own magnitude), formatted as
`name = value unit` with the unit taken from the variable type (V, A, s, Hz). Up to
three constants are listed, then `…`; if none are constant, the label is empty. The
derivation is applied to every DC dataset, so a `foreach` output (one plot per Vg)
and a nested output (one block per Vg) produce the same label text.

`Dataset` gains `get_variable_data(name)` and keeps `n_points`, so callers no longer
need `raw_file.get_variable_data(name, idx)`.

Display labels are made unique in `ApplicationState.add_dataset` by appending
` (2)`, ` (3)` when two datasets would otherwise read the same. This makes the
sample file's three repeated plots visible rather than silent.

### 3. Dataset selection and multi-file

- `state.datasets` is the single registry. The dataset combo is built from it, not
  from `self.raw_file.datasets` (`pqwave/ui/main_window.py:5474`).
- Selecting an entry stores `state.current_dataset_idx` (global) and gives every
  panel's TraceManager the **Dataset object** (`set_active_dataset(ds)`), not an int.
- All dataset-scoped code paths move from `self.raw_file.get_variable_names(
  state.current_dataset_idx)` to `state.current_dataset.get_variable_names()`, and
  likewise for data. The full call-site list is in `main_window.py`; the builder must
  convert all of them, including the analysis dialogs (FFT, Bode, Nyquist, power,
  histogram) that currently pass `self.raw_file` plus the global index.
- `self.raw_file` keeps its file-level meaning — the most recently opened file — for
  convert/reload/export, and is not used for dataset-scoped evaluation.
- `TraceManager.add_trace()` evaluates with `ExprEvaluator(ds.raw_file,
  ds.dataset_idx)` and reads X through `ds.get_variable_data(x_var)`. No
  `ExprEvaluator` change is needed because each dataset still knows its owning raw
  file and local index.
- Opening another file adds its datasets. Nothing becomes unreachable.
- Adding a dataset is an **upsert by key**: if a dataset with the same key is
  already registered, it replaces the entry at the same index instead of appending.
  Re-opening or reloading the same file therefore does not grow the registry or
  create duplicate keys. Traces bound to the replaced key are re-evaluated from
  their stored expression and X variable; a trace that can no longer be evaluated
  is dropped with a warning.
- The loader resolves the source entry **before** parsing: if the absolute path is
  already in `state.source_files`, its id is reused; otherwise a new entry with a
  fresh UUID is created. The id is passed to `RawFile` and embedded in every dataset
  key.
- Unloading a dataset removes the traces bound to its `dataset_key` on every panel
  and adjusts `current_dataset_idx`. `dataset_idx` is local to each `RawFile` and is
  never renumbered; `ApplicationState.remove_dataset` must therefore stop filtering
  and renumbering traces by `dataset_idx` and use the key instead. Legacy traces
  with an empty key keep the old index-based behaviour for that operation.
- VCD-only mode and the mixed-signal overlay path keep using `vcd_file` and are not
  converted to the dataset model.

### 4. Trace identity, duplicate rule, legend

`Trace` gains:

- `dataset_key: str = ""` — stable dataset identity, serialised;
- `metadata["x_var"]` — the X variable used at creation, needed to re-evaluate the
  trace after a dataset upsert.

No dataset label is cached on the trace: the legend resolves it from `dataset_key`
against the current dataset registry.

The duplicate rule becomes `(dataset_key, expression, y_axis)` when `dataset_key` is
set; it falls back to the old expression-only rule for VCD and legacy traces.
`dataset_idx` remains, for local evaluation and backward compatibility, but it is no
longer an identity.

Legend rendering (`_refresh_legend`) resolves the qualifier at draw time, so it is
correct after any load order and after a project reload:

- base text = `trace.expression`;
- group the panel's traces by expression. A group with one trace gets no qualifier;
- in a group with two or more traces, first try each trace's dataset
  `series_label`. If every label in the group is non-empty and distinct, use it;
  otherwise use the dataset's unique `label` (source · series);
- keep the existing `@ Y1/Y2`, `[D]`, `[BUS:n]` suffixes.

So five Vg curves from one file read `i(vd) · v(g) = 4.5 V @ Y1`, while an A/B pair
whose series labels are identical reads
`i(vd) · designA.raw · v(g) = 4.5 V @ Y1` and
`i(vd) · designB.raw · v(g) = 4.5 V @ Y1`.

#### Trace addressing

Once the same expression may appear once per dataset, every lookup that keys on the
expression alone is wrong. The canonical identity is
`(dataset_key, expression, y_axis)`, falling back to `(expression, y_axis)` when
`dataset_key` is empty (VCD and legacy traces).

- `update_x_variable` / `change_x`: iterate `self.traces` by position against the
  panel's `state_traces` (the lists are kept index-aligned) instead of searching by
  expression, and resolve the new X variable per trace's dataset. A trace whose
  dataset lacks the variable is skipped with a warning; it must never be given
  another curve's X data.
- `remove_trace_by_variable_name`: take an optional `dataset_key`; the trace context
  menu passes the selected trace's key. Without a key, legacy first-match behaviour
  is retained.
- SessionAPI `remove`, `hide`, `show` and `set_trace`: gain an optional `dataset`
  argument (key or global index). With no `dataset` and more than one match, the
  command raises an error naming the candidates instead of acting on the first.
- `add_overlay` returns, for each created trace, `{expression, dataset_key, axis}`.
- Project restore applies saved visual properties by identity triple, not by
  expression; legacy projects fall back to order.

Row alignment: `TraceManager.traces` and the panel's `state_traces` must stay
index-aligned; the overlay action appends to both in the same order.

### 5. Overlay action and API

**GUI.** Add an `Overlay…` button next to the Add Trace buttons in
`pqwave/ui/control_panel.py`, emitting a new signal. The main window opens a dialog:

- expression (pre-filled from the trace expression box);
- X variable (pre-filled from `state.current_x_var`);
- a checklist of datasets, grouped by source file, showing `Dataset.label`;
- a Y1/Y2 choice.

On OK, for each selected dataset call
`panel.trace_manager.add_trace(expr, x_var, y_axis, dataset=ds)`. Datasets missing
the X variable, or unable to evaluate the expression, are skipped and reported in
one summary message; the rest are added. Default selection: every dataset whose
variables include the X variable; the expression's simple-variable case is used to
narrow the pre-selection.

**SessionAPI.** Add `add_overlay(expr, datasets=None, x=None, axis="Y1")`:

- `datasets=None` → the current dataset; `"all"` → every dataset; otherwise a list
  of global indices or dataset keys;
- resolves the X variable per dataset (`x=None` uses the current X);
- headless mode creates `Trace` objects directly with `dataset_key` and metadata
  and returns the created trace identities (`expression`, `dataset_key`, `axis`)
  plus a list of skipped datasets with reasons;
- GUI mode emits an `add_overlay` mutation whose application is asynchronous, so
  it returns `{"status": "dispatched", "requested": [<dataset keys>]}` and claims
  no outcome.

`datasets()` gains `key` and `label` for each entry; `add()` keeps its current
behaviour and signature.

### 6. Persistence

- `Trace.to_dict`/`to_per_file_dict` add `dataset_key`, `line_style` if adopted (not
  in this design), and the metadata already carries the short label. `from_dict`
  defaults `dataset_key` to `""` for old files.
- `ApplicationState.to_dict` dataset entries add `key`, `label`, `source_path`,
  `source_plot_index`, `series_index`, `series_label`.
- On project load, source files are re-parsed and datasets rebuilt; saved traces are
  matched to datasets by `dataset_key`. A trace whose key no longer exists is
  dropped with a warning naming the dataset. Old projects without keys fall back to
  `dataset_idx` against the current file, as today.
- Source identity is a UUID held on `SourceFile` and persisted with it. Project
  paths remain project-relative as today; the key uses the UUID, not the path, so
  moving the project directory or opening it on another machine keeps every key
  intact. Old projects without source ids get one generated per source on first
  load, and their traces are matched by `dataset_idx` for that load.
- Dataset keys are stable across reloads as long as the source id and the plot/series
  order are unchanged. Re-running a simulation with a different number of series is
  the only case that invalidates old trace links; the warning covers it.

### 7. Upstream contract (outside pqwave)

pqwave needs only what it cannot infer:

- one raw file per design/analysis, named with the design, e.g.
  `designA_output_characteristics.raw`;
- identical netlist variable names across compared designs (so `i(vd)` means the
  same thing in A and B);
- truncate the output file before a run, or do not set `appendwrite` before the
  first `write` (the current lepton template sets it unconditionally);
- either sweep form is fine. The nested form is tidier: one plot, one write, no
  accumulation. The deck `Title` may name the run, but pqwave uses the file basename
  as the display source because generated titles are often long lepton commands.

## Worked example (acceptance case)

Open `output_characteristics.raw` (after the upstream truncation fix, five plots;
today fifteen). The dataset list shows five entries labelled
`output_characteristics.raw · v(g) = 4.5 V` … `v(g) = 10 V`. Choose X = `v(d)`;
open Overlay, select all five, expression `-i(vd)`. The panel shows five curves
0–20 V, 0–~63 A with distinct legend labels — the shape of datasheet Fig. 4. The
5.5 V curve will sit below the datasheet's ~48 A; that is the model finding, not a
plotting defect.

## Verification

Tests live in `pqwave/tests/`:

- **Parser, multi-plot:** a synthetic raw with three plots yields three datasets;
  all plots are read; per-plot title/plotname/flags are preserved.
- **Series split:** synthetic nested data in both nest orders yields the expected
  block count and boundaries; a descending sweep works; a plot with a reset but no
  block-constant parameter is not split.
- **Labels:** one constant, several constants, no constant; the `foreach` and
  nested forms of the same family produce identical `series_label` text.
- **Multi-file:** load two files; datasets from both are reachable; overlay adds one
  trace per selected dataset; duplicate detection is per dataset.
- **Legend:** two datasets with the same expression produce two distinct legend
  labels; when the series labels collide the source appears; a single dataset keeps
  the bare expression.
- **Addressing:** two traces with the same expression; `update_x_variable` updates
  each with its own dataset's X; `remove` without a dataset key refuses ambiguity;
  `remove` with a key removes exactly that trace; project restore applies visual
  properties to the right trace.
- **Reload/upsert:** opening the same file twice keeps one dataset per key; reload
  replaces the data and re-evaluates bound traces; a changed series count drops only
  the traces whose series disappeared.
- **Persistence and relocation:** save and reload a project with an overlay; traces
  reconnect by key; copy the project and its sources to a new directory and load it
  — traces still reconnect; an old project without keys still loads.
- **SessionAPI:** `add_overlay` in headless mode creates the expected traces and
  reports skipped datasets.
- **Regression:** the existing suites, especially `test_multi_dataset_loading.py`,
  MC, VCD mixed-signal and the analysis dialogs.

Manual acceptance is the worked example above.

## Risks

- **Series detection over-fires** on a genuinely non-monotonic sweep. The
  block-constant guard limits this; the failure is visible (extra datasets) and
  logged. A per-file "do not split" override is a possible follow-up, not part of
  this design.
- **Trace rollback on reload** if a re-run changes the series count. Upsert replaces
  the data in place and re-evaluates bound traces; only those whose series
  disappeared are dropped, with a warning.
- **Wrong-curve operations** if an expression-only lookup survives the refactor.
  The trace-addressing list above is the audit; a missed site acts on the first
  match, which is the failure this design exists to prevent.
- **Source-id migration** for old projects: ids generated on first load are stable
  from then on, but a project saved before this change has no ids to match against.
  The `dataset_idx` fallback covers that first load.
- **Label noise** if a model has a numerically drifting "constant" variable. The
  relative tolerance is deliberate; a variable that drifts above it is simply not
  listed.
- **Datasets from earlier files** are kept alive by their `Dataset.raw_file`
  reference. This is intended, but memory grows with the number of open files;
  closing a dataset releases it.

## Resolved during the builder check

Five gaps were raised and settled in the document rather than left to the planner:

1. **Legend qualifier.** Resolved dynamically per expression group: `series_label`
   when it is unique in the group, otherwise the full, uniquified `Dataset.label`.
   Nothing is captured at trace creation.
2. **Expression is no longer an identifier.** All lookups use
   `(dataset_key, expression, y_axis)`; `update_x_variable` matches by row
   alignment and resolves X per dataset; API commands accept an optional `dataset`
   and refuse an ambiguous bare expression.
3. **Reopening/reloading.** `add_dataset` upserts by key; reload replaces the data
   in place and re-evaluates bound traces, dropping only those whose series
   disappeared.
4. **Project relocation.** Keys use a persisted source UUID, not an absolute path;
   relative project paths keep working and moved projects reconnect.
5. **Unload.** Traces are removed by key, and `dataset_idx` is never renumbered
   across files; it is a per-file evaluation index only.

## Left to the builder

- Exact dialog layout, wording and default checklist heuristics.
- Colour assignment policy (the requirement is only that curves from one dataset
  are visually groupable and datasets are distinguishable; labels carry the rest).
- Whether the split pass lives inside `parse()` or a named helper, and the exact
  relative-tolerance constant.
- The Dataset label collision format (` (2)` versus `#2`).
- Whether `Dataset.get_variable_data` returns a raw view or goes through the
  existing cache; either preserves the contract.
- The API command's exact name if `add_overlay` collides with an existing registry
  entry.
- The scope of upsert re-evaluation: expression-based analog traces are rebuilt from
  their dataset; FFT, digital and bus traces keep their existing data.
- Whether `reload` also restores the previous axis configuration.
