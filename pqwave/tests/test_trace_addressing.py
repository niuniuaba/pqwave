import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.models.trace import Trace
from pqwave.ui.trace_manager import TraceManager
from pqwave.ui.plot_widget import PlotWidget
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


# Reuse _tm(...) from test_trace_manager_dataset.py (copy the helper).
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


def test_legend_uses_short_label_when_series_differ(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm._legend_qualifier(t1, [t1, t2]) == " · v(g) = 4.5 V"
    assert tm._legend_qualifier(t2, [t1, t2]) == " · v(g) = 6.5 V"


def test_legend_falls_back_to_source_when_series_collide(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    state.datasets[1].series_label = state.datasets[0].series_label
    state.datasets[1].label = "multi.raw · v(g) = 4.5 V (2)"
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm._legend_qualifier(t1, [t1, t2]) == " · multi.raw · v(g) = 4.5 V"
    assert tm._legend_qualifier(t2, [t1, t2]) == " · multi.raw · v(g) = 4.5 V (2)"


def test_change_x_reads_each_trace_dataset(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    t1 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    t2 = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    tm.update_x_variable("i(vd)")
    np.testing.assert_allclose(t1.x_data, state.datasets[0].get_variable_data("i(vd)"))
    np.testing.assert_allclose(t2.x_data, state.datasets[1].get_variable_data("i(vd)"))


def test_remove_by_key_removes_exactly_one(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    assert tm.remove_trace_by_variable_name("i(vd)", dataset_key="s1#1.0")
    assert [t.dataset_key for t in tm.state_traces] == ["s1#0.0"]


def test_cursor_update_keeps_dataset_qualifier(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[1])
    tm.update_legend_cursor_values(0.0, None)
    labels = [
        tm.legend.getLabel(plot_item).text
        for _var, plot_item, _y_axis in tm.traces
    ]
    assert "v(g) = 4.5 V" in labels[0]
    assert "v(g) = 6.5 V" in labels[1]

