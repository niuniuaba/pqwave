import numpy as np
from pqwave.models.state import ApplicationState, SourceFile
from pqwave.models.rawfile import RawFile
from pqwave.models.dataset import Dataset
from pqwave.models.trace import Trace
from pqwave.tests.raw_fixtures import write_binary_raw, dc_plot

def _ds(tmp_path, name, vg, source_id, title=None):
    path = tmp_path / name
    write_binary_raw(path, [dc_plot(title or name, vg)])
    return Dataset(RawFile(str(path), source_id=source_id), 0), path

def test_add_dataset_upserts_the_same_key(tmp_path):
    state = ApplicationState()
    ds1, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    assert state.add_dataset(ds1) == 0
    assert state.add_dataset(ds2) == 0
    assert len(state.datasets) == 1
    assert state.datasets[0] is ds2

def test_same_basename_gets_parent_directory_in_source_label(tmp_path):
    state = ApplicationState()
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    ds1, _ = _ds(tmp_path / "a", "out.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path / "b", "out.raw", 6.5, "s2")
    state.add_dataset(ds1); state.add_dataset(ds2)
    assert state.datasets[0].source_label == "a/out.raw"
    assert state.datasets[1].source_label == "b/out.raw"

def test_identical_labels_are_suffixed(tmp_path):
    state = ApplicationState()
    path = tmp_path / "out.raw"
    write_binary_raw(path, [dc_plot("A", 4.5), dc_plot("B", 4.5)])
    rf = RawFile(str(path), source_id="s1")
    state.add_dataset(Dataset(rf, 0)); state.add_dataset(Dataset(rf, 1))
    assert state.datasets[0].label.endswith("v(g) = 4.5 V")
    assert state.datasets[1].label.endswith("v(g) = 4.5 V (2)")

def test_remove_uses_key_not_local_index(tmp_path):
    state = ApplicationState()
    ds1, _ = _ds(tmp_path, "a.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path, "b.raw", 6.5, "s2")
    state.add_dataset(ds1); state.add_dataset(ds2)
    state.register_panel("p"); state.active_panel_id = "p"
    t1 = Trace(name="i", expression="i(vd)", x_data=np.array([1.0]), y_data=np.array([2.0]), dataset_key="s1#0.0")
    t2 = Trace(name="i", expression="i(vd)", x_data=np.array([1.0]), y_data=np.array([2.0]), dataset_key="s2#0.0")
    state.panels["p"].traces = [t1, t2]
    assert state.remove_dataset(0)
    assert state.panels["p"].traces == [t2]
    assert state.datasets[0] is ds2

def test_remove_dataset_renumbers_surviving_labels(tmp_path):
    """Removing a dataset must close the duplicate-label gap, not leave (3)."""
    state = ApplicationState()
    ds1, _ = _ds(tmp_path, "out.raw", 4.5, "s1")
    ds2, _ = _ds(tmp_path, "out.raw", 4.5, "s2")
    ds3, _ = _ds(tmp_path, "out.raw", 4.5, "s3")
    state.add_dataset(ds1); state.add_dataset(ds2); state.add_dataset(ds3)
    assert state.datasets[1].label.endswith(" (2)")
    assert state.datasets[2].label.endswith(" (3)")

    assert state.remove_dataset(1)

    labels = [d.label for d in state.datasets]
    assert len(labels) == 2
    assert not labels[0].endswith(" (2)")
    assert labels[1].endswith(" (2)")
    assert all("(3)" not in lbl for lbl in labels)


def test_source_file_id_round_trip():
    sf = SourceFile(path="/x/a.raw", file_type="raw", id="abc")
    assert SourceFile.from_dict(sf.to_dict()).id == "abc"
