"""Unit tests for KiCad back-annotation (create / update-in-place / delete).

Hermetic: a fake ``KiCadIpc`` dispatches on command type, returns real
protobuf responses and records every request. No KiCad process or socket is
involved.
"""

import pytest

pytest.importorskip("kipy")

import kipy.errors  # noqa: E402
from google.protobuf.any_pb2 import Any  # noqa: E402

from kipy.proto.common.commands import editor_commands_pb2 as ec  # noqa: E402
from kipy.proto.common.types import base_types_pb2 as bt  # noqa: E402
from kipy.proto.schematic import schematic_types_pb2 as st  # noqa: E402

from pqwave.bridge.kicad.bridge import KiCadBridge  # noqa: E402

TEXT_SIZE_NM = 1_270_000
TEXT_STROKE_NM = 127_000
LABEL_OFFSET_NM = 2_540_000


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


def pack(message):
    any_item = Any()
    any_item.Pack(message)
    return any_item


def make_text(kiid: str, x: int, y: int, text: str = "") -> st.SchematicText:
    sch_text = st.SchematicText()
    if kiid:
        sch_text.id.value = kiid
    sch_text.text.text = text
    sch_text.text.position.x_nm = x
    sch_text.text.position.y_nm = y
    return sch_text


class FakeIpc:
    """Records requests and replies with real protobuf messages."""

    def __init__(self):
        self.connected = True
        self.last_error = None
        self.document = bt.DocumentSpecifier()
        self.schematic = None
        self.labels: dict[str, tuple[int, int]] = {}  # lower net → label position
        self.positions: dict[str, tuple[int, int]] = {}  # KIID → current text pos
        self.raise_on = None  # command class that triggers ``error``
        self.error = RuntimeError("boom")
        self.requests = []
        self.close_calls = 0
        self._next_id = 0

    def close(self):
        self.close_calls += 1
        self.connected = False

    def send(self, command, response_type):
        self.requests.append(command)
        if self.raise_on is not None and isinstance(command, self.raise_on):
            raise self.error

        if isinstance(command, ec.GetItems):
            response = ec.GetItemsResponse()
            for lower, (x, y) in self.labels.items():
                label = st.GlobalLabel()
                label.text.text = lower
                label.position.x_nm = x
                label.position.y_nm = y
                response.items.append(pack(label))
            return response

        if isinstance(command, ec.GetItemsById):
            response = ec.GetItemsResponse()
            for kiid in command.items:
                pos = self.positions.get(kiid.value)
                if pos is not None:
                    response.items.append(pack(make_text(kiid.value, *pos)))
            return response

        if isinstance(command, ec.CreateItems):
            response = ec.CreateItemsResponse()
            for _ in command.items:
                self._next_id += 1
                created = st.SchematicText()
                created.id.value = f"new-{self._next_id}"
                result = response.created_items.add()
                result.status.code = ec.ISC_OK
                result.item.Pack(created)
            return response

        if isinstance(command, ec.UpdateItems):
            return ec.UpdateItemsResponse()

        if isinstance(command, ec.DeleteItems):
            return ec.DeleteItemsResponse()

        raise AssertionError(f"unexpected command {type(command).__name__}")


def requests_of(ipc: FakeIpc, command_type):
    return [request for request in ipc.requests if isinstance(request, command_type)]


def only_request(ipc: FakeIpc, command_type):
    matches = requests_of(ipc, command_type)
    assert len(matches) == 1, f"expected one {command_type.__name__}, got {len(matches)}"
    return matches[0]


def unpack_text(any_item) -> st.SchematicText:
    text = st.SchematicText()
    assert any_item.Unpack(text), "request item is not a SchematicText"
    return text


def make_bridge(ipc: FakeIpc) -> KiCadBridge:
    return KiCadBridge(ipc=ipc)


# ---------------------------------------------------------------------------
# annotate_dc lifecycle
# ---------------------------------------------------------------------------


def test_new_net_creates_text_at_label_position():
    ipc = FakeIpc()
    ipc.labels["ac_p"] = (100_000_000, 200_000_000)
    bridge = make_bridge(ipc)

    assert bridge.annotate_dc({"ac_p": 1.5}) is True

    create = only_request(ipc, ec.CreateItems)
    text = unpack_text(create.items[0])
    assert (text.text.position.x_nm, text.text.position.y_nm) == (
        100_000_000,
        200_000_000 - LABEL_OFFSET_NM,
    )
    assert text.text.text == "1.5V"
    assert text.text.attributes.size.x_nm == TEXT_SIZE_NM
    assert text.text.attributes.size.y_nm == TEXT_SIZE_NM
    assert text.text.attributes.stroke_width.value_nm == TEXT_STROKE_NM
    assert text.exclude_from_sim is True
    assert bridge._dc_ids == {"ac_p": "new-1"}


def test_existing_net_updates_in_place_at_current_position():
    ipc = FakeIpc()
    ipc.positions["kiid-1"] = (50, 60)
    bridge = make_bridge(ipc)
    bridge._dc_ids = {"ac_p": "kiid-1"}

    assert bridge.annotate_dc({"ac_p": 2.5}) is True

    assert requests_of(ipc, ec.CreateItems) == []
    update = only_request(ipc, ec.UpdateItems)
    text = unpack_text(update.items[0])
    assert text.id.value == "kiid-1"
    assert (text.text.position.x_nm, text.text.position.y_nm) == (50, 60)
    assert text.text.text == "2.5V"
    assert bridge._dc_ids == {"ac_p": "kiid-1"}


def test_user_deleted_item_is_recreated():
    ipc = FakeIpc()
    ipc.labels["ac_p"] = (100_000_000, 200_000_000)
    # No entry in ipc.positions → GetItemsById returns nothing.
    bridge = make_bridge(ipc)
    bridge._dc_ids = {"ac_p": "gone-1"}

    assert bridge.annotate_dc({"ac_p": 3.3}) is True

    assert requests_of(ipc, ec.UpdateItems) == []
    create = only_request(ipc, ec.CreateItems)
    text = unpack_text(create.items[0])
    assert (text.text.position.x_nm, text.text.position.y_nm) == (
        100_000_000,
        200_000_000 - LABEL_OFFSET_NM,
    )
    assert bridge._dc_ids == {"ac_p": "new-1"}


def test_disappeared_net_is_deleted():
    ipc = FakeIpc()
    ipc.labels["ac_p"] = (0, 0)
    bridge = make_bridge(ipc)
    bridge._dc_ids = {"ac_n": "kiid-9"}

    assert bridge.annotate_dc({"ac_p": 1.0}) is True

    delete = only_request(ipc, ec.DeleteItems)
    assert [kiid.value for kiid in delete.item_ids] == ["kiid-9"]
    assert "ac_n" not in bridge._dc_ids
    assert bridge._dc_ids == {"ac_p": "new-1"}


def test_failed_send_returns_false_and_keeps_ids():
    ipc = FakeIpc()
    ipc.positions["kiid-1"] = (1, 2)
    ipc.raise_on = ec.UpdateItems
    bridge = make_bridge(ipc)
    bridge._dc_ids = {"ac_p": "kiid-1"}

    assert bridge.annotate_dc({"ac_p": 1.0}) is False

    assert bridge._dc_ids == {"ac_p": "kiid-1"}
    assert ipc.close_calls == 0
    assert bridge._last_ipc_error


def test_connection_error_closes_ipc_and_keeps_ids():
    ipc = FakeIpc()
    ipc.positions["kiid-1"] = (1, 2)
    ipc.raise_on = ec.UpdateItems
    ipc.error = kipy.errors.ConnectionError("socket closed")
    bridge = make_bridge(ipc)
    bridge._dc_ids = {"ac_p": "kiid-1"}

    assert bridge.annotate_dc({"ac_p": 1.0}) is False

    assert bridge._dc_ids == {"ac_p": "kiid-1"}
    assert ipc.close_calls == 1


# ---------------------------------------------------------------------------
# cursor lifecycle
# ---------------------------------------------------------------------------


def test_cursor_update_reads_current_position():
    ipc = FakeIpc()
    ipc.positions["kiid-c"] = (70, 80)
    bridge = make_bridge(ipc)
    bridge._cursor_ids = {"ac_p": ("kiid-c", 1, 2)}

    assert bridge.annotate_cursor_values({"ac_p": 4.0}) is True

    update = only_request(ipc, ec.UpdateItems)
    text = unpack_text(update.items[0])
    assert (text.text.position.x_nm, text.text.position.y_nm) == (70, 80)
    assert bridge._cursor_ids == {"ac_p": ("kiid-c", 70, 80)}


def test_clear_cursor_without_forget_keeps_positions():
    ipc = FakeIpc()
    bridge = make_bridge(ipc)
    bridge._cursor_ids = {"ac_p": ("kiid-1", 10, 20)}

    assert bridge.clear_cursor_annotations() is True

    delete = only_request(ipc, ec.DeleteItems)
    assert [kiid.value for kiid in delete.item_ids] == ["kiid-1"]
    assert bridge._cursor_ids == {"ac_p": (None, 10, 20)}


def test_clear_cursor_with_forget_drops_ids():
    ipc = FakeIpc()
    bridge = make_bridge(ipc)
    bridge._cursor_ids = {"ac_p": ("kiid-1", 10, 20)}

    assert bridge.clear_cursor_annotations(forget_positions=True) is True

    assert bridge._cursor_ids == {}
