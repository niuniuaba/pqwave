"""CSV curves enter pqwave as datasets, exactly like a raw file.

Datasheet-extracted curves and digitizer exports arrive as a header row plus
numeric columns.  These tests pin the parsing contract: which rows are
ignored, how columns are named, and where a bad cell stops the load.
"""

import numpy as np
import pytest

from pqwave.models.dataset import Dataset
from pqwave.models.rawfile import RawFile
from pqwave.models.state import ApplicationState
from pqwave.session.api import SessionAPI


def _write(tmp_path, text, name="curve.csv", encoding="utf-8"):
    path = tmp_path / name
    path.write_text(text, encoding=encoding)
    return str(path)


def test_columns_become_variables(tmp_path):
    path = _write(tmp_path, "Vds,Id\n0,0\n0.5,1e-3\n1.0,4e-3\n")

    rf = RawFile(path, source_id="s1")

    assert len(rf.datasets) == 1
    assert rf.get_trace_names() == ["Vds", "Id"]
    ds = Dataset(rf, 0)
    np.testing.assert_allclose(ds.get_variable_data("Vds"), [0.0, 0.5, 1.0])
    np.testing.assert_allclose(ds.get_variable_data("Id"), [0.0, 1e-3, 4e-3])


def test_dataset_carries_provenance(tmp_path):
    path = _write(tmp_path, "x,y\n1,2\n", name="curve.csv")

    ds = Dataset(RawFile(path, source_id="src1"), 0)

    assert ds.key == "src1#0.0"
    assert ds.plotname == "CSV"
    assert ds.source_label == "curve.csv"
    assert ds.label == "curve.csv"
    assert ds.n_points == 1


def test_comment_and_blank_lines_before_header(tmp_path):
    path = _write(tmp_path, "# datasheet Fig. 5\n\nVds,Id\n0,0\n1,1\n")

    rf = RawFile(path)

    assert rf.get_trace_names() == ["Vds", "Id"]
    assert rf.get_num_points(0) == 2


def test_bom_and_whitespace_are_trimmed(tmp_path):
    path = _write(tmp_path, "﻿ Vds , Id \n 0 , 0 \n 1 , 2 \n")

    rf = RawFile(path)

    assert rf.get_trace_names() == ["Vds", "Id"]
    np.testing.assert_allclose(rf.get_variable_data("Id", 0), [0.0, 2.0])


def test_empty_header_cells_get_column_names(tmp_path):
    path = _write(tmp_path, "Vds,\n0,1\n")

    assert RawFile(path).get_trace_names() == ["Vds", "col2"]


def test_duplicate_header_names_are_disambiguated(tmp_path):
    path = _write(tmp_path, "Id,Id\n1,2\n")

    assert RawFile(path).get_trace_names() == ["Id", "Id_2"]


def test_semicolon_delimiter_is_detected(tmp_path):
    path = _write(tmp_path, "Vds;Id\n0;0\n1;2\n")

    rf = RawFile(path)

    assert rf.get_trace_names() == ["Vds", "Id"]
    np.testing.assert_allclose(rf.get_variable_data("Id", 0), [0.0, 2.0])


SERIES_CSV = (
    "Series 1 X,Series 1 Y,Series 2 X,Series 2 Y\n"
    "0,0,0,5\n"
    "1,1,1,6\n"
    "2,2,,\n"
    "3,3,,\n"
)


def test_series_pairs_split_into_datasets(tmp_path):
    path = _write(tmp_path, SERIES_CSV)

    rf = RawFile(path, source_id="s1")

    assert len(rf.datasets) == 2
    first, second = Dataset(rf, 0), Dataset(rf, 1)
    assert first.get_variable_names() == ["X", "Y"]
    np.testing.assert_allclose(first.get_variable_data("Y"), [0.0, 1.0, 2.0, 3.0])
    np.testing.assert_allclose(second.get_variable_data("Y"), [5.0, 6.0])
    assert first.n_points == 4 and second.n_points == 2
    assert first.key == "s1#0.0" and second.key == "s1#0.1"
    assert first.series_label == "Series 1"
    assert second.series_label == "Series 2"
    assert first.label == "curve.csv · Series 1"


def test_short_series_rows_are_padded(tmp_path):
    path = _write(
        tmp_path,
        "Series 1 X,Series 1 Y,Series 2 X,Series 2 Y\n"
        "0,0,0,5\n"
        "1,1,1,6\n"
        "2,2\n",
    )

    rf = RawFile(path)

    assert Dataset(rf, 0).n_points == 3
    assert Dataset(rf, 1).n_points == 2


def test_half_filled_series_pair_is_rejected(tmp_path):
    path = _write(
        tmp_path,
        "Series 1 X,Series 1 Y,Series 2 X,Series 2 Y\n"
        "0,0,0,5\n"
        "1,1,1,\n",
    )

    with pytest.raises(ValueError, match="series 2 has one value missing"):
        RawFile(path)


def test_series_resuming_after_blank_is_rejected(tmp_path):
    path = _write(
        tmp_path,
        "Series 1 X,Series 1 Y,Series 2 X,Series 2 Y\n"
        "0,0,0,5\n"
        "1,1,,\n"
        "2,2,2,7\n",
    )

    with pytest.raises(ValueError, match="series 2 resumes after a blank row"):
        RawFile(path)


def test_single_xy_pair_stays_a_plain_table(tmp_path):
    path = _write(tmp_path, "x,y\n0,1\n1,2\n")

    rf = RawFile(path)

    assert len(rf.datasets) == 1
    assert rf.get_trace_names() == ["x", "y"]


def test_headless_session_loads_each_series(tmp_path):
    path = _write(tmp_path, SERIES_CSV)
    state = ApplicationState()
    api = SessionAPI(state)

    info = api.load(path)

    assert info["file_type"] == "csv"
    assert len(state.datasets) == 2
    assert state.current_x_var == "X"


def test_non_numeric_cell_names_line_and_column(tmp_path):
    path = _write(tmp_path, "Vds,Id\n0,0\n1,abc\n")

    with pytest.raises(ValueError, match="line 3, column 2.*'abc'"):
        RawFile(path)


def test_empty_cell_is_rejected(tmp_path):
    path = _write(tmp_path, "Vds,Id\n1,\n")

    with pytest.raises(ValueError, match="line 2, column 2"):
        RawFile(path)


def test_non_finite_value_is_rejected(tmp_path):
    path = _write(tmp_path, "Vds,Id\n1,nan\n")

    with pytest.raises(ValueError, match="finite"):
        RawFile(path)


def test_ragged_row_is_rejected(tmp_path):
    path = _write(tmp_path, "x,y\n1,2\n3\n")

    with pytest.raises(ValueError, match="line 3.*1 field.*2"):
        RawFile(path)


def test_empty_file_is_rejected(tmp_path):
    path = _write(tmp_path, "")

    with pytest.raises(ValueError, match="empty"):
        RawFile(path)


def test_header_without_data_is_rejected(tmp_path):
    path = _write(tmp_path, "x,y\n")

    with pytest.raises(ValueError, match="no data"):
        RawFile(path)


def test_headless_session_defaults_x_to_first_column(tmp_path):
    path = _write(tmp_path, "Vgs,Id\n0,1e-9\n1,1e-6\n")
    state = ApplicationState()
    api = SessionAPI(state)

    info = api.load(path)

    assert info["file_type"] == "csv"
    assert info["n_variables"] == 2
    assert state.current_x_var == "Vgs"
    assert state.current_dataset.get_variable_data("Id") is not None


def test_main_window_loads_csv_as_a_dataset(qapp, tmp_path):
    from pqwave.ui.main_window import MainWindow

    path = _write(tmp_path, "Vds,Id\n0,0\n0.5,1e-3\n1,4e-3\n", name="curve.csv")
    window = MainWindow(path)
    try:
        window._load_initial_files()

        assert window.control_panel.dataset_combo.count() == 1
        assert window.state.current_x_var == "Vds"
        assert window.state.datasets[0].plotname == "CSV"
        assert "curve.csv" in window.control_panel.dataset_combo.itemText(0)
    finally:
        window.close()


def test_main_window_lists_each_series(qapp, tmp_path):
    from pqwave.ui.main_window import MainWindow

    path = _write(tmp_path, SERIES_CSV)
    window = MainWindow(path)
    try:
        window._load_initial_files()

        assert window.control_panel.dataset_combo.count() == 2
        assert window.state.current_x_var == "X"
        assert "Series 1" in window.control_panel.dataset_combo.itemText(0)
    finally:
        window.close()


def test_switching_to_the_csv_resets_an_absent_x_variable(qapp, tmp_path):
    from pqwave.ui.main_window import MainWindow
    from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

    raw_path = tmp_path / "sim.raw"
    write_binary_raw(raw_path, [dc_plot("A", 4.5)])
    csv_path = _write(tmp_path, "Vgs,Id\n0,0\n1,1\n")

    window = MainWindow(str(raw_path))
    try:
        window._load_initial_files()
        window._load_raw_file(csv_path)
        csv_index = next(
            i for i, ds in enumerate(window.state.datasets) if ds.plotname == "CSV"
        )

        window._on_dataset_changed(csv_index)

        assert window.state.current_x_var == "Vgs"
    finally:
        window.close()
