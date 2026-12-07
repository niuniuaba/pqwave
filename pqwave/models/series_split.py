"""Split nested DC sweeps into one contiguous series per parameter value.

A nested sweep writes one plot whose points restart at the sweep origin for every
value of the second swept source.  ``split_plot_into_series`` finds those resets
and returns one row range per curve, each with a label derived from the column
that is constant within the range.  Pure NumPy: this module must not import Qt.
"""

from dataclasses import dataclass

import numpy as np

_REL_TOL = 1e-9
_MAX_LABELS = 3
_UNITS = {"voltage": "V", "current": "A", "time": "s", "frequency": "Hz"}


@dataclass(frozen=True)
class SeriesSlice:
    """A contiguous row range of one plot, with the label of the curve it holds."""

    start: int
    stop: int
    label: str


def _is_constant(values: np.ndarray) -> bool:
    """True when ``values`` varies by no more than ``_REL_TOL`` of its magnitude."""
    if values.size == 0:
        return False
    spread = float(np.ptp(values))
    scale = max(1.0, float(np.max(np.abs(values))))
    return spread <= _REL_TOL * scale


def _format_constant(var: dict, value: float) -> str:
    text = f"{var['name']} = {value:g}"
    unit = _UNITS.get(var.get("type", ""))
    return f"{text} {unit}" if unit else text


def constant_series_label(
    variables: list[dict], block: np.ndarray, axis_col: int
) -> str:
    """Label a block by every non-axis column that is constant across it.

    Up to ``_MAX_LABELS`` constants are listed; more are truncated with an
    ellipsis.  Returns an empty string when no column is constant.
    """
    parts = []
    for var in variables:
        col = var["index"]
        if col == axis_col:
            continue
        values = block[:, col]
        if _is_constant(values):
            parts.append(_format_constant(var, float(np.mean(values))))
    if not parts:
        return ""
    label = ", ".join(parts[:_MAX_LABELS])
    if len(parts) > _MAX_LABELS:
        label += ", …"
    return label


def _split_blocks(axis_values: np.ndarray) -> list[tuple[int, int]] | None:
    """Contiguous row ranges between axis resets, or None when no split applies.

    A reset is a step against the initial sweep direction.  No reset, or a block
    shorter than two points, means the plot is not a nested sweep.
    """
    n_points = axis_values.size
    if n_points < 2:
        return None
    direction = float(axis_values[1] - axis_values[0])
    starts = [0]
    for i in range(1, n_points):
        step = float(axis_values[i] - axis_values[i - 1])
        if step * direction < 0:
            starts.append(i)
    if len(starts) == 1:
        return None
    starts.append(n_points)
    blocks = [(starts[i], starts[i + 1]) for i in range(len(starts) - 1)]
    if any(stop - start < 2 for start, stop in blocks):
        return None
    return blocks


def _parameter_variable(
    variables: list[dict],
    data: np.ndarray,
    blocks: list[tuple[int, int]],
    axis_col: int,
) -> dict | None:
    """The column that identifies each series, or None when no such column exists.

    A parameter is constant within every block and takes at least two distinct
    values across blocks.  Several columns can satisfy that by coincidence (a
    dependent trace may not vary with the axis inside a block), so the last
    qualifying column in file order is chosen.  This is a heuristic: the data
    alone does not say which constant column is the second swept source.
    """
    chosen = None
    for var in variables:
        col = var["index"]
        if col == axis_col:
            continue
        if not all(_is_constant(data[start:stop, col]) for start, stop in blocks):
            continue
        means = np.array(
            [float(np.mean(data[start:stop, col])) for start, stop in blocks]
        )
        if _is_constant(means):
            continue
        chosen = var
    return chosen


def split_plot_into_series(
    plotname: str, variables: list[dict], data: np.ndarray
) -> list[SeriesSlice]:
    """Normalise one plot into the contiguous series a caller should load.

    Non-DC plots and DC plots without a block-constant parameter yield a single
    full-range slice.  Only the DC case carries a label; other analyses leave it
    empty because a constant in their data is not a swept parameter.
    """
    n_points = data.shape[0]
    if not plotname.lower().startswith("dc"):
        return [SeriesSlice(0, n_points, "")]

    axis_col = variables[0]["index"]
    blocks = _split_blocks(data[:, axis_col])
    if blocks is None:
        return [
            SeriesSlice(0, n_points, constant_series_label(variables, data, axis_col))
        ]

    parameter = _parameter_variable(variables, data, blocks, axis_col)
    if parameter is None:
        return [
            SeriesSlice(0, n_points, constant_series_label(variables, data, axis_col))
        ]

    slices = []
    for k, (start, stop) in enumerate(blocks):
        label = constant_series_label([parameter], data[start:stop], axis_col)
        slices.append(SeriesSlice(start, stop, label or f"series {k + 1}"))
    return slices
