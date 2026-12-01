# KiCad 10.99 Bridge — Design

**Status:** proposed — awaiting approval
**Date:** 2026-12-01
**Supersedes:** the Level‑1 description in `docs/kicad/guide.md` and the re-integration notes in `docs/kicad/lessons-learned.md`

## Intent

pqwave already has bridges for xschem, lepton-eda and Qucs-S. KiCad's bridge
was kept at "Level 1" — netlist export, ngspice, and back-annotation — because
KiCad's IPC API had no schematic selection or cross-probe handlers. KiCad
10.99 (local source build at `~/Apps/kicad.git`, install at `~/Apps/kicad`)
now registers `HighlightNets`, `SyncSelection`, `GetSelection`,
`ClearSelection`, `AddToSelection` and `FocusOnItems` in `API_HANDLER_SCH`.
The purpose of this change is to bring the KiCad integration to parity with
the other bridges on 10.99: connect, cross-probe, back-annotation, simulation.

No stable‑10.0.x fallbacks are to be added. The bridge targets 10.99+ only.

## Goals

1. Connect to a running Eeschema 10.99, with an explicit `.kicad_sch` path or
   by auto-detecting the schematic open in Eeschema.
2. Cross-probe from pqwave to Eeschema:
   - net → `HighlightNets`
   - component → `SyncSelection` with a footprint reference
   - pin → `SyncSelection` with a pad reference/number
   - clear → empty `SyncSelection` and cleared net highlight
3. Back-annotate DC operating-point values and cursor values as schematic
   text items, updating in place and preserving user repositioning.
4. Keep the simulation pipeline: `kicad-cli sch export netlist --format spice`
   → netlist fixes → `ngspice -b -r` → load `.raw`.
5. Expose the bridge through the Session API and a UI matching the other
   bridges.
6. Tests: unit tests with a mocked IPC client; live tests that skip when no
   KiCad API socket is present.

## Non-goals

- KiCad 10.0.x or earlier.
- Modifying KiCad source, or requiring a patched KiCad.
- PCB editor / board-side interaction beyond netlist export.
- Forward annotation (schematic → board).
- Automatically turning on KiCad's API server: it is a user preference
  (`api.enable_server`, default `false`). The bridge detects and reports it;
  it does not edit user settings.

## Constraints and verified facts

Verified on 2026-12-01 against the local 10.99 build:

- `kipy` (kicad-python) is MIT-licensed, version `0.10.0.dev0`, installed
  editable in `venv` from `~/Apps/kicad-python.git`. Its protobuf modules are
  generated at build time from `kicad/api/proto`; the build backend pins
  `protoc-wheel-0==29`, matching the venv's protobuf 5.29.6.
- The kipy checkout's `kicad` submodule is not initialized. It is replaced by
  a real directory containing `api → ~/Apps/kicad.git/api` and a `.git` file
  pointing at `~/Apps/kicad.git/.git`, so generation uses the exact 10.99
  source and `git describe` reports `10.99.0-7077-g1501ef4a4b`.
- kipy generates `kipy.proto.internal.cross_probe_commands_pb2`, which is not
  wrapped by kipy's high-level API. Cross-probe uses
  `schematic._kicad.send(command, response_type)` with those internal
  messages.
- Live API checks against Eeschema 10.99 succeeded:
  `HighlightNets(AC_N)` → `CPS_OK`; `SyncSelection` by footprint reference
  (`D3`) selected one symbol; pad-level `SyncSelection` selected two items;
  an empty `SyncSelection` cleared the selection.
- The API socket is `/tmp/kicad/api.sock`; extra instances use
  `api-<pid>.sock`. `KICAD_API_SOCKET` overrides. The server can report
  `AS_NOT_READY` while startup or a modal dialog blocks initialization.
- `kicad-cli` in `~/Apps/kicad/bin` needs
  `LD_LIBRARY_PATH=~/Apps/kicad/lib`; without it, it fails on
  `libkigal.so.10.99.0`.
- Net names from `get_netlist()` are user-visible and may be uppercase
  (`AC_P`), while pqwave dataset names are lower-case (`v(ac_p)`). Matching
  must be case-insensitive. Leading `/` stripping remains necessary.

## Approaches considered

1. **In-repo pynng client generated from `~/Apps/kicad.git/api/proto`** —
   version-exact, no user prerequisite, ~300 lines plus generated modules.
   Rejected by the user in favour of keeping kipy.
2. **Keep kipy, install from git (chosen).** Officially maintained, MIT,
   already provides transport, document resolution, selection and item
   APIs; its generated protos include the internal cross-probe messages.
   Cost: a user prerequisite and coupling to kipy's proto revision.
3. **Vendor kipy and generated protos** — unnecessary duplication and a
   larger maintenance surface.

## Design

### Package layout

| File | Responsibility |
|------|----------------|
| `pqwave/bridge/kicad/ipc.py` | `KiCadIpc`: owns `kipy.KiCad`, socket discovery, document resolution, `send()`, version gate, close |
| `pqwave/bridge/kicad/probe.py` | net/part/pin probing and clearing over the internal protos |
| `pqwave/bridge/kicad/bridge.py` | orchestration: connect, simulate, annotate, status; delegates to `ipc` and `probe` |
| `pqwave/bridge/kicad/fixes.py` | unchanged netlist fixes |
| `pqwave/bridge/kicad/control_bar.py` | parity layout with the xschem/lepton bars |
| `pqwave/tests/test_kicad_bridge.py` | unit tests (mocked IPC) |
| `pqwave/tests/test_kicad_live.py` | live tests, skipped without a socket |

`bridge.py` keeps the `SchematicBridge` contract. `ipc.py` is the only module
that imports `kipy`.

### Connection

Connection has two independent capabilities, and the API keeps them
separate:

- **`connected`** — a schematic path is set and simulation is possible
  (`kicad-cli` resolves). This is the existing `connected_path` meaning.
- **`has_ipc`** — a live 10.99 IPC session is attached for cross-probe and
  back-annotation.

`connect(path: str = "") -> bool`:

1. Resolve `kicad-cli` (constructor arg → `state._kicad_config["kicad_cli"]`
   → `state.tool_paths["kicad_cli"]` (compat) → `PATH` →
   `~/Apps/kicad/bin/kicad-cli`).
2. If `path` is given, verify it exists. If it is not given, IPC is
   mandatory: auto-detect the open schematic via `get_open_documents`; with
   no IPC, return `False` and a "no schematic given and none auto-detected"
   error.
3. Build a candidate socket list: `KICAD_API_SOCKET`, then
   `/tmp/kicad/api.sock`, then `/tmp/kicad/api-*.sock`.
4. For each candidate, create `kipy.KiCad(socket_path=..., client_name=...,
   timeout_ms=3000)` and call `get_open_documents(DOCTYPE_SCHEMATIC)`.
   Use the first that answers with a schematic.
5. Match the document to `path` by project directory and name. Drop
   `sheet_path` from the specifier so queries cover all sheets. If a path
   was given but no open document matches, still return `True` for
   simulation, leave IPC unattached, and set `_last_ipc_error` to
   "Eeschema has a different schematic open" so probe/annotate report it.
6. Gate IPC on `get_version() >= 10.99`; a lower version disables IPC with a
   clear message but does not block file-based simulation.
7. Cache the document specifier and socket. `disconnect()` closes kipy and
   clears annotation state.

Return value: `True` if either (a) the explicit path exists and
`kicad-cli` resolves, or (b) the path was auto-detected over IPC. If neither
capability is available, return `False`.

`get_status()` reports `connected`, `path`, `socket`, `version`, `has_ipc`,
and the resolved `kicad_cli`. No exceptions escape to the UI; failures set
`_last_ipc_error`. The UI stops hard-gating Connect on `kicad-cli`: it
connects for IPC-only use and reports that simulation is unavailable when
the CLI is missing.

### Cross-probe

The 10.99 handlers set `CPS_OK` even when `findItemsFromSyncSelection`
returns `nullopt`, and `HighlightNets` silently clears for an unknown name.
Only `CPS_OK` and `CPS_DISABLED` are ever returned. **The bridge must
pre-validate targets itself and treat its own lookup as the source of truth
for success/failure.**

`probe_net(name) -> bool`:

- Resolve `name` case-insensitively against `get_netlist()`: exact match
  first, then a prefix match at a word boundary (same rule as the old
  `IpcProbeClient`). No match → `False`, without sending anything.
- Send `internal.HighlightNets(net_name=[resolved])`.
- `CPS_OK` is success. `CPS_DISABLED` reports that KiCad's auto-highlight
  preference is off (only applies when KiCad classifies the client as
  standalone/kiway).

`probe_part(ref, pin=None) -> bool`:

- Look up the symbol by reference in `get_symbols()` (exact, then
  case-insensitive). No match → `False`.
- With `pin`, resolve it against the symbol's `definition.pins`: match
  `pin.name` first, then `pin.number`. Keep the resolved pin *number* for
  the request. No match → `False`.
- Build `SelectionSpec(footprint=FootprintSelectionSpec(reference=ref))`,
  or `SelectionSpec(pad=PadSelectionSpec(reference=ref, number=<number>))`.
- Send `internal.SyncSelection(context=SSC_EXPLICIT,
  mode=SSM_ITEMS_AND_NETS if pin else SSM_ITEMS_ONLY, items=[...])`.
  `SSC_EXPLICIT` bypasses KiCad's "implicit selection sync disabled"
  preference.

`clear_probe()`: send an empty `SyncSelection` (clears selection). For the
net highlight, send `HighlightNets` with an empty `net_name` list and a
fallback empty name; the live test records which one clears the highlight,
and the implementation keeps that one with a comment.

Reverse probe (Eeschema selection → pqwave) is **not** part of this change.
The IPC layer exposes `get_selection()` so a future follow mode can use it,
but no polling thread or trace-highlighting consumer is added now.

### Back-annotation

Both modes use one **update-in-place lifecycle**, which is authoritative:

- Keep `_dc_ids: net → KIID` and `_cursor_ids: net → (KIID | None, x, y)`.
- For a net already tracked: read the item's current position via
  `GetItemsById`, then `UpdateItems` with the new text and that position.
  This preserves user repositioning. If the read or update fails because
  the user deleted the item, drop the KIID and fall through to create.
- For a net not tracked: resolve a position (labels first, wire/junction
  bounding-box centre as fallback) and `CreateItems` a `SchematicText`
  with `exclude_from_sim`, 1.27 mm text, 0.127 mm stroke.
- For a net no longer in the values dict: `DeleteItems` and drop its entry.
- Text offsets keep the current values (2.54 mm below the label).
- DC and cursor keep separate ID maps, as today.
- On IPC failure: invalidate the client, preserve KIIDs for retry, return
  `False` and set `_last_ipc_error`.

Use kipy's high-level `create_items`, `update_items` and `remove_items`
where they preserve the needed fields; fall back to raw proto commands for
fields the wrappers do not expose.

### Simulation

- `_resolve_kicad_cli`: constructor arg → `state._kicad_config["kicad_cli"]`
  (the existing `kicad_config` API) → `state.tool_paths["kicad_cli"]`
  (compatibility) → `PATH` → `~/Apps/kicad/bin/kicad-cli`.
- For source installs, derive `prefix = dirname(dirname(realpath(cli)))`.
  If `prefix/lib` contains `libkigal.so*` or `libkicommon.so*`, run the
  `kicad-cli` subprocess with `src/lib` prepended to `LD_LIBRARY_PATH` in a
  **copy** of the environment. Apply this only to the kicad-cli call; never
  mutate `os.environ` and never pass it to ngspice. System-install paths
  (`/usr/bin`) do not match the check and are unaffected.
- Pipeline unchanged: export to `<sch_dir>/simulation/<name>.cir`,
  apply `StripSlashes`, `FixDiodePins`, `FixBJTPins`, `MoveControlBlock`,
  run `ngspice -b -r <name>.raw <name>.cir`, return the existing result
  dict (`returncode`, `stdout`, `stderr`, `raw_file`, `netlist`,
  `fix_info`).

### UI and Session API

Menu (`File > KiCad Bridge`), matching the other bridges:

```
Connect
Simulate Now
Disconnect
──────────
Annotate DC
Clear Annotations
──────────
Cross-Probe ▸ Probe Selected Net
               Clear Highlight
```

Control bar: `[status] [Connect] [Simulate Now] [Disconnect] [Annotate DC]
[Clear Annotations]`, with Connect visible only while disconnected.

Session API:

| Command | Behaviour |
|---------|-----------|
| `kicad_connect(path=None)` | explicit path, or auto-detect the open schematic |
| `kicad_disconnect()` | close IPC and clear state |
| `kicad_simulate(sch_path=None)` | unchanged pipeline |
| `kicad_probe_net(name)` | new |
| `kicad_probe_part(ref, pin=None)` | new |
| `kicad_clear()` | new |
| `kicad_annotate_dc(voltages=None)` | unchanged, now reliable |
| `kicad_clear_annotations()` | unchanged |
| `kicad_status()` | new: connected/path/socket/version/CLI |

"Probe Selected Net" uses the selected trace's net name, following the
xschem handler pattern.

### Errors and user-visible status

Distinct messages for:

- `kipy` not importable → install instructions.
- API server not reachable → "Enable Preferences → Plugins → Enable KiCad API".
- No schematic open → "Open a schematic in Eeschema, or pass a path".
- `AS_NOT_READY` → "KiCad is still starting; close dialogs and retry".
- `AS_TOKEN_MISMATCH` → restart the connection.
- version < 10.99 → unsupported.

Probe methods return `bool`; they never raise into the UI. The bridge keeps
`_last_ipc_error` for the log line the UI prints.

## Testing

Unit (no KiCad needed):

- socket candidate ordering and fallback;
- connect succeeds for file-based simulation with no IPC; auto-detect
  without a path fails cleanly with no IPC; a mismatched open document
  leaves IPC unattached but keeps `connected`;
- case-insensitive net resolution (exact, word-boundary prefix, no match);
- probe pre-validation: unknown net, reference or pin returns `False` and
  sends no command; response `CPS_OK` alone is not treated as proof;
- `SyncSelection`/`HighlightNets` command construction, including pin
  name → number resolution;
- annotation lifecycle: create → update-in-place (position preserved) →
  delete, KIID tracking, recreate after a user deletion, retry after
  failure;
- kicad-cli resolution order, including `state._kicad_config` and the
  source-install fallback;
- `LD_LIBRARY_PATH` scoping: only the kicad-cli subprocess env is modified,
  and only for a source prefix;
- netlist pipeline with a stubbed `subprocess.run`.

Live (`@pytest.mark.live`, `pytest.importorskip("kipy")`, skip when no socket):

- `get_version()`, `get_open_documents()`, `get_netlist()` on
  `docs/kicad/examples/bridge.kicad_sch`;
- `HighlightNets("AC_N")` → `CPS_OK`;
- `SyncSelection` for `D3` → one selected symbol, then empty sync clears;
- pin-level sync selects pin items;
- DC annotate creates text, clear removes it (count-checked).

Verification run:

1. `pytest pqwave/tests/test_kicad_bridge.py`
2. `pytest pqwave/tests/test_kicad_live.py` with Eeschema open
3. `make lint`
4. Manual: launch pqwave, connect, probe a net, run Simulate Now, annotate
   and clear.

## Risks

- kipy is a git/dev build. Record the checkout commit in the docs; API churn
  may require regenerating and re-testing.
- The API server is off by default; first-run friction is user-visible but
  reported, not silently patched.
- Annotations are schematic edits. They persist only when the user saves in
  KiCad, same as the other bridges.
- The source install's `LD_LIBRARY_PATH` requirement is handled for
  `kicad-cli`, but a user launching `eeschema` still needs the same wrapper.

## Deferred

- Reverse probe (selection → traces) and a "follow selection" toggle.
- Netlist export over IPC (`GenerateNetlist`) as a replacement for
  `kicad-cli`.
- Auto-enabling the API server via config.
