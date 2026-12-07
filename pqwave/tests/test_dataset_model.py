"""Dataset provenance fields and direct column access."""

import numpy as np

from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot


def test_dataset_carries_provenance_and_column_access(tmp_path):
    path = tmp_path / "one.raw"
    write_binary_raw(path, [dc_plot("A", 4.5)])
    rf = RawFile(str(path), source_id="src1")
    ds = Dataset(rf, 0)
    assert ds.key == "src1#0.0"
    assert ds.source_plot_index == 0 and ds.series_index == 0
    assert ds.series_label == "v(g) = 4.5 V"
    assert ds.source_label == "one.raw"
    assert ds.label == "one.raw · v(g) = 4.5 V"
    np.testing.assert_allclose(ds.get_variable_data("v(g)"), [4.5, 4.5, 4.5])
    assert ds.get_variable_data("missing") is None
    assert ds.n_points == 3
