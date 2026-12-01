"""Cross-probe commands for KiCad 10.99.

KiCad's ``HighlightNets`` and ``SyncSelection`` handlers answer ``CPS_OK`` even
when the target does not exist (an unknown net silently clears the highlight),
so the bridge resolves every target itself before sending and treats its own
lookup as the source of truth for success.

This module only relies on ``KiCadIpc`` and the re-exported
``cross_probe_pb2``; it never imports ``kipy``.
"""

from __future__ import annotations

from typing import Any, cast

from pqwave.bridge.kicad.ipc import KiCadIpc, cross_probe_pb2 as cp


class KiCadProbe:
    """Net/part/pin cross-probe and clearing over an attached schematic.

    Every public method returns ``bool`` (except the resolvers) and never
    raises; failures are recorded in :attr:`last_error`.
    """

    def __init__(self, ipc: KiCadIpc):
        self._ipc = ipc
        self.last_error: str | None = None

    # ---- resolvers -------------------------------------------------------

    def resolve_net(self, name: str) -> str | None:
        """Return the canonical net name for ``name``, or None.

        Matching is case-insensitive: an exact match wins, otherwise a net
        whose name starts with ``name`` matches only if the next character is
        non-alphanumeric (``AC_P`` matches ``AC_P/VDD`` but not ``AC_PX``).
        """
        self.last_error = None
        schematic = self._ipc.schematic
        if schematic is None:
            self.last_error = "KiCad IPC is not connected to a schematic"
            return None

        try:
            nets = schematic.get_netlist()
        except Exception as exc:
            self.last_error = f"could not read the schematic netlist: {exc}"
            return None

        target = name.strip().lower()
        if not target:
            return None

        prefix_match: str | None = None
        for net in nets:
            net_name = net.name
            lowered = net_name.lower()
            if lowered == target:
                return net_name
            if prefix_match is None and lowered.startswith(target):
                boundary = len(target)
                if len(lowered) > boundary and not lowered[boundary].isalnum():
                    prefix_match = net_name
        return prefix_match

    def find_symbol(self, ref: str) -> object | None:
        """Return the symbol instance whose reference is ``ref``, or None.

        Exact reference match first, then a case-insensitive pass.
        """
        self.last_error = None
        schematic = self._ipc.schematic
        if schematic is None:
            self.last_error = "KiCad IPC is not connected to a schematic"
            return None

        try:
            symbols = schematic.get_symbols()
        except Exception as exc:
            self.last_error = f"could not read the schematic symbols: {exc}"
            return None

        for symbol in symbols:
            if symbol.reference == ref:
                return symbol
        lowered = ref.lower()
        for symbol in symbols:
            if symbol.reference.lower() == lowered:
                return symbol
        return None

    def resolve_pin_number(self, symbol: Any, pin: str) -> str | None:
        """Map a pin name or number to its number, or None.

        ``pin.name`` is matched first, then ``pin.number``. This method is
        read-only and never raises: a symbol without a usable ``definition``
        or ``pins`` resolves to None.
        """
        try:
            pins = symbol.definition.pins
            for candidate in pins:
                if candidate.name == pin:
                    return candidate.number
            for candidate in pins:
                if candidate.number == pin:
                    return candidate.number
        except (AttributeError, TypeError):
            return None
        return None

    # ---- commands --------------------------------------------------------

    def probe_net(self, name: str) -> bool:
        """Highlight the net called ``name`` in Eeschema."""
        self.last_error = None
        canonical = self.resolve_net(name)
        if canonical is None:
            if self.last_error is None:
                self.last_error = f"no net named '{name}' in the open schematic"
            return False

        try:
            response = self._ipc.send(
                cp.HighlightNets(net_name=[canonical]), cp.HighlightNetsResponse
            )
        except Exception as exc:
            self.last_error = f"highlighting net '{canonical}' failed: {exc}"
            return False
        return self._check_highlight(response, canonical)

    def probe_part(self, ref: str, pin: str | None = None) -> bool:
        """Select a symbol, or one of its pins, in Eeschema."""
        self.last_error = None
        # kipy's SchematicSymbolInstance cannot be imported here; its shape is
        # fixed by the protocol (``reference`` and ``definition.pins``).
        symbol = cast(Any, self.find_symbol(ref))
        if symbol is None:
            if self.last_error is None:
                self.last_error = (
                    f"no symbol with reference '{ref}' in the open schematic"
                )
            return False

        canonical_ref = symbol.reference
        if pin is None:
            spec = cp.SelectionSpec(
                footprint=cp.FootprintSelectionSpec(reference=canonical_ref)
            )
            mode = cp.SSM_ITEMS_ONLY
        else:
            number = self.resolve_pin_number(symbol, pin)
            if number is None:
                self.last_error = (
                    f"symbol '{canonical_ref}' has no pin named or numbered '{pin}'"
                )
                return False
            spec = cp.SelectionSpec(
                pad=cp.PadSelectionSpec(reference=canonical_ref, number=number)
            )
            mode = cp.SSM_ITEMS_AND_NETS

        command = cp.SyncSelection(context=cp.SSC_EXPLICIT, mode=mode, items=[spec])
        try:
            response = self._ipc.send(command, cp.SyncSelectionResponse)
        except Exception as exc:
            self.last_error = f"selecting '{canonical_ref}' failed: {exc}"
            return False

        status = getattr(response, "status", None)
        if status == cp.CPS_OK:
            return True
        self.last_error = (
            f"KiCad rejected the selection of '{canonical_ref}' (status {status})"
        )
        return False

    def clear(self) -> bool:
        """Clear Eeschema's selection and net highlight.

        The live test in Task 8 confirms an empty ``HighlightNets`` clears the
        highlight; if it does not, switch that command to ``net_name=[""]``
        here and keep this comment.
        """
        self.last_error = None
        try:
            selection = self._ipc.send(cp.SyncSelection(), cp.SyncSelectionResponse)
            highlight = self._ipc.send(cp.HighlightNets(), cp.HighlightNetsResponse)
        except Exception as exc:
            self.last_error = f"clearing the KiCad selection failed: {exc}"
            return False

        if selection.status == cp.CPS_OK and highlight.status == cp.CPS_OK:
            return True
        self.last_error = (
            "KiCad did not clear the selection and highlight "
            f"(selection {selection.status}, highlight {highlight.status})"
        )
        return False

    # ---- helpers ---------------------------------------------------------

    def _check_highlight(self, response: Any, canonical: str) -> bool:
        status = getattr(response, "status", None)
        if status == cp.CPS_OK:
            return True
        if status == cp.CPS_DISABLED:
            self.last_error = (
                "KiCad reports cross-probe highlighting is disabled; enable "
                "automatic net highlighting in Eeschema"
            )
            return False
        self.last_error = (
            f"KiCad rejected highlighting net '{canonical}' (status {status})"
        )
        return False
