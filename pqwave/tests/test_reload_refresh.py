import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.ui.trace_manager import TraceManager
from pqwave.ui.plot_widget import PlotWidget
from pqwave.tests.raw_fixtures import write_binary_raw


def _tm(qapp, tmp_path):
    """Two datasets, s1#0.0 and s1#0.1, split from one nested plot."""
    state = ApplicationState()
    state.register_panel("p")
    state.active_panel_id = "p"
    pw = PlotWidget()
    legend = pg.LegendItem()
    legend.setParentItem(pw.plotItem.vb)
    tm = TraceManager(pw, legend, state, panel_id="p")
    path = tmp_path / "multi.raw"
    rows = [[float(k * 10), -0.1 * k * 10 * vg, vg]
            for vg in (4.5, 6.5) for k in range(3)]
    write_binary_raw(path, [{
        "title": "nested",
        "plotname": "DC transfer characteristic",
        "variables": [
            ("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")
        ],
        "rows": rows,
    }])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0))
    state.add_dataset(Dataset(rf, 1))
    return state, tm


def test_refresh_updates_trace_data_after_upsert(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)  # two datasets, s1#0.0 and s1#0.1
    t = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    new_y = np.full(3, -99.0)
    state.datasets[0]._data[:, 1] = new_y  # mutate the dataset in place
    tm.refresh_traces_for_keys({"s1#0.0"})
    np.testing.assert_allclose(t.y_data, new_y)


def test_refresh_drops_a_trace_whose_dataset_is_gone(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    state.datasets.pop(0)
    tm.refresh_traces_for_keys({"s1#0.0"})
    assert tm.state_traces == []
