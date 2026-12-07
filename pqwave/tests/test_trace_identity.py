import numpy as np
from pqwave.models.trace import Trace, trace_identity


def test_trace_key_round_trips():
    t = Trace(name="i(vd)", expression="i(vd)", x_data=np.array([1.0]),
              y_data=np.array([2.0]), dataset_key="s1#0.0",
              metadata={"x_var": "v(d)"})
    t2 = Trace.from_dict(t.to_dict())
    assert t2.dataset_key == "s1#0.0"
    assert t2.metadata["x_var"] == "v(d)"


def test_legacy_dict_defaults_to_empty_key():
    t = Trace(name="x", expression="x", x_data=np.array([1.0]), y_data=np.array([2.0]))
    d = t.to_dict(); d.pop("dataset_key")
    assert Trace.from_dict(d).dataset_key == ""


def test_identity_is_key_expression_axis():
    t = Trace(name="i(vd)", expression="i(vd)", x_data=np.array([1.0]),
              y_data=np.array([2.0]), dataset_key="s1#0.0")
    assert trace_identity(t) == ("s1#0.0", "i(vd)", "Y1")
