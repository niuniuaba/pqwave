import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.ui.trace_manager import TraceManager
from pqwave.ui.plot_widget import PlotWidget
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


def _tm(qapp, tmp_path):
    state = ApplicationState()
    state.register_panel("p"); state.active_panel_id = "p"
    pw = PlotWidget(); legend = pg.LegendItem()
    legend.setParentItem(pw.plotItem.vb)
    tm = TraceManager(pw, legend, state, panel_id="p")
    path = tmp_path / "multi.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5)])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0)); state.add_dataset(Dataset(rf, 1))
    return state, tm


def test_same_expression_coexists_once_per_dataset(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert t1 is not None and t2 is not None
    assert t1.dataset_key == "s1#0.0" and t2.dataset_key == "s1#1.0"
    assert len(tm.state_traces) == 2


def test_duplicate_within_one_dataset_is_refused(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is not None
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is None
    assert len(tm.state_traces) == 1
