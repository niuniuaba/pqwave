import numpy as np
import pyqtgraph as pg
from pqwave.models.state import ApplicationState
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.models.trace import AxisAssignment
from pqwave.models.vcdfile import VcdFile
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


def test_keyed_trace_with_missing_dataset_does_not_borrow_raw_file_x(qapp, tmp_path):
    """A keyed trace must not read X from whichever file is currently open."""
    state, tm = _tm(qapp, tmp_path)
    trace = tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0])
    assert trace is not None
    original_x = trace.x_data.copy()

    # Opening another file replaces the legacy raw_file, and the trace's
    # dataset key is no longer in the registry.
    foreign = tmp_path / "foreign.raw"
    write_binary_raw(foreign, [dc_plot("F", 99.0)])
    tm.set_raw_file(RawFile(str(foreign), source_id="s2"))
    state.datasets.clear()

    # v(g) exists in the foreign file at a different column and has the same
    # length as the trace, so the old fallback would have adopted it.
    tm.update_x_variable("v(g)")

    assert np.array_equal(trace.x_data, original_x)


def test_duplicate_within_one_dataset_is_refused(qapp, tmp_path):
    state, tm = _tm(qapp, tmp_path)
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is not None
    assert tm.add_trace("i(vd)", "v-sweep", dataset=state.datasets[0]) is None
    assert len(tm.state_traces) == 1


def test_vcd_signal_duplicate_uses_stored_axis(qapp, tmp_path):
    """VCD traces always land on Y1, so the duplicate key must say Y1."""
    state, tm = _tm(qapp, tmp_path)
    tm.set_active_dataset(state.datasets[0])
    vcd_path = tmp_path / "signals.vcd"
    vcd_path.write_text(
        "$date today $end\n"
        "$version test $end\n"
        "$timescale 1ns $end\n"
        "$scope module top $end\n"
        "$var wire 1 ! clk $end\n"
        "$upscope $end\n"
        "$enddefinitions $end\n"
        "#0\n0!\n#5\n1!\n#10\n0!\n"
    )
    tm.set_vcd_file(VcdFile(str(vcd_path)))

    # Requested on Y2, but digital traces are stored on Y1.
    assert tm.add_trace("clk", "v-sweep", AxisAssignment.Y2) is not None
    assert tm.state_traces[0].y_axis == AxisAssignment.Y1

    # Required case: the same signal requested on Y1 is refused.
    assert tm.add_trace("clk", "v-sweep", AxisAssignment.Y1) is None
    # Defect case: re-requesting on the originally requested Y2 must also be
    # refused, because the stored trace is on Y1.
    assert tm.add_trace("clk", "v-sweep", AxisAssignment.Y2) is None
    assert len(tm.state_traces) == 1
