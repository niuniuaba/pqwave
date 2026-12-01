# KiCad 10.99 Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring pqwave's KiCad bridge to parity with the xschem/lepton bridges on KiCad 10.99: connect, cross-probe, back-annotation, simulation.

**Architecture:** A `KiCadIpc` wrapper owns the `kipy` connection, socket discovery and document context. A `KiCadProbe` wrapper owns the internal `HighlightNets`/`SyncSelection` commands and validates targets before sending. `KiCadBridge` orchestrates connect/simulate/annotate and delegates probing; the UI and Session API sit on top.

**Tech Stack:** Python 3.13 (pqwave venv), PyQt6, `kipy` 0.10.0.dev0 installed editable from `~/Apps/kicad-python.git`, protobuf 5.29.6, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-kicad-bridge-design.md`

## Global Constraints

- KiCad 10.99+ only. No stable-10.0.x fallbacks.
- `kipy` is a user prerequisite (MIT, installed from git). Only `ipc.py` imports it; `probe.py` uses the `cross_probe_pb2` alias re-exported by `ipc.py`.
- Cross-probe uses `kipy.proto.internal.cross_probe_commands_pb2`; kipy has no high-level wrappers.
- KiCad returns `CPS_OK` even for unknown targets. The bridge pre-validates nets, references and pins and treats its own lookup as the source of truth.
- `connected` means a simulation target is set; `has_ipc` means cross-probe/back-annotation is attached. They are independent.
- DC and cursor annotations both use update-in-place and preserve user repositioning.
- `kicad-cli` resolution: constructor arg → `state._kicad_config["kicad_cli"]` → `state.tool_paths["kicad_cli"]` → `PATH` → `~/Apps/kicad/bin/kicad-cli`.
- `LD_LIBRARY_PATH` is derived from the resolved binary's prefix and applied only to the `kicad-cli` subprocess environment. Never mutate `os.environ`; never pass it to ngspice.
- No exceptions escape probe/annotation methods to the UI. Return `bool`, set `_last_ipc_error`.
- Every new `@api_command` needs a `COMMAND_SPECS` entry in `pqwave/tests/test_api_commands.py`.
- Run tests with `venv/bin/python -m pytest`; `QT_QPA_PLATFORM=offscreen` for Qt tests.

## Review Focus

1. **API server absent.** KiCad running with the API disabled, or not running at all: `connect(path)` must still succeed for file-based simulation and report `has_ipc == False`. Tested in Task 3.
2. **Wrong schematic open.** A path is connected while Eeschema has a different schematic open: no probe or annotation may target the wrong document. Tested in Task 3.
3. **Unknown net/reference/pin.** KiCad answers `CPS_OK` regardless; the bridge must return `False` and send nothing. Tested in Task 2.
4. **User-edited annotation text.** The user moves or deletes an annotation between updates: the moved position must be preserved, a deleted item must be recreated. Tested in Task 4.
5. **Source-install kicad-cli.** `~/Apps/kicad/bin/kicad-cli` without `LD_LIBRARY_PATH`: export must work, and the library path must not leak into ngspice. Tested in Task 5.

---

### Task 1: IPC client

**Files:**
- Create: `pqwave/bridge/kicad/ipc.py`
- Test: `pqwave/tests/test_kicad_ipc.py`

**Interfaces:**
- Consumes: `kipy.KiCad`, `kipy.kicad.KiCadVersion`, `kipy.schematic.Schematic`, `kipy.proto.common.types.base_types_pb2.DocumentType`.
- Produces:
  - `class KiCadIpc:`
    - `__init__(self, timeout_ms: int = 3000, client_name: str = "pqwave-kicad-bridge")`
    - `connected -> bool`
    - `socket_path -> str | None`
    - `version -> str | None`
    - `document -> DocumentSpecifier | None`
    - `schematic -> Schematic | None`
    - `detected_path -> str | None` (absolute `.kicad_sch` of the attached document)
    - `last_error: str | None`
    - `connect(self, preferred_path: str = "") -> bool`
    - `close(self) -> None`
    - `send(self, command, response_type) -> Message`
    - `get_open_schematics(self) -> list[DocumentSpecifier]`
    - `candidate_sockets(self) -> list[str]` (static)
  - Module alias `cross_probe_pb2` = `kipy.proto.internal.cross_probe_commands_pb2`, re-exported so no other bridge module imports kipy.

- [ ] **Step 1: Write failing tests**

`pqwave/tests/test_kicad_ipc.py`, with `pytest.importorskip("kipy")` at module level:

```python
def test_candidate_sockets_order(tmp_path, monkeypatch):
    monkeypatch.setenv("KICAD_API_SOCKET", "ipc:///custom.sock")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    (tmp_path / "kicad").mkdir()
    (tmp_path / "kicad" / "api.sock").write_text("")
    (tmp_path / "kicad" / "api-42.sock").write_text("")
    assert KiCadIpc.candidate_sockets() == [
        "ipc:///custom.sock",
        f"ipc://{tmp_path}/kicad/api.sock",
        f"ipc://{tmp_path}/kicad/api-42.sock",
    ]

def test_connect_skips_socket_without_schematic(monkeypatch):
    # first candidate raises kipy ConnectionError, second returns one schematic
    # assert connected is True and socket_path is the second candidate

def test_connect_rejects_older_than_10_99(monkeypatch):
    # get_version() -> KiCadVersion(9, 0, 0, "9.0.0")
    # assert connect(...) is False, last_error mentions 10.99

def test_connect_matches_preferred_path(monkeypatch):
    # two docs: /a/a.kicad_sch and /b/b.kicad_sch; preferred /b/b.kicad_sch
    # assert document.project.name == "b"

def test_detected_path_is_the_attached_document(monkeypatch):
    # doc project.path="/p/", name="x"; connect("")
    # assert detected_path == "/p/x.kicad_sch"

def test_connect_preferred_path_mismatch_returns_false(tmp_path, monkeypatch):
    # only doc is /a/a.kicad_sch; preferred is /b/b.kicad_sch
    # assert connect(...) is False and last_error says a different schematic is open

def test_send_delegates_to_kipy_client(monkeypatch):
    # fake kicad._client.send records (command, response_type)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_ipc.py -v`
Expected: FAIL with `ModuleNotFoundError: pqwave.bridge.kicad.ipc`.

- [ ] **Step 3: Implement `KiCadIpc`**

Key decisions:
- `candidate_sockets()` reads `KICAD_API_SOCKET` (add `ipc://` if missing), then `tempfile.gettempdir()/kicad/api.sock`, then sorted `api-*.sock`; dedupe preserving order.
- `connect()` tries each candidate with `kipy.KiCad(socket_path=..., client_name=..., timeout_ms=...)`, calls `get_open_documents(DOCTYPE_SCHEMATIC)`, and requires `get_version() >= KiCadVersion(10, 99, 0, "")`.
- `preferred_path` matching: compare `realpath(dirname(abspath(preferred_path)))` to `realpath(document.project.path).rstrip(os.sep)` and `document.project.name` to the schematic basename without `.kicad_sch`.
- On mismatch, close the client, set `last_error`, return `False`; the bridge still allows file-only simulation.
- Drop `document.sheet_path` before storing, so queries cover all sheets.
- Set `detected_path` to the preferred path when it matched, otherwise to
  `os.path.join(document.project.path, document.project.name + ".kicad_sch")`.
- `schematic` returns `Schematic(self._kicad._client, self._document)`.
- `send` delegates to `self._kicad._client.send` and turns any exception into `last_error` plus a re-raise; callers catch.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_ipc.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/ipc.py pqwave/tests/test_kicad_ipc.py
git commit -m "feat: add KiCad IPC client with socket and document discovery"
```

---

### Task 2: Cross-probe commands

**Files:**
- Create: `pqwave/bridge/kicad/probe.py`
- Test: `pqwave/tests/test_kicad_probe.py`

**Interfaces:**
- Consumes: `KiCadIpc.schematic`, `KiCadIpc.send`, and `pqwave.bridge.kicad.ipc.cross_probe_pb2` (do not import `kipy` directly).
- Produces:
  - `class KiCadProbe:`
    - `__init__(self, ipc: KiCadIpc)`
    - `last_error: str | None`
    - `probe_net(self, name: str) -> bool`
    - `probe_part(self, ref: str, pin: str | None = None) -> bool`
    - `clear(self) -> bool`
    - `resolve_net(self, name: str) -> str | None`
    - `find_symbol(self, ref: str) -> object | None`
    - `resolve_pin_number(self, symbol, pin: str) -> str | None`

- [ ] **Step 1: Write failing tests**

Fake schematic supplies `get_netlist()` (objects with `.name`) and `get_symbols()` (objects with `.reference` and `.definition.pins`, each pin with `.name`/`.number`). Fake ipc records every `send` call and returns a supplied response.

```python
def test_resolve_net_is_case_insensitive_and_uses_word_boundary():
    # nets ["AC_P", "AC_N", "R10"]; resolve "ac_p" -> "AC_P"; "r1" -> None
def test_probe_net_sends_canonical_name():
    # resolve "ac_n"; assert HighlightNets.net_name == ["AC_N"]; True on CPS_OK
def test_probe_net_unknown_sends_nothing():
    # assert False, no send, last_error mentions the name
def test_probe_net_disabled_returns_false():
    # response status CPS_DISABLED -> False
def test_probe_part_validates_reference_before_sending():
    # unknown ref -> False, no send
def test_probe_part_sends_footprint_selection():
    # ref "D3"; assert SyncSelection.items[0].footprint.reference == "D3"
def test_probe_part_resolves_pin_name_to_number():
    # pin name "K" on a pin with number "1"; assert pad.number == "1"
def test_probe_part_unknown_pin_sends_nothing():
    # assert False and no send
def test_clear_sends_empty_selection_and_empty_nets():
    # assert SyncSelection.items == [] and HighlightNets.net_name == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_probe.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `KiCadProbe`**

- `resolve_net`: exact case-insensitive match, else prefix match at a non-alphanumeric boundary; return the canonical name.
- `find_symbol`: exact `symbol.reference == ref` first, then case-insensitive.
- `resolve_pin_number`: match `pin.name` first, then `pin.number`; return the number.
- `probe_net`: resolve, send `cp.HighlightNets(net_name=[canonical])`, require `response.status == cp.CPS_OK`; `cp.CPS_DISABLED` sets a message about KiCad's auto-highlight preference.
- `probe_part`: validate symbol and pin, build `cp.SelectionSpec` with `footprint` or `pad`, send `cp.SyncSelection(context=cp.SSC_EXPLICIT, mode=cp.SSM_ITEMS_AND_NETS if pin else cp.SSM_ITEMS_ONLY, items=[...])`.
- `clear`: send `cp.SyncSelection()` and `cp.HighlightNets()`; return True only if both answer `CPS_OK`. The live test in Task 8 confirms the empty `HighlightNets` clears the highlight; if it does not, switch to `net_name=[""]` there and keep the comment.
- Catch exceptions from `ipc.send`, set `last_error`, return `False`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_probe.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/probe.py pqwave/tests/test_kicad_probe.py
git commit -m "feat: add KiCad cross-probe with target validation"
```

---

### Task 3: Bridge connection, status and probe delegation

**Files:**
- Modify: `pqwave/bridge/kicad/bridge.py` (constructor and connection section, `probe_*`, `get_status`)
- Test: `pqwave/tests/test_kicad_bridge.py`

**Interfaces:**
- Consumes: `KiCadIpc`, `KiCadProbe`.
- Produces:
  - `KiCadBridge(kicad_cli_path: str = "", ngspice_path: str = "", ipc: KiCadIpc | None = None)`
  - `connect(path: str = "") -> bool`
  - `probe_net(name)`, `probe_part(ref, pin=None)`, `clear_probe()` delegating to `KiCadProbe`
  - `get_status()` adds `"socket"`, `"version"`, keeps `"connected"`, `"path"`, `"has_ipc"`, `"kicad_cli"`.

- [ ] **Step 1: Write failing tests**

Use fake ipc/probe objects; no KiCad needed.

```python
def test_connect_explicit_path_without_ipc_still_succeeds(tmp_path, monkeypatch):
    # bridge with fake ipc.connect -> False; kicad-cli resolved; existing .kicad_sch
    # assert connect(str(sch)) is True, connected_path set, has_ipc False
def test_connect_without_path_requires_ipc():
    # fake ipc.connect -> False; assert connect("") is False
def test_connect_without_path_uses_detected_document(tmp_path):
    # fake ipc.connect -> True and ipc.detected_path -> /p/x.kicad_sch
    # assert connected_path == that path
def test_connect_mismatched_document_keeps_connected(tmp_path):
    # fake ipc.connect -> False with last_error "different schematic"
    # assert True, has_ipc False, last_error preserved
def test_connect_ipc_only_when_cli_missing(tmp_path, monkeypatch):
    # _resolve_kicad_cli raises FileNotFoundError; fake ipc.connect -> True
    # assert True and has_ipc True
def test_probe_methods_delegate():
    # fake probe records calls; assert probe_net/probe_part/clear_probe forward
def test_get_status_reports_socket_and_version():
    # assert keys and values from fake ipc
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_bridge.py -v`
Expected: FAIL on missing constructor argument or missing delegation.

- [ ] **Step 3: Implement**

- Constructor creates `self._ipc = ipc or KiCadIpc()` and `self._probe = KiCadProbe(self._ipc)`.
- `connect(path)`: resolve CLI (catch `FileNotFoundError`); if path given, verify it exists and call `self._ipc.connect(path)`; if no path, require `self._ipc.connect("")`. Set `_connected_path` from the argument or `self._ipc.detected_path`. Return `True` when either capability is present, per the spec.
- Replace the `probe_*` no-op bodies with delegation; keep the same signatures.
- `_has_ipc` returns `self._ipc.connected`.
- `get_status` reports `socket` and `version` from `self._ipc`; `kicad_cli` uses the resolver without raising (empty string on failure).
- `disconnect` closes `self._ipc` and clears annotation state.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_bridge.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/bridge.py pqwave/tests/test_kicad_bridge.py
git commit -m "feat: wire KiCad bridge connect, status and cross-probe"
```

---

### Task 4: Annotation update-in-place

**Files:**
- Modify: `pqwave/bridge/kicad/bridge.py` (annotation section)
- Test: `pqwave/tests/test_kicad_annotations.py`

**Interfaces:**
- Produces (unchanged public names):
  - `annotate_dc(voltages: dict[str, float]) -> bool`
  - `annotate_cursor_values(voltages: dict[str, float]) -> bool`
  - `clear_dc_annotations() -> bool`
  - `clear_cursor_annotations(forget_positions: bool = False) -> bool`
- Private: `_annotate(voltages, ids) -> bool`, `_net_positions(names) -> dict[str, tuple[int, int]]`.

- [ ] **Step 1: Write failing tests**

Fake ipc dispatches on command type and records requests.

```python
def test_new_net_creates_text_at_label_position():
    # net label position (100_000_000, 200_000_000) nm
    # assert CreateItems has one SchematicText at (100_000_000, 197_460_000)
def test_existing_net_updates_in_place_at_current_position():
    # ids={"ac_p": ("kiid-1", 1, 2)}; GetItemsById returns (50, 60)
    # assert UpdateItems carries position (50, 60), not (1, 2)
def test_user_deleted_item_is_recreated():
    # GetItemsById returns no items; assert CreateItems sent and id replaced
def test_disappeared_net_is_deleted():
    # ids has "ac_n" but values only "ac_p"; assert DeleteItems includes its KIID
def test_failed_send_returns_false_and_keeps_ids():
    # send raises; assert False and ids unchanged
def test_clear_cursor_without_forget_keeps_positions():
    # ids become (None, x, y)
def test_clear_cursor_with_forget_drops_ids():
    # ids == {}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_annotations.py -v`
Expected: FAIL (current code deletes and recreates DC texts; no position read-back).

- [ ] **Step 3: Implement**

Rewrite the annotation section around `_annotate`:
1. Resolve positions for new nets only via `_net_positions` (labels first, wire/junction bbox fallback, cached).
2. For tracked nets: `GetItemsById`; if present, `UpdateItems` with the current position and new text; if absent, fall back to create.
3. Create new texts as raw `SchematicText` protos packed into `CreateItems`; track returned KIIDs.
4. Delete texts for nets no longer present.
5. `annotate_dc` and `annotate_cursor_values` call `_annotate` with their own ID maps.
6. Keep text size 1.27 mm, stroke 0.127 mm, 2.54 mm offset, `exclude_from_sim=True`.
7. On any send failure, call `self._ipc.close()` only when the error is a
   connection error; otherwise keep IDs for retry and return False.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_annotations.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/bridge.py pqwave/tests/test_kicad_annotations.py
git commit -m "refactor: update KiCad annotations in place"
```

---

### Task 5: kicad-cli resolution, library path and simulation

**Files:**
- Modify: `pqwave/bridge/kicad/bridge.py` (`_resolve_kicad_cli`, `export_netlist`, `simulate`, new `_kicad_env`)
- Test: `pqwave/tests/test_kicad_cli.py`

**Interfaces:**
- Produces:
  - `_resolve_kicad_cli(self) -> str`
  - `_kicad_env(self, cli: str) -> dict[str, str]`
  - `export_netlist(self, sch_path: str) -> str` passes `env=...`.

- [ ] **Step 1: Write failing tests**

```python
def test_resolve_order_prefers_config_then_tool_paths(tmp_path, monkeypatch):
    # state._kicad_config={"kicad_cli": "/cfg/cli"}; tool_paths={"kicad_cli": "/tp/cli"}
    # assert resolver returns /cfg/cli
def test_resolve_falls_back_to_source_install(tmp_path, monkeypatch):
    # PATH lookup empty; create <tmp>/bin/kicad-cli + <tmp>/lib/libkigal.so.1
    # monkeypatch pqwave.bridge.kicad.bridge._SOURCE_KICAD_CLI to that bin path
    # assert resolver returns the bin path
def test_env_prepends_source_lib_without_mutating_environ(tmp_path, monkeypatch):
    # cli=<tmp>/bin/kicad-cli, lib dir has libkigal.so.1
    # assert env["LD_LIBRARY_PATH"].startswith(str(tmp/"lib"))
    # assert os.environ unchanged
def test_env_leaves_system_path_untouched():
    # cli="/usr/bin/kicad-cli"; assert env == os.environ copy
def test_export_netlist_passes_env_only_to_kicad_cli(tmp_path, monkeypatch):
    # subprocess.run records kwargs for the export call
def test_simulate_runs_ngspice_without_kicad_lib_path(tmp_path, monkeypatch):
    # export then ngspice; assert ngspice env has no prepended kicad lib
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_cli.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement**

- Define module constant `_SOURCE_KICAD_CLI = os.path.expanduser("~/Apps/kicad/bin/kicad-cli")`.
- `_resolve_kicad_cli`: constructor arg → `state._kicad_config["kicad_cli"]` → `state.tool_paths["kicad_cli"]` → `shutil.which("kicad-cli")` → `_SOURCE_KICAD_CLI`; raise `FileNotFoundError` with install instructions.
- `_kicad_env`: `prefix = dirname(dirname(realpath(cli)))`; if `prefix/lib` contains `libkigal.so*` or `libkicommon.so*`, return `os.environ.copy()` with `LD_LIBRARY_PATH` prefixed; otherwise return the copy unchanged.
- `export_netlist` passes `env=self._kicad_env(kicad_cli)` to `subprocess.run`.
- `simulate` calls ngspice without that env.
- Keep the existing pipeline and output paths (`<sch_dir>/simulation/<name>.cir|.raw`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_kicad_cli.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/bridge.py pqwave/tests/test_kicad_cli.py
git commit -m "fix: resolve source-install kicad-cli and scope its library path"
```

---

### Task 6: UI parity — control bar, menu, handlers

**Files:**
- Modify: `pqwave/bridge/kicad/control_bar.py`
- Modify: `pqwave/ui/menu_manager.py` (KiCad submenu, ~245-285)
- Modify: `pqwave/ui/main_window.py` (`_setup_kicad_control_bar`, `_on_kicad_connect`, callbacks dict ~2685)
- Test: `pqwave/tests/test_kicad_ui.py`

**Interfaces:**
- `KiCadControlBar` gains `connect_clicked`, `set_connected(bool)`, `set_status(str)`, `set_simulating(bool)`; keeps `refresh()`.
- New callbacks: `"kicad_probe_net"` and `"kicad_clear"`; handlers `_on_kicad_probe_net_selected` and `_on_kicad_clear_probe`.
- Menu adds `Cross-Probe` with `Probe Selected Net` and `Clear Highlight`.

- [ ] **Step 1: Write failing tests**

`QT_QPA_PLATFORM=offscreen`; a fake bridge with `get_status()`.

```python
def test_control_bar_shows_connect_only_when_disconnected(qapp):
    # bar.set_connected(False) -> connect visible, others hidden
    # bar.set_connected(True)  -> connect hidden, others visible
def test_control_bar_status_text(qapp):
    # set_status("IPC ✓") -> label text contains "IPC ✓"
def test_control_bar_connect_signal(qapp):
    # QSignalSpy / list append on connect_clicked; click the button
def test_kicad_menu_has_cross_probe_actions(qapp, tmp_path):
    # MenuManager with minimal callbacks; find "Probe Selected Net" and "Clear Highlight"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen venv/bin/python -m pytest pqwave/tests/test_kicad_ui.py -v`
Expected: FAIL (no connect signal / no cross-probe actions).

- [ ] **Step 3: Implement**

- Control bar: adopt the xschem/lepton layout `[status] [Connect] [Simulate] [Disconnect] [Annotate] [Clear]`; `refresh()` reads the bridge when present.
- Menu: add `Connect` (no ellipsis, matching others), keep `Simulate Now`, `Disconnect`, annotations, then `Cross-Probe ▸ Probe Selected Net / Clear Highlight`.
- main_window: wire `connect_clicked` to `_on_kicad_connect`; add the two handlers using `_extract_net_name` on the selected trace (mirror `_on_xschem_probe_net_selected`); register `kicad_probe_net`/`kicad_clear` in the callbacks dict.
- `_on_kicad_connect`: remove the hard `kicad-cli` abort; report `IPC: available/unavailable` and the CLI path; keep the file-existence check.

- [ ] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen venv/bin/python -m pytest pqwave/tests/test_kicad_ui.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/bridge/kicad/control_bar.py pqwave/ui/menu_manager.py pqwave/ui/main_window.py pqwave/tests/test_kicad_ui.py
git commit -m "feat: add KiCad cross-probe menu, control bar and handlers"
```

---

### Task 7: Session API commands

**Files:**
- Modify: `pqwave/session/api.py` (KiCad methods ~858-975; add `@api_command` registrations near the other bridge commands)
- Modify: `pqwave/tests/test_api_commands.py` (`COMMAND_SPECS` and behavior tests)

**Interfaces:**
- `kicad_connect(path: str | None = None) -> dict`
- `kicad_probe_net(name: str) -> dict`
- `kicad_probe_part(ref: str, pin: str | None = None) -> dict`
- `kicad_clear() -> dict`
- `kicad_status() -> dict`
- Existing `kicad_disconnect`, `kicad_simulate`, `kicad_annotate_dc`, `kicad_clear_annotations`, `kicad_config` keep their signatures.
- All ten commands registered with `@api_command`.

- [ ] **Step 1: Write failing tests**

Add to `COMMAND_SPECS`:

```python
"kicad_connect": {"needs": "none", "valid_call": "kicad_connect(path=None)"},
"kicad_disconnect": {"needs": "none", "valid_call": "kicad_disconnect()"},
"kicad_simulate": {"needs": "bridge", "valid_call": "kicad_simulate(sch_path=None)"},
"kicad_probe_net": {"needs": "bridge", "valid_call": "kicad_probe_net('AC_N')"},
"kicad_probe_part": {"needs": "bridge", "valid_call": "kicad_probe_part('D3', pin='1')"},
"kicad_clear": {"needs": "bridge", "valid_call": "kicad_clear()"},
"kicad_annotate_dc": {"needs": "bridge", "valid_call": "kicad_annotate_dc({})"},
"kicad_clear_annotations": {"needs": "bridge", "valid_call": "kicad_clear_annotations()"},
"kicad_status": {"needs": "none", "valid_call": "kicad_status()"},
"kicad_config": {"needs": "none", "valid_call": "kicad_config('kicad_cli')"},
```

Behavior tests:

```python
def test_kicad_connect_without_path_returns_error_when_no_ipc(monkeypatch):
    # fake bridge.connect("") -> False; result["status"] == "error"
def test_kicad_probe_net_maps_false_to_error(monkeypatch):
    # fake bridge.probe_net -> False; result["status"] == "error"
def test_kicad_probe_net_maps_true_to_ok(monkeypatch):
    # fake bridge.probe_net -> True; result["status"] == "ok"
def test_kicad_status_includes_connected_and_ipc(monkeypatch):
    # result keys include connected, has_ipc, socket, version
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest pqwave/tests/test_api_commands.py -k kicad -v`
Expected: FAIL — commands are not in the registry (`test_all_commands_have_spec` will list the missing specs or the behavior tests cannot resolve the command).

- [ ] **Step 3: Implement**

- `kicad_connect(path=None)`: if `path` is given, keep the extension/existence checks; call `bridge.connect(path)`. If omitted, call `bridge.connect("")`. On `False`, return `{"status": "error", "message": ...}`; on `True`, return `{"status": "ok", "path": ..., "ipc": ...}`.
- Probe commands use `self._get_kicad_bridge()` and map `bool` through a KiCad-aware equivalent of `_bridge_status` (message mentions the KiCad bridge).
- `kicad_status` returns `bridge.get_status()`.
- Add the `@api_command` registrations in the same style as the lepton block.
- Update the `kicad_config` docstring to name `_kicad_config` as the canonical store.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/bin/python -m pytest pqwave/tests/test_api_commands.py -k kicad -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pqwave/session/api.py pqwave/tests/test_api_commands.py
git commit -m "feat: expose KiCad connect, probe and status in the session API"
```

---

### Task 8: Live verification and documentation

**Files:**
- Create: `pqwave/tests/test_kicad_live.py`
- Modify: `docs/kicad/guide.md` (Level-1 warning, IPC setup, cross-probe, commands)
- Modify: `docs/kicad/guide.html` (the same sections; no pandoc on this host)
- Modify: `docs/kicad/lessons-learned.md` (10.99 handlers now exist; kipy git install recipe)

**Interfaces:**
- Live tests use `KiCadIpc`, `KiCadProbe`, `KiCadBridge` against a running Eeschema.

- [ ] **Step 1: Write the live test file**

```python
pytest.importorskip("kipy")

def _live_ipc():
    ipc = KiCadIpc()
    if not ipc.connect():
        pytest.skip("no KiCad 10.99 API with an open schematic")
    return ipc

def test_live_version_and_netlist():
    # version starts with "10.99"; get_netlist() non-empty
def test_live_probe_net():
    # find a net from the netlist; assert KiCadProbe(ipc).probe_net(net) is True
def test_live_probe_part_and_clear():
    # first symbol reference; assert probe_part(ref) True; probe_part(ref, pin_name) True; clear() True
def test_live_unknown_targets_return_false():
    # probe_net("NO_SUCH_NET") is False; probe_part("NO_SUCH_REF") is False
def test_live_dc_annotate_and_clear():
    # bridge.annotate_dc({net: 1.0}) is True; bridge.clear_dc_annotations() is True
```

Notes:
- The test document must be `docs/kicad/examples/bridge.kicad_sch` opened in Eeschema (nets include `AC_P`, `AC_N`; symbols include `D3`).
- Skip cleanly if another schematic is open or the API server is off.
- The annotation test must delete what it creates; it edits the open document, so it must not save and should restore the original state.

- [ ] **Step 2: Run the live tests with Eeschema open**

```bash
KICAD_CONFIG_HOME=/tmp/pqwave-kicad-test LD_LIBRARY_PATH=/home/wing/Apps/kicad/lib \
  /home/wing/Apps/kicad/bin/eeschema /home/wing/Apps/pqwave.git/docs/kicad/examples/bridge.kicad_sch
```

Then in another shell:

```bash
venv/bin/python -m pytest pqwave/tests/test_kicad_live.py -v
```

Expected: PASS (or SKIP with the reason when Eeschema is not open).

- [ ] **Step 3: Update the docs**

- `guide.md`: replace the Level-1 warning with the 10.99 cross-probe feature set; document `HighlightNets`/`SyncSelection`; add kipy git install steps (checkout, `kicad` shim dir with `api` symlink and `.git` file, `uv pip install -e`); document the API server preference, socket discovery, and the source-install `LD_LIBRARY_PATH` handling; list the new Session API commands.
- `guide.html`: apply the same edits to the headings `Integration levels`, `Back-Annotation`, and `Session API Commands`. Keep the existing inline styling.
- `lessons-learned.md`: correct the statement that selection handlers are missing; record the 10.99 handler names and the verified live results; add the kipy install recipe and the PID-socket note.

- [ ] **Step 4: Run the full targeted suite and lint**

```bash
venv/bin/python -m pytest pqwave/tests/test_kicad_ipc.py pqwave/tests/test_kicad_probe.py \
  pqwave/tests/test_kicad_bridge.py pqwave/tests/test_kicad_annotations.py \
  pqwave/tests/test_kicad_cli.py pqwave/tests/test_kicad_ui.py -q
venv/bin/python -m pytest pqwave/tests/test_api_commands.py -q
make lint
```

Expected: all tests pass; flake8 and mypy report no new errors.

- [ ] **Step 5: Manual UI smoke test**

Launch pqwave, open a `.raw`, connect to the KiCad example, use `File > KiCad Bridge > Cross-Probe > Probe Selected Net` on `AC_N`, run `Simulate Now`, `Annotate DC`, then `Clear Annotations`. Record the observed results.

- [ ] **Step 6: Commit**

```bash
git add pqwave/tests/test_kicad_live.py docs/kicad/
git commit -m "test: add KiCad 10.99 live tests and update bridge docs"
```

---

## Completion Checklist

- [ ] `connect(path)` works for simulation with no IPC; auto-detect without a path requires IPC.
- [ ] Cross-probe net/part/pin works and unknown targets return `False` without sending.
- [ ] DC and cursor annotations update in place, preserve user moves, recreate deleted texts.
- [ ] Source-install `kicad-cli` runs with its private library path; ngspice is unaffected.
- [ ] UI menu and control bar match the other bridges.
- [ ] All ten `kicad_*` Session API commands are registered and covered.
- [ ] Live tests pass against Eeschema 10.99 with `bridge.kicad_sch`.
- [ ] `make lint` clean; no regressions in the existing test suite.
