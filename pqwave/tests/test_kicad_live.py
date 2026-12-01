"""Live tests against a running Eeschema 10.99 with the bridge example open.

These tests talk to the real KiCad IPC API; they are not hermetic.  They skip
cleanly when

* ``kipy`` is not installed,
* no KiCad API socket with an open schematic is reachable, or
* the open schematic is not ``docs/kicad/examples/bridge.kicad_sch``
  (nets ``AC_N``/``AC_P`` and symbol ``D3`` must be present).

Start Eeschema with the example and run::

    KICAD_CONFIG_HOME=/tmp/pqwave-kicad-test \\
    LD_LIBRARY_PATH=$HOME/Apps/kicad/lib \\
      $HOME/Apps/kicad/bin/eeschema docs/kicad/examples/bridge.kicad_sch
    venv/bin/python -m pytest pqwave/tests/test_kicad_live.py -v

The annotation test creates schematic texts and deletes them again; it never
saves, so the document on disk is not modified.
"""

import pytest

pytest.importorskip("kipy")

from pqwave.bridge.kicad.bridge import KiCadBridge  # noqa: E402
from pqwave.bridge.kicad.ipc import KiCadIpc  # noqa: E402
from pqwave.bridge.kicad.probe import KiCadProbe  # noqa: E402

#: Expected contents of docs/kicad/examples/bridge.kicad_sch.
EXAMPLE_NETS = ("AC_N", "AC_P")
EXAMPLE_SYMBOL = "D3"


def _connect_or_skip() -> KiCadIpc:
    """Connect to Eeschema or skip with the reason the connection failed."""
    ipc = KiCadIpc()
    if not ipc.connect():
        pytest.skip(
            "no KiCad 10.99 API with an open schematic: "
            f"{ipc.last_error or 'unknown reason'}"
        )
    return ipc


def _missing_example_content(ipc: KiCadIpc) -> list[str]:
    """Return the example nets/symbols absent from the attached schematic."""
    schematic = ipc.schematic
    if schematic is None:
        return ["an attached schematic"]
    try:
        net_names = {net.name.upper() for net in schematic.get_netlist()}
        references = {symbol.reference.upper() for symbol in schematic.get_symbols()}
    except Exception as exc:  # transport or protocol failure
        return [f"a readable schematic ({exc})"]

    missing = [net for net in EXAMPLE_NETS if net.upper() not in net_names]
    if EXAMPLE_SYMBOL.upper() not in references:
        missing.append(EXAMPLE_SYMBOL)
    return missing


@pytest.fixture(scope="module")
def ipc():
    """One connection to Eeschema, skipped unless the bridge example is open."""
    client = _connect_or_skip()
    missing = _missing_example_content(client)
    if missing:
        client.close()
        pytest.skip(
            "the open schematic is not docs/kicad/examples/bridge.kicad_sch "
            f"(missing {', '.join(missing)})"
        )
    yield client
    client.close()


def test_live_version_and_netlist(ipc):
    version = ipc.version
    assert version is not None
    assert version.startswith("10.99"), f"expected KiCad 10.99, got {version}"

    schematic = ipc.schematic
    assert schematic is not None
    nets = schematic.get_netlist()
    assert nets, "the open schematic has no nets"


def test_live_probe_net(ipc):
    probe = KiCadProbe(ipc)
    net_names = [net.name for net in ipc.schematic.get_netlist()]
    # Prefer a signal net; "0" is ground and may be unnamed in Eeschema.
    candidate = next(
        (name for name in net_names if name.upper() in EXAMPLE_NETS),
        next((name for name in net_names if name.strip() not in ("", "0")), None),
    )
    assert candidate, f"no usable net in {net_names!r}"

    assert probe.probe_net(candidate) is True, probe.last_error


def test_live_probe_part_and_clear(ipc):
    probe = KiCadProbe(ipc)
    symbols = list(ipc.schematic.get_symbols())
    assert symbols, "the open schematic has no symbols"

    # The first symbol may be a power symbol without pins; the pin probe needs
    # a symbol that has at least one pin.
    symbol = next(
        (item for item in symbols if item.definition.pins), symbols[0]
    )
    reference = symbol.reference
    assert reference
    assert probe.probe_part(reference) is True, probe.last_error

    pins = symbol.definition.pins
    if pins:
        pin = pins[0]
        pin_name = pin.name or pin.number
        assert probe.probe_part(reference, pin_name) is True, probe.last_error

    assert probe.clear() is True, probe.last_error


def test_live_unknown_targets_return_false(ipc):
    probe = KiCadProbe(ipc)

    assert probe.probe_net("NO_SUCH_NET") is False
    assert probe.probe_part("NO_SUCH_REF") is False


def test_live_dc_annotate_and_clear(ipc):
    probe = KiCadProbe(ipc)
    net = probe.resolve_net("AC_N")
    assert net is not None, probe.last_error

    # Attach a bridge to the existing connection: connect() would close it.
    bridge = KiCadBridge(ipc=ipc)
    annotated = bridge.annotate_dc({net: 1.0})
    try:
        assert annotated is True, getattr(bridge, "_last_ipc_error", None)
    finally:
        cleared = bridge.clear_dc_annotations()
    assert cleared is True, getattr(bridge, "_last_ipc_error", None)
