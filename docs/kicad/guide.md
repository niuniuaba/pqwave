# KiCad Integration User Guide

pqwave integrates with KiCad Eeschema through a connect-and-simulate workflow. This guide covers the integration features and walks through real analysis workflows.

> **No KiCad source modifications required.** Simulation works with pre-built KiCad binaries (version 8.0+). KiCad 10.99 with the KiCad API enabled and kicad-python installed adds cross-probe (highlight nets, parts and pins in Eeschema) and back-annotation (stamping simulation values onto the schematic).

## Table of Contents

### Part 1 — Feature Reference
- [Overview: How It Works](#overview-how-it-works)
- [Netlist Pipeline](#netlist-pipeline)
- [Netlist Post-Processor](#netlist-post-processor)
- [Cross-Probe / Back-Annotation](#cross-probe--back-annotation)
- [Session API Commands](#session-api-commands)

### Part 2 — Setup and Worked Tutorials
- [IPC API Setup (KiCad 10+)](#ipc-api-setup-kicad-10)
- [Example Overview](#example-overview)
- [Example 1: Full-Wave Bridge Rectifier](#example-1-full-wave-bridge-rectifier)
- [Example 3: BJT Pin Fix Verification](#example-3-bjt-pin-fix-verification)
- [Standalone Scripting Example](#standalone-scripting-example)

---

## Part 1 — Feature Reference

### Overview: How It Works

```
KiCad (stock binary)                    pqwave
───────────────                        ──────
                                       File > KiCad Bridge > Connect
User edits .kicad_sch                  (selects .kicad_sch file)
                                       Simulate Now:
                                         kicad-cli exports netlist
                                         Post-processor fixes:
                                           ✓ strip / from nodes
                                           ✓ fix diode pin order
                                           ✓ fix BJT/MOSFET pin order
                                           ✓ move .control block
                                         ngspice -b -r result.raw
Saves (Ctrl+S) ──► manual re-sim ──►   Loads, displays ALL signals

KiCad 10.99 with the KiCad API enabled:
  HighlightNets    ◄────────────────   Select a net (cross-probe)
  SyncSelection    ◄────────────────   Select a part or pin (cross-probe)
  DC Annotate      ◄────────────────   Stamps DC op values as text
  Cursor XA/B      ◄────────────────   Live value at cursor position
```

pqwave runs the simulation externally via ngspice and loads the results for analysis. Use **Simulate Now** to re-run after schematic changes.

> **Cross-probe (KiCad 10.99):** pqwave drives Eeschema's `HighlightNets` and
> `SyncSelection` API handlers, so a net, a symbol or a single pin can be
> selected in Eeschema from pqwave's UI or Session API. The probe resolves every
> target against the open schematic before sending — KiCad answers `CPS_OK` even
> for unknown targets (an unknown net silently clears the highlight), so the
> bridge treats its own lookup as the source of truth. Clearing sends an empty
> `SyncSelection` and an empty `HighlightNets`. Earlier KiCad releases do not
> register these handlers; the bridge requires 10.99 or newer over IPC.

The netlist post-processor fixes four known KiCad export issues automatically:

1. **Node name slashes** — Strips `/` prefix from root-level net names
2. **Diode pin ordering** — Reverses anode/cathode to match SPICE convention
3. **BJT/MOSFET/JFET pin ordering** — Reorders pins to SPICE convention
4. **`.control` block placement** — Moves to correct position before `.end`

### Netlist Pipeline

The KiCad Bridge processes schematics through a three-stage pipeline:

| Stage | Action | Details |
|-------|--------|---------|
| Export | `kicad-cli sch export netlist --format spice` | Generates SPICE netlist from `.kicad_sch` file |
| Post-process | Fix node names, pin ordering, `.control` placement | See [Netlist Post-Processor](#netlist-post-processor) |
| Simulate | `ngspice -b -r output.raw circuit.cir` | Runs batch simulation, produces standard `.raw` file |

**Configuration** — set via **Settings > External Converter Paths** or API:

| Setting | Default | Description |
|---------|---------|-------------|
| `kicad_cli` | auto-detected | Path to kicad-cli binary |
| `ngspice` | auto-detected | Path to ngspice binary |
| Netlist fix: strip slashes | `true` | Remove leading `/` from node names |
| Netlist fix: diode pins | `true` | Swap diode pin order to SPICE convention |
| Netlist fix: BJT/MOSFET pins | `true` | Reorder transistor pins to SPICE convention |

**IPC cross-probe and back-annotation** require KiCad 10.99 or newer with the KiCad API enabled and kicad-python installed. See [IPC API Setup](#ipc-api-setup-kicad-10).

### Netlist Post-Processor

The post-processor applies four categories of fixes to the exported netlist before simulation:

#### 1. Node Name Normalization

KiCad prefixes root-level net names with `/` (its internal sheet path separator). ngspice treats `/d1` and `d1` as different nodes, which silently breaks behavioral source expressions like `V={V(d1)}`.

| Before (KiCad export) | After (fixed) |
|----------------------|---------------|
| `D1 /d1 /ox D1N4148` | `D1 d1 ox D1N4148` |
| `V1 /AC_P /AC_N SIN(...)` | `V1 AC_P AC_N SIN(...)` |
| `B1 /out 0 V=V(/d1)` | `B1 out 0 V=V(d1)` |

The fix strips leading `/` from all node references — in component connections and inside `V()`/`I()` expressions.

> **Why this matters for real circuits:** Behavioral sources (B-sources) with expressions like `V={V(d1)}` silently read 0 V instead of the actual node voltage when the `/` is present, because `V(d1)` and node `/d1` are different names. Without this fix, models using B-sources produce garbage output.

#### 2. Semiconductor Pin Ordering

KiCad symbols follow IPC standard (pin numbering matches physical package). SPICE expects a fixed logical order per device type. **This affects every diode, BJT, MOSFET, and JFET in every schematic.**

| Device | KiCad Pin Order | SPICE Expects | Fix Applied |
|--------|----------------|---------------|-------------|
| **Diode (D)** | Pin 1=K, Pin 2=A (cathode first) | Anode, Cathode | Swap pins |
| **BJT (Q)** | Varies by package (TO-92, SOT-23, etc.) | Collector, Base, Emitter | Reorder to C-B-E |
| **MOSFET (M)** | Varies by package | Drain, Gate, Source | Reorder to D-G-S |
| **JFET (J)** | Varies by package | Drain, Gate, Source | Reorder to D-G-S |

The post-processor reads `Sim.Pins` from the `.kicad_sch` file to determine the actual symbol pin mapping, then reorders the netlist lines accordingly. A warning is logged to the console for each fixed device.

> **Why this happens:** KiCad's primary purpose is PCB layout, so its symbols follow IPC-7351 (pin 1 = cathode for diodes, pin numbering matches physical package footprints for transistors). SPICE was created in 1971 for circuit simulation and uses a different pin ordering convention. KiCad has an "Alternate Node Sequence" field to bridge this gap, but it's buried in a dialog, resets when changing models, and must be set manually per-symbol. pqwave's post-processor handles it automatically.

#### 3. `.control` Block Placement

KiCad writes schematic text directives in visual order (left-to-right on the sheet), which can place `.control`/`.endc` blocks before circuit elements. The post-processor moves any `.control`...`.endc` block to just before `.end`.

| Before (KiCad export) | After (fixed) |
|----------------------|---------------|
| `.control` / `run` / `write` / `.endc` | `.PARAM ...` |
| `.PARAM ...` | `R1 ... C1 ... V1 ...` |
| `R1 ... C1 ... V1 ...` | `.control` / `run` / `write` / `.endc` |
| `.end` | `.end` |

**Disable individual fixes** via settings if you have manually corrected your schematic or symbol libraries.

### Cross-Probe / Back-Annotation

#### Cross-Probe

**What it is:** Cross-probe selects the signal you are looking at in pqwave inside the open Eeschema document. Three targets are supported:

| Target | Command sent | UI | Session API |
|--------|--------------|----|-------------|
| Net | `HighlightNets(net_name=[...])` | **File > KiCad Bridge > Cross-Probe > Probe Selected Net** | `kicad_probe_net(name)` |
| Part | `SyncSelection` with a footprint selection | same submenu, part name | `kicad_probe_part(ref)` |
| Pin | `SyncSelection` with a pad selection | same submenu, `ref pin` | `kicad_probe_part(ref, pin)` |
| Clear | empty `SyncSelection` + empty `HighlightNets` | **File > KiCad Bridge > Cross-Probe > Clear Highlight** | `kicad_clear()` |

**Resolution before sending:** KiCad's handlers answer `CPS_OK` even when the
target does not exist, so the bridge resolves every target against the open
schematic first and returns `False` without sending anything when the lookup
fails:

- **Nets** — case-insensitive. An exact match wins; otherwise a net whose name
  starts with the query matches only if the next character is non-alphanumeric
  (`AC_P` matches `AC_P/VDD`, never `AC_PX`).
- **Parts** — exact reference first, then a case-insensitive pass.
- **Pins** — matched by pin name first, then by pin number.

**Requirements:** KiCad 10.99 or newer with the KiCad API enabled (see
[IPC API Setup](#ipc-api-setup-kicad-10)). Cross-probe is independent of
simulation: a bridge connected for file-based simulation can have `has_ipc`
false, in which case the probe commands return `False` with a status message.

#### Back-Annotation

**What it is:** Back-annotation stamps simulation results onto the KiCad schematic as text. Two modes are available:

1. **DC Annotate** (button) — stamps the mean voltage of every `v(node)` variable onto the schematic. Best used with DC operating-point or DC-sweep simulations.

2. **Cursor back-annotation** (automatic) — when you move cursor A or B on a trace in pqwave, the trace value at that cursor position is stamped onto the schematic as a single text item. Debounced at 250ms.

Both modes require KiCad 10.99 or newer with the KiCad API enabled and kicad-python installed.

**How it works:** pqwave communicates with KiCad Eeschema via the IPC API. Schematic text items are created via `CreateItems` and updated in-place via `UpdateItems`, preserving any user-applied repositioning.

**Requirements:**
- KiCad 10.99 or newer with the KiCad API enabled (Preferences → Plugins → Enable KiCad API)
- `kicad-python` (`kipy`) installed in your pqwave Python environment
- See [IPC API Setup](#ipc-api-setup-kicad-10) for detailed setup instructions

**Fallback behavior:** If the IPC API is unavailable, pqwave falls back to `kicad-cli` for netlist export, but back-annotation is skipped with a status message. The simulation pipeline works without IPC.

### Session API Commands

All KiCad Bridge operations are available through the Session API.

**Pipeline Control:**

| Command | Signature | Description |
|---------|-----------|-------------|
| `kicad_connect` | `kicad_connect(path=None)` | Connect to a .kicad_sch file, or to the schematic already open in Eeschema when no path is given. |
| `kicad_simulate` | `kicad_simulate(sch_path=None)` | Run export → post-process → ngspice → load. Uses connected path if none given. |
| `kicad_disconnect` | `kicad_disconnect()` | Disconnect from the schematic. |

**Cross-Probe (requires the KiCad API, 10.99+):**

| Command | Signature | Description |
|---------|-----------|-------------|
| `kicad_probe_net` | `kicad_probe_net(name)` | Highlight a net in Eeschema. Returns `status: ok`, or `status: error` with the reason when the net cannot be resolved. |
| `kicad_probe_part` | `kicad_probe_part(ref, pin=None)` | Select a symbol, or one of its pins, in Eeschema. Pin may be a name or number. |
| `kicad_clear` | `kicad_clear()` | Clear the Eeschema selection and net highlight. |

**Back-Annotation (requires IPC API):**

| Command | Signature | Description |
|---------|-----------|-------------|
| `kicad_annotate_dc` | `kicad_annotate_dc(voltages=None)` | Stamp DC operating-point values as schematic text. Auto-collects from active panel if no dict given. |
| `kicad_clear_annotations` | `kicad_clear_annotations()` | Remove all back-annotation text from schematic. |

**Configuration and status:**

| Command | Signature | Description |
|---------|-----------|-------------|
| `kicad_status` | `kicad_status()` | Report connection state: `connected`, `path`, `kicad_cli`, `can_simulate`, `has_ipc`, `socket`, `version`. |
| `kicad_config` | `kicad_config(key, value=None)` | Get or set bridge configuration. Keys: `kicad_cli`. |

---

## Part 2 — Setup and Worked Tutorials

### Example Overview

Every tutorial starts from a `.kicad_sch` file in `docs/kicad/examples/`. Open it in KiCad Eeschema to follow along.

| Example | Schematic File | Circuit | Analysis | Demonstrates |
|---------|---------------|---------|----------|-------------|
| Bridge Rectifier | `bridge.kicad_sch` | Full-wave bridge + filter cap | Transient 40 ms, 100 Hz input | Diode pin fix, basic pipeline |
| BJT Amplifier | `bjt_amplifier.kicad_sch` | Two-stage BJT amplifier | Transient 10 ms | BJT pin fix, multi-signal analysis |

**Prerequisites:**
- KiCad 8.0+ with `kicad-cli` in PATH
- ngspice 42+ in PATH
- KiCad 10.99+ with the KiCad API and kicad-python for cross-probe and back-annotation
- pqwave installed

---

## IPC API Setup (KiCad 10+)

pqwave uses the KiCad IPC API for cross-probe (net/part/pin selection) and
back-annotation (stamping simulation values onto the schematic as text).  This
requires **KiCad 10.99 or newer** with the KiCad API server enabled.

### Prerequisites

1. **KiCad 10.99 or newer** installed and running.

2. **Enable the KiCad API** — it is **off by default**:
   - Open KiCad → Preferences → Plugins
   - Check **Enable KiCad API**
   - Restart KiCad

   The server creates its socket at `/tmp/kicad/api.sock` (or, for a second
   KiCad process such as a standalone `eeschema` alongside the project
   manager, `/tmp/kicad/api-<pid>.sock`).  pqwave discovers the socket in
   this order: `$KICAD_API_SOCKET` if set, then `api.sock`, then every
   `api-*.sock`; it attaches to the first that has a schematic open.

3. **kicad-python** (`kipy`) installed in your pqwave Python environment.
   PyPI's 0.7.1 is too old (no schematic support); install from Git with the
   local KiCad source as the `kicad` submodule.  This is the recipe used for
   the 10.99 build:

   ```bash
   git clone https://gitlab.com/kicad/code/kicad-python.git ~/Apps/kicad-python.git
   cd ~/Apps/kicad-python.git

   # The clone leaves `kicad` as an uninitialised submodule (an empty
   # directory).  Replace it with a real directory that points at the KiCad
   # source checkout the build is matched against:
   rmdir kicad 2>/dev/null || rm -rf kicad
   mkdir kicad
   ln -s ~/Apps/kicad.git/api kicad/api
   printf 'gitdir: %s\n' "$HOME/Apps/kicad.git/.git" > kicad/.git

   uv pip install -e .
   ```

   The `api` symlink exposes KiCad's `.proto` files; the `.git` file makes
   the directory a valid worktree of the KiCad repository so upstream tooling
   can identify the revision.  The package build pins `protoc-wheel-0==29`
   (protobuf 5.29.6), which matches the protos generated by the 10.99 source
   tree — a mismatched `protoc`/protobuf pair fails at import time.

4. **Source-install library path.**  A KiCad built from source keeps its
   shared libraries in `<prefix>/lib` without installing a loader
   configuration, so its binaries need:

   ```bash
   export LD_LIBRARY_PATH=~/Apps/kicad/lib:$LD_LIBRARY_PATH
   ```

   This is needed to start `eeschema` itself.  For netlist export, pqwave
   handles it automatically: when the resolved `kicad-cli` lives in a prefix
   whose `lib/` contains `libkigal.so`/`libkicommon.so`, the bridge adds that
   directory to `LD_LIBRARY_PATH` **for the kicad-cli subprocess only**.
   The rest of pqwave and ngspice are unaffected, and `os.environ` is not
   modified.

### Verifying the Setup

```bash
python -c "import kipy; print('kicad-python OK')"
```

If you see `ModuleNotFoundError`, the package is not installed.
If you see `kicad-python OK`, you're ready.

### Connection Status

The KiCad control bar shows the connection state:
- **Green IPC ✓**: Connected to schematic, IPC available (cross-probe and back-annotation ready)
- **Green IPC ✗**: Connected to schematic, IPC unavailable (simulation only)
- **Gray**: Not connected

### Troubleshooting

| Problem | Solution |
|---------|----------|
| "kicad-python is required" | Install kicad-python (see above). |
| "Annotation skipped — IPC API not available" | Check KiCad is running with the KiCad API enabled. Preferences → Plugins → Enable KiCad API. Restart KiCad. |
| "cannot import name 'SchematicText'" | Your kicad-python is too old (0.7.1 from PyPI). Upgrade from Git or build from source. |
| "no KiCad API socket found" | The KiCad API is off by default. Enable it in Preferences → Plugins. |
| "Connection refused" | KiCad may not have the API server enabled, or an old socket file is stale. See above. |
| A standalone `eeschema` is not found | It has its own socket (`/tmp/kicad/api-<pid>.sock`); pqwave scans `api-*.sock` after `api.sock`. |
| "KiCad 10.x is too old" | Cross-probe and back-annotation require 10.99 or newer. |

### Workflow (IPC API, Recommended)

1. Open your schematic in **KiCad 10.99+** with the KiCad API enabled
2. In pqwave: **File → KiCad Bridge → Connect**
3. Select your `.kicad_sch` file (or connect without a path to attach to the
   document already open in Eeschema)
4. Click **Simulate Now**: pqwave exports the SPICE netlist, post-processes
   it, runs ngspice, and loads the `.raw` results
5. **Cross-probe**: with a trace selected (or visible), choose
   **File → KiCad Bridge → Cross-Probe → Probe Selected Net**; the net
   highlights in Eeschema.  **Clear Highlight** removes the selection.

### Workflow (kicad-cli Fallback)

1. Same as above, but without IPC: cross-probe and back-annotation are unavailable
2. The control bar shows "IPC ✗"
3. Netlist export and simulation still work

---

### Example 1: Full-Wave Bridge Rectifier

A simple circuit with a common but silently-breaking KiCad export bug. The pipeline catches and fixes diode pin ordering, turning a wrong negative output into the correct rectified waveform.

**Start here:** Open `docs/kicad/examples/bridge/bridge.kicad_sch` in KiCad Eeschema.

**Circuit:**
- V1: 100 V, 100 Hz sinusoidal AC source
- D1–D4: 1N4148 diodes in full-wave bridge configuration
- C1: 47 µF filter capacitor
- R1+R2: 2 kΩ resistive load (voltage divider)

**Key fix:** All four diodes — KiCad exports them cathode-first (K, A) but SPICE reads anode-first (A, K).

#### Step 1: Set Up and Simulate

1. In pqwave: **File > KiCad Bridge > Connect**.
2. Select **`docs/kicad/examples/bridge/bridge.kicad_sch`**.
3. The bridge status bar shows: **KiCad: bridge.kicad_sch** (green).
4. Click **Simulate Now**.
5. The pipeline runs and loads results.

**Or via API:**
```python
api.kicad_connect("docs/kicad/examples/bridge/bridge.kicad_sch")
api.kicad_simulate()
```

**Expected output:** The console shows four diode pin fixes:
```
[kicad] Fixing D1: swapped pins (K-A → A-K)
[kicad] Fixing D2: swapped pins (K-A → A-K)
[kicad] Fixing D3: swapped pins (K-A → A-K)
[kicad] Fixing D4: swapped pins (K-A → A-K)
[kicad] Simulation complete: 6 signals loaded
```

The signal browser lists: `v(ac_p)`, `v(ac_n)`, `v(r1)`, `v(r2)`, `i(v1)`, `time`.

#### Step 2: View the Rectified Output

1. Double-click **v(r1)** in the signal browser.
2. Double-click **v(ac_p)** to overlay.
3. v(r1) shows a positive DC level (~98 V) with small ripple, overlaid on the sinusoidal v(ac_p).

**Expected output:**
- v(r1) mean: ~+98 V DC (100 V peak − 2 × Vf diode drop)
- v(r1) ripple: ~2 V pk-pk at 100 Hz

> **Without the post-processor:** v(r1) would read ~−98 V — all four diodes are reversed in KiCad's export, so the bridge produces a negative output. The waveform _looks_ correct (same ripple, same magnitude) but has the wrong sign. Users debugging this in KiCad's built-in simulator would see inverted results and not know why.


### Example 3: BJT Pin Fix Verification

Verify that the BJT pin reordering fix is working — and see what happens without it.

**Start here:** Open `docs/kicad/examples/bjt_amplifier.kicad_sch` in KiCad Eeschema.

**Circuit:**
- V1: 1 kHz, 50 mV sinusoidal input
- Q1, Q2: 2N3904 NPN BJTs in common-emitter configuration
- Two-stage amplification with capacitive coupling
- 12 V DC supply

**Key fix:** BJT pin ordering — KiCad's 2N3904 symbol (TO-92 package) has pins E-B-C, but SPICE expects C-B-E.

#### Step 1: Run and Verify the Simulation

1. In pqwave: connect and simulate `bjt_amplifier.kicad_sch`.
2. The chat panel confirms BJT pin fixes:
```
[kicad] Fixing Q1 (2N3904): reordered pins to stage1 Net-_Q1-B_ Net-_Q1-E_ (was Net-_Q1-E_ Net-_Q1-B_ stage1)
[kicad] Fixing Q2 (2N3904): reordered pins to Net-_Q2-C_ Net-_Q2-B_ Net-_Q2-E_ (was Net-_Q2-E_ Net-_Q2-B_ Net-_Q2-C_)
[kicad] Simulation complete: 13 signals loaded
```
3. Plot: double-click **v(in)**, **v(stage1)**, **v(out)**.

**Or via API:**
```python
api.kicad_connect("docs/kicad/examples/bjt_amplifier.kicad_sch")
api.kicad_simulate()
api.select_panel(1)
api.add_trace("v(in)")
api.add_trace("v(stage1)")
api.add_trace("v(out)")
```

**Expected output:**
- v(in): 50 mV amplitude, 1 kHz sine
- v(stage1): inverted, ~111 mV amplitude (gain ~2.2x, 6.9 dB from Q1)
- v(out): ~12 V amplitude, clipped to supply rail (total gain ~240x, 47.6 dB)

> **What's happening:** Stage 1 provides modest voltage gain (~2.2x) with Rc=5k and Re=1k. Stage 2 amplifies further but the output hits the 12 V supply rail, causing clipping. v(out) is effectively a square wave.

#### Step 2: Debug with Cursors

1. v(out) is clipping at the 12 V supply rail — the amplifier is saturating.
2. Place **cursor A** at the clipped peak of v(out).
3. Place **cursor B** on v(stage1) to check the intermediate stage.
4. Use the **Measure** functions to quantify the gain at each stage.

#### Step 3: Verify the BJT Pin Fix

1. Temporarily disable the BJT pin fix to see what happens without it:
```python
api.kicad_config("fix_bjt_pins", False)
api.kicad_simulate()
```
2. The output waveform collapses — wrong pin order swaps collector and emitter, destroying the amplifier's gain.
3. Re-enable:
```python
api.kicad_config("fix_bjt_pins", True)
```

> **Real-world impact:** Every BJT in every KiCad schematic has this issue unless the user manually set Alternate Node Sequence in the SPICE Model dialog. A two-transistor amplifier is simple — imagine a chip with 50 BJTs.

---

### Standalone Scripting Example

A complete Python script that integrates KiCad schematic simulation with pqwave analysis:

```python
import pqwave.session as session

api = session.SessionAPI()

# Connect to a schematic and run simulation
api.kicad_connect("/home/user/projects/amplifier/amplifier.kicad_sch")
result = api.kicad_simulate()

print(f"Simulation complete, raw file: {result['raw_file']}")
print(f"Fixes applied: {len(result.get('fix_info', []))}")
for info in result.get("fix_info", []):
    print(f"  {info}")

# Plot key signals
api.select_panel(1)
api.add_trace("v(out)")
api.add_trace("v(in)")

# Measure gain
gain = api.eval_expr("max(v(out)) / max(v(in))", panel=1)
print(f"Voltage gain: {gain:.2f} ({20 * gain.log10():.1f} dB)")

# Back-annotate DC operating point values (requires IPC API)
api.kicad_annotate_dc()

# Edit schematic in KiCad, re-run simulation when ready
api.kicad_simulate()
```

**Expected output:**
```
Simulation loaded: 12 signals
  fix_diode: D1 — swapped pins (K-A → A-K)
  fix_bjt: Q1 (2N3904) — reordered E-B-C → C-B-E
  fix_bjt: Q2 (2N3904) — reordered E-B-C → C-B-E
  fix_slashes: stripped '/' from 5 node names
Voltage gain: 239.80 (47.6 dB)
```

---

## Troubleshooting

### Simulation produces inverted or zero output

The post-processor may have misidentified a device. Run `kicad_fix_info(netlist)` to see all applied fixes. Temporarily disable individual fixes to isolate:

```python
api.kicad_config("fix_diode_pins", False)
api.kicad_config("fix_bjt_pins", False)
```

### Annotation skipped — IPC API not available

1. Verify KiCad 10.99+ is running with the KiCad API enabled: Preferences → Plugins → Enable KiCad API. Restart KiCad.
2. Verify `kicad-python` is installed: `python -c "import kipy; print('kicad-python OK')"`.
3. If you see `cannot import name 'SchematicText'`, your kicad-python is too old (0.7.1). Upgrade from Git or build from source.
4. Check the KiCad control bar — it shows "IPC ✓" when the API is available.

### "kicad-cli not found"

KiCad's CLI tools ship with the main package. On Linux:

```bash
# Typically at:
export PATH="/usr/lib/kicad/bin:$PATH"
# Or via package manager:
which kicad-cli
```

On Windows, add `C:\Program Files\KiCad\bin` to PATH.

### Behavioral sources (B-sources) produce flat lines or zero

This is almost always the node slash issue. Check that `fix_slashes` is enabled:

```python
api.kicad_config("fix_slashes", True)
```

The fix strips `/` prefixes from all node names. Without it, `V={V(d1)}` references a nonexistent node while the actual node is `/d1`.

### Schematic labels have slashes in them

Use **global labels** instead of local labels in KiCad. Global labels have no sheet path prefix and export cleanly. If you must use local labels, the slash-stripping fix handles the exported netlist.
