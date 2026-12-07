"""Series splitting for nested DC sweeps and dataset label derivation."""

import numpy as np
from pqwave.models.series_split import split_plot_into_series

VARS = [
    {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
    {"index": 1, "name": "i(vd)", "type": "current"},
    {"index": 2, "name": "v(g)", "type": "voltage"},
]
VARS4 = [
    {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
    {"index": 1, "name": "i(vd)", "type": "current"},
    {"index": 2, "name": "v(d)", "type": "voltage"},
    {"index": 3, "name": "v(g)", "type": "voltage"},
]


def test_single_dc_plot_gets_one_slice_with_parameter_label():
    data = np.array([[0.0, 0.0, 4.5], [10.0, -1.0, 4.5], [20.0, -2.0, 4.5]])
    slices = split_plot_into_series("DC transfer characteristic", VARS, data)
    assert len(slices) == 1
    assert (slices[0].start, slices[0].stop) == (0, 3)
    assert slices[0].label == "v(g) = 4.5 V"


def test_nested_sweep_splits_at_axis_resets():
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (0.0, 10.0, 20.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 3), (3, 6)]
    assert [s.label for s in slices] == ["v(g) = 4.5 V", "v(g) = 6.5 V"]


def test_reversed_nest_labels_by_the_second_sweep():
    rows = [[vg, -0.1 * vd, vd, vg] for vd in (0.0, 10.0) for vg in (4.5, 6.5)]
    slices = split_plot_into_series("DC transfer characteristic", VARS4, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 2), (2, 4)]
    assert [s.label for s in slices] == ["v(d) = 0 V", "v(d) = 10 V"]


def test_descending_sweep_splits_too():
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (20.0, 10.0, 0.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert [(s.start, s.stop) for s in slices] == [(0, 3), (3, 6)]


def test_reset_without_a_block_constant_parameter_is_not_split():
    rows = [[x, x + k, 2 * x + k] for k in (0, 1) for x in (0.0, 1.0, 2.0)]
    slices = split_plot_into_series("DC transfer characteristic", VARS, np.array(rows))
    assert len(slices) == 1


def test_non_dc_plot_is_not_split_and_has_no_label():
    rows = [[0.0, 0.0, 4.5], [1.0, 1.0, 4.5], [2.0, 2.0, 4.5]]
    slices = split_plot_into_series("Transient Analysis", VARS, np.array(rows))
    assert len(slices) == 1
    assert slices[0].label == ""


def test_multiple_constants_are_listed_then_capped():
    variables = [
        {"index": 0, "name": "v(v-sweep)", "type": "voltage"},
        {"index": 1, "name": "v(t)", "type": "voltage"},
        {"index": 2, "name": "v(g)", "type": "voltage"},
        {"index": 3, "name": "v(b)", "type": "voltage"},
        {"index": 4, "name": "v(s)", "type": "voltage"},
    ]
    block = np.array([[0.0, 25.0, 4.5, 0.0, 0.0]] * 3)
    from pqwave.models.series_split import constant_series_label

    assert constant_series_label(variables, block, axis_col=0) == (
        "v(t) = 25 V, v(g) = 4.5 V, v(b) = 0 V, …"
    )
