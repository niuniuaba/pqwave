"""Unit tests for :class:`KiCadProbe` — hermetic, with a recording fake IPC.

The fake IPC returns real ``cross_probe_pb2`` responses and records every
``send`` call so tests can assert on the command fields, not just call counts.
"""

import pytest

pytest.importorskip("kipy")

from pqwave.bridge.kicad.ipc import cross_probe_pb2 as cp  # noqa: E402
from pqwave.bridge.kicad.probe import KiCadProbe  # noqa: E402

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeNet:
    def __init__(self, name: str):
        self.name = name


class FakePin:
    def __init__(self, name: str, number: str):
        self.name = name
        self.number = number


class FakeDefinition:
    def __init__(self, pins):
        self.pins = list(pins)


class FakeSymbol:
    def __init__(self, reference: str, pins=()):
        self.reference = reference
        self.definition = FakeDefinition(pins)


class FakeSchematic:
    def __init__(self, nets=(), symbols=()):
        self._nets = [FakeNet(name) for name in nets]
        self._symbols = list(symbols)

    def get_netlist(self):
        return list(self._nets)

    def get_symbols(self):
        return list(self._symbols)


class FakeIpc:
    """Records ``send`` calls and replays a queue of statuses."""

    def __init__(self, schematic=None, statuses=None):
        self.schematic = schematic
        self.sent = []
        self.last_error = None
        self.statuses = list(statuses) if statuses is not None else []
        self.raise_on_send = None

    def send(self, command, response_type):
        self.sent.append((command, response_type))
        if self.raise_on_send is not None:
            raise self.raise_on_send
        response = response_type()
        response.status = self.statuses.pop(0) if self.statuses else cp.CPS_OK
        return response


def build(nets=(), symbols=(), statuses=None):
    ipc = FakeIpc(FakeSchematic(nets, symbols), statuses)
    return KiCadProbe(ipc), ipc


# ---------------------------------------------------------------------------
# Net resolution
# ---------------------------------------------------------------------------


def test_resolve_net_is_case_insensitive_and_uses_word_boundary():
    probe, _ = build(nets=["AC_P", "AC_N", "R10"])

    assert probe.resolve_net("ac_p") == "AC_P"
    assert probe.resolve_net("ac_n") == "AC_N"
    # "r1" is a prefix of "R10", but "0" is alphanumeric: no boundary match.
    assert probe.resolve_net("r1") is None


def test_resolve_net_prefers_exact_match_over_prefix():
    probe, _ = build(nets=["R10", "R1"])

    assert probe.resolve_net("r1") == "R1"


def test_resolve_net_prefix_match_requires_non_alphanumeric_boundary():
    probe, _ = build(nets=["AC_PX", "AC_P/VDD"])

    assert probe.resolve_net("ac_p") == "AC_P/VDD"


def test_probe_net_sends_canonical_name():
    probe, ipc = build(nets=["AC_P", "AC_N"])

    assert probe.probe_net("ac_n") is True

    assert len(ipc.sent) == 1
    command, response_type = ipc.sent[0]
    assert isinstance(command, cp.HighlightNets)
    assert list(command.net_name) == ["AC_N"]
    assert response_type is cp.HighlightNetsResponse


def test_probe_net_unknown_sends_nothing():
    probe, ipc = build(nets=["AC_P"])

    assert probe.probe_net("NOPE") is False
    assert ipc.sent == []
    assert "NOPE" in (probe.last_error or "")


def test_probe_net_disabled_returns_false():
    probe, ipc = build(nets=["AC_P"], statuses=[cp.CPS_DISABLED])

    assert probe.probe_net("AC_P") is False
    assert "auto" in (probe.last_error or "").lower()


def test_probe_net_rejected_status_returns_false():
    probe, ipc = build(nets=["AC_P"], statuses=[cp.CPS_INVALID])

    assert probe.probe_net("AC_P") is False
    assert probe.last_error


# ---------------------------------------------------------------------------
# Part and pin resolution
# ---------------------------------------------------------------------------


def test_probe_part_validates_reference_before_sending():
    probe, ipc = build(symbols=[FakeSymbol("D3", [FakePin("K", "1")])])

    assert probe.probe_part("D9") is False
    assert ipc.sent == []
    assert "D9" in (probe.last_error or "")


def test_probe_part_sends_footprint_selection():
    probe, ipc = build(symbols=[FakeSymbol("D3", [FakePin("K", "1")])])

    assert probe.probe_part("D3") is True

    command, response_type = ipc.sent[0]
    assert isinstance(command, cp.SyncSelection)
    assert command.context == cp.SSC_EXPLICIT
    assert command.mode == cp.SSM_ITEMS_ONLY
    assert len(command.items) == 1
    assert command.items[0].footprint.reference == "D3"
    assert response_type is cp.SyncSelectionResponse


def test_probe_part_resolves_pin_name_to_number():
    probe, ipc = build(
        symbols=[FakeSymbol("D3", [FakePin("K", "1"), FakePin("A", "2")])]
    )

    # Lower-case reference exercises the case-insensitive symbol fallback.
    assert probe.probe_part("d3", "K") is True

    command, _ = ipc.sent[0]
    assert command.mode == cp.SSM_ITEMS_AND_NETS
    assert command.items[0].pad.reference == "D3"
    assert command.items[0].pad.number == "1"


def test_probe_part_accepts_pin_number():
    probe, ipc = build(symbols=[FakeSymbol("D3", [FakePin("K", "1")])])

    assert probe.probe_part("D3", "1") is True

    command, _ = ipc.sent[0]
    assert command.items[0].pad.number == "1"


def test_probe_part_unknown_pin_sends_nothing():
    probe, ipc = build(symbols=[FakeSymbol("D3", [FakePin("K", "1")])])

    assert probe.probe_part("D3", "G") is False
    assert ipc.sent == []
    assert "G" in (probe.last_error or "")


def test_resolve_pin_number_never_raises_without_definition():
    """Symbols without a usable ``definition.pins`` resolve to None."""
    probe, _ = build()

    class NoDefinition:
        reference = "R1"

    class DefinitionWithoutPins:
        definition = object()

    class NonePins:
        class definition:  # noqa: N801 - attribute-less namespace
            pins = None

    assert probe.resolve_pin_number(NoDefinition(), "1") is None
    assert probe.resolve_pin_number(DefinitionWithoutPins(), "1") is None
    assert probe.resolve_pin_number(NonePins(), "1") is None


# ---------------------------------------------------------------------------
# Clear
# ---------------------------------------------------------------------------


def test_clear_sends_empty_selection_and_empty_nets():
    probe, ipc = build()

    assert probe.clear() is True

    assert len(ipc.sent) == 2
    selection, selection_response = ipc.sent[0]
    highlight, highlight_response = ipc.sent[1]
    assert isinstance(selection, cp.SyncSelection)
    assert list(selection.items) == []
    assert selection_response is cp.SyncSelectionResponse
    assert isinstance(highlight, cp.HighlightNets)
    assert list(highlight.net_name) == []
    assert highlight_response is cp.HighlightNetsResponse


def test_clear_returns_false_when_a_response_is_not_ok():
    probe, ipc = build(statuses=[cp.CPS_OK, cp.CPS_INVALID])

    assert probe.clear() is False
    assert probe.last_error


# ---------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------


def test_send_exception_is_caught_and_reported():
    probe, ipc = build(nets=["AC_P"])
    ipc.raise_on_send = RuntimeError("socket gone")

    assert probe.probe_net("AC_P") is False
    assert "socket gone" in (probe.last_error or "")


def test_probe_without_connected_schematic_returns_false():
    ipc = FakeIpc(schematic=None)
    probe = KiCadProbe(ipc)

    assert probe.probe_net("AC_P") is False
    assert ipc.sent == []
    assert probe.last_error
