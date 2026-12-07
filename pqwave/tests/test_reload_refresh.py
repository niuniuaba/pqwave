import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.ui.trace_manager import TraceManager
from pqwave.ui.plot_widget import PlotWidget
from pqwave.tests.raw_fixtures import write_binary_raw


def _write_nested_raw(path, scale=1.0, source_id="s1"):
    """One nested plot with two series; keys are <source_id>#0.0 and #0.1."""
    rows = [[float(k * 10), scale * -0.1 * k * 10 * vg, vg]
            for vg in (4.5, 6.5) for k in range(3)]
    write_binary_raw(path, [{
        "title": "nested",
        "plotname": "DC transfer characteristic",
        "variables": [
            ("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")
        ],
        "rows": rows,
    }])
    return RawFile(str(path), source_id=source_id)


def _tm(qapp, tmp_path):
    """Two datasets, s1#0.0 and s1#0.1, split from one nested plot."""
    state = ApplicationState()
    state.register_panel("p")
    state.active_panel_id = "p"
    pw = PlotWidget()
    legend = pg.LegendItem()
    legend.setParentItem(pw.plotItem.vb)
    tm = TraceManager(pw, legend, state, panel_id="p")
    rf = _write_nested_raw(tmp_path / "multi.raw")
    state.add_dataset(Dataset(rf, 0))
    state.add_dataset(Dataset(rf, 1))
    return state, tm


def test_refresh_updates_trace_data_after_upsert(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)  # two datasets, s1#0.0 and s1#0.1
    t = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    old_y = state.datasets[0]._data[:, 1]  # view into the pre-upsert matrix
    old_values = old_y.copy()
    np.testing.assert_allclose(t.y_data, old_values)  # stale before refresh

    # Reload the same source under the same keys with different Y values.
    new_rf = _write_nested_raw(tmp_path / "reloaded.raw", scale=2.0)
    new_ds = Dataset(new_rf, 0)
    assert state.add_dataset(new_ds) == 0  # upsert replaces s1#0.0 in place
    assert len(state.datasets) == 2

    tm.refresh_traces_for_keys({"s1#0.0"})

    np.testing.assert_allclose(t.y_data, new_ds.get_variable_data("i(vd)"))
    assert not np.allclose(t.y_data, old_values)
    assert not np.shares_memory(t.y_data, old_y)


class _ComplexRawFile(RawFile):
    """RawFile stand-in backed by an in-memory complex matrix (no file I/O).

    Mirrors what the parser produces for an AC plot: every column, including
    the frequency sweep, is complex, and ``_is_ac_or_complex`` is set.
    """

    def __init__(self, data, variables, source_id="ac1"):
        self.filename = ""
        self.source_id = source_id
        self.datasets = [{
            "title": "AC analysis",
            "date": "",
            "plotname": "AC Analysis",
            "flags": "complex",
            "variables": variables,
            "data": data,
            "_is_ac_or_complex": True,
            "key": f"{source_id}#0.0",
        }]
        self.raw_data = None
        self.detected_format = None
        self._tmp_file = None
        self._mmap_paths = []
        self._name_map = {}
        self._data_cache = {}
        self._step_count = 0
        self._step_param_names = []
        self._step_param_values = {}


def test_refresh_strips_zero_imaginary_x_for_log_axis(qapp):
    """A refreshed AC X column must not stay complex under a Bode X-log axis."""
    state = ApplicationState()
    state.register_panel("p")
    state.active_panel_id = "p"
    pw = PlotWidget()
    legend = pg.LegendItem()
    legend.setParentItem(pw.plotItem.vb)
    tm = TraceManager(pw, legend, state, panel_id="p")

    freq = np.linspace(1.0, 1000.0, 5)
    x = freq.astype(np.complex128)          # imaginary part is zero
    y = 1.0 / (1.0 + 1j * freq)             # complex response
    rf = _ComplexRawFile(
        np.column_stack([x, y]),
        [
            {"index": 0, "name": "v-sweep", "type": "frequency"},
            {"index": 1, "name": "i(vd)", "type": "current"},
        ],
    )
    state.add_dataset(Dataset(rf, 0))

    tm.set_log_modes(True, False, False)    # Bode frequency axis (X log)
    t = tm.add_trace("abs(i(vd))", "v-sweep", dataset=state.datasets[0])
    assert t is not None
    assert tm.x_log is True

    tm.refresh_traces_for_keys({"ac1#0.0"})  # must not raise TypeError

    assert not np.iscomplexobj(t.x_data)
    np.testing.assert_allclose(
        t.x_data, np.real(state.datasets[0].get_variable_data("v-sweep"))
    )


def test_refresh_drops_a_trace_whose_dataset_is_gone(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    state.datasets.pop(0)
    tm.refresh_traces_for_keys({"s1#0.0"})
    assert tm.state_traces == []
