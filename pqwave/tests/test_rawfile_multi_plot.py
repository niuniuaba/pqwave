"""Every plot in a raw file becomes one or more curve datasets."""

from unittest import mock

from pqwave.models.rawfile import RawFile
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


def test_every_plot_becomes_a_dataset(tmp_path):
    path = tmp_path / "multi.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5), dc_plot("C", 10.0)])
    rf = RawFile(str(path), source_id="src1")
    assert len(rf.datasets) == 3
    assert [d["key"] for d in rf.datasets] == ["src1#0.0", "src1#1.0", "src1#2.0"]
    assert [d["title"] for d in rf.datasets] == ["A", "B", "C"]
    assert [d["series_label"] for d in rf.datasets] == [
        "v(g) = 4.5 V", "v(g) = 6.5 V", "v(g) = 10 V"
    ]
    assert all(d["data"].shape[0] == 3 for d in rf.datasets)


def test_nested_plot_is_split_into_one_dataset_per_block(tmp_path):
    path = tmp_path / "nested.raw"
    rows = [[vd, -0.1 * vd, vg] for vg in (4.5, 6.5) for vd in (0.0, 10.0, 20.0)]
    write_binary_raw(path, [{
        "title": "nested", "plotname": "DC transfer characteristic",
        "variables": [("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")],
        "rows": rows,
    }])
    rf = RawFile(str(path), source_id="src1")
    assert len(rf.datasets) == 2
    assert [d["key"] for d in rf.datasets] == ["src1#0.0", "src1#0.1"]
    assert [d["series_label"] for d in rf.datasets] == ["v(g) = 4.5 V", "v(g) = 6.5 V"]
    assert [d["data"].shape[0] for d in rf.datasets] == [3, 3]


def test_dataset_keys_use_the_given_source_id(tmp_path):
    path = tmp_path / "one.raw"
    write_binary_raw(path, [dc_plot("A", 4.5)])
    rf = RawFile(str(path), source_id="abc123")
    assert rf.datasets[0]["key"] == "abc123#0.0"


def test_plots_fall_back_to_spicelib_names_without_header_offsets(tmp_path):
    path = tmp_path / "multi.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 6.5)])
    with mock.patch.object(
        RawFile, "_parse_plot_header_bytes", return_value=([], False)
    ):
        rf = RawFile(str(path), source_id="src1")
    assert [d["key"] for d in rf.datasets] == ["src1#0.0", "src1#1.0"]
    assert [d["series_label"] for d in rf.datasets] == [
        "v(g) = 4.5 V", "v(g) = 6.5 V"
    ]
