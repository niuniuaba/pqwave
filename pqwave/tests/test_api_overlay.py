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
    state.add_dataset(Dataset(rf, 0))
    state.add_dataset(Dataset(rf, 1))
    state.register_panel("p")
    state.active_panel_id = "p"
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


def test_set_trace_forwards_dataset_key(tmp_path):
    api, state = _session(tmp_path)
    events = []
    api.set_mutation_callback(
        lambda action, **kwargs: events.append((action, kwargs))
    )

    result = api.set_trace("i(vd)", width=3, dataset="s1#1.0")

    assert events == [
        (
            "set_trace",
            {
                "name": "i(vd)",
                "height": None,
                "width": 3,
                "color": None,
                "alias": None,
                "style": None,
                "dataset": "s1#1.0",
            },
        )
    ]
    assert result["dataset"] == "s1#1.0"


def test_add_overlay_gui_returns_dispatch_acknowledgement(tmp_path):
    api, state = _session(tmp_path)
    events = []
    api.set_mutation_callback(
        lambda action, **kwargs: events.append((action, kwargs))
    )

    result = api.add_overlay("i(vd)", datasets="all", x="v-sweep")

    assert result["status"] == "dispatched"
    assert result["requested"] == ["s1#0.0", "s1#1.0"]
    assert "added" not in result
    assert "skipped" not in result
    assert events == [
        (
            "add_overlay",
            {
                "expr": "i(vd)",
                "datasets": ["s1#0.0", "s1#1.0"],
                "x": "v-sweep",
                "axis": "Y1",
            },
        )
    ]
    # GUI mode must not create traces itself; the slot owns that.
    assert state.traces == []
