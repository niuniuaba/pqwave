"""Load tabular CSV curves as pqwave datasets.

Two layouts are recognised:

1. **Plain table** - one header row and numeric columns; the first column is
   the X variable and every column becomes a variable named by its header.
2. **Series pairs** - two or more consecutive (X, Y) column pairs, the layout
   plot digitizers export (``Series 1 X, Series 1 Y, Series 2 X, ...``).  Each
   pair becomes its own dataset with variables ``X`` and ``Y``, because every
   curve has its own sampling and lengths differ.  Blank cells end that series;
   rows shorter than the header are padded with blanks.  This is what lets one
   datasheet figure carry eight curves of eight different lengths.

Parsing contract:

- UTF-8 (a BOM is tolerated); cp1252 is accepted as a fallback encoding.
- Blank lines and lines whose first cell starts with ``#`` are ignored.
- The delimiter is detected from the header line among ``,``, ``;``, tab.
- Cells are trimmed.  A cell that holds a value must be a finite number; an
  invalid cell stops the load with its 1-based physical line and column rather
  than inventing a value or silently dropping the row.
- In a plain table a row must have exactly as many fields as the header.  In
  series mode a short row is padded, because a shorter series legitimately ends
  before the others; a series that resumes after its blank end is an error.
- A missing header name becomes ``col1``..``colN``; duplicate names gain a
  ``_2``, ``_3`` suffix.

Column names are kept exactly as written in the header.  Expression syntax
accepts names made of letters, digits, underscores and dots, so a header such
as ``Id (A)`` plots fine but must be renamed (Dataset.rename_variable) before
it can be used inside an expression.  Series datasets always expose ``X`` and
``Y``, so one overlay expression plots every curve.
"""

from __future__ import annotations

import csv
import math
import os
import re
from typing import List, Optional, Tuple

import numpy as np

_ENCODINGS = ("utf-8-sig", "cp1252")
_DELIMITERS = ",;\t"


def _decode(path: str) -> str:
    """Return the file text, rejecting an empty file and unknown encodings."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw.strip():
        raise ValueError(f"CSV file is empty: {path}")
    for encoding in _ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(
        f"CSV file is not valid UTF-8 or cp1252: {path}"
    )


def _sniff_delimiter(lines: List[str]) -> str:
    """Detect the delimiter from the first line that carries data."""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            return csv.Sniffer().sniff(stripped, delimiters=_DELIMITERS).delimiter
        except csv.Error:
            counts = {d: stripped.count(d) for d in _DELIMITERS}
            best = max(_DELIMITERS, key=lambda d: counts[d])
            return best if counts[best] else ","
    return ","


def _normalise_header(header: List[str]) -> List[str]:
    """Trim names, fill empty ones, and make every name unique."""
    names: List[str] = []
    seen: dict[str, int] = {}
    for index, cell in enumerate(header):
        name = cell.strip() or f"col{index + 1}"
        count = seen.get(name, 0) + 1
        seen[name] = count
        if count > 1:
            name = f"{name}_{count}"
        names.append(name)
    return names


def _variable_type(name: str) -> str:
    lowered = name.lower()
    if lowered == "time":
        return "time"
    if lowered in ("freq", "frequency", "hz"):
        return "frequency"
    return "unknown"


def _axis_of(name: str) -> str:
    """Return 'x' or 'y' when the name ends in an axis token, else ''."""
    tokens = name.split()
    if not tokens:
        return ""
    token = tokens[-1].lower()
    if token in ("x", "y"):
        return token
    match = re.fullmatch(r"([xy])\d+", token)
    return match.group(1) if match else ""


def _series_pairs(names: List[str]) -> Optional[List[Tuple[int, int]]]:
    """Return the (X, Y) column pairs of a series layout, or None.

    A series layout needs two or more complete consecutive pairs; a single
    ``x,y`` pair is an ordinary table, already handled by the plain path.
    """
    if len(names) < 4 or len(names) % 2:
        return None
    pairs: List[Tuple[int, int]] = []
    for start in range(0, len(names), 2):
        if _axis_of(names[start]) != "x" or _axis_of(names[start + 1]) != "y":
            return None
        pairs.append((start, start + 1))
    return pairs


def _series_label(x_name: str, index: int) -> str:
    """Series name from the X header: 'Series 1 X' -> 'Series 1'."""
    tokens = x_name.split()
    if len(tokens) > 1:
        return " ".join(tokens[:-1])
    return f"Series {index + 1}"


def _parse_value(text: str, path: str, line_num: int, column: int) -> float:
    """Parse one finite cell or raise with its physical location."""
    cell = text.strip()
    try:
        value = float(cell)
    except ValueError:
        raise ValueError(
            f"CSV {path}: line {line_num}, column {column}: "
            f"{cell!r} is not a number"
        ) from None
    if not math.isfinite(value):
        raise ValueError(
            f"CSV {path}: line {line_num}, column {column}: "
            f"{cell!r} is not a finite number"
        )
    return value


def _parse_table_row(
    row: List[str], header: List[str], path: str, line_num: int
) -> List[float]:
    if len(row) != len(header):
        fields = len(row)
        raise ValueError(
            f"CSV {path}: line {line_num} has {fields} "
            f"field{'s' if fields != 1 else ''}, expected {len(header)}"
        )
    return [
        _parse_value(cell, path, line_num, column)
        for column, cell in enumerate(row, start=1)
    ]


def _table_dataset(
    path: str, header: List[str], rows: List[List[float]], source_id: str
) -> dict:
    data = np.asarray(rows, dtype=np.float64)
    variables = [
        {"index": index, "name": name, "type": _variable_type(name)}
        for index, name in enumerate(header)
    ]
    source_label = os.path.basename(path)
    return {
        "title": source_label,
        "date": "",
        "plotname": "CSV",
        "flags": "",
        "variables": variables,
        "data": data,
        "_is_ac_or_complex": False,
        "key": f"{source_id}#0.0",
        "source_plot_index": 0,
        "series_index": 0,
        "series_label": "",
        "source_label": source_label,
        "source_path": os.path.abspath(path),
        "label": source_label,
    }


def _series_datasets(
    path: str,
    header: List[str],
    pairs: List[Tuple[int, int]],
    series_points: List[List[Tuple[float, float]]],
    source_id: str,
) -> List[dict]:
    source_label = os.path.basename(path)
    source_path = os.path.abspath(path)
    datasets: List[dict] = []
    for index, ((x_column, _y_column), points) in enumerate(
        zip(pairs, series_points)
    ):
        if not points:
            continue
        series_label = _series_label(header[x_column], index)
        datasets.append(
            {
                "title": source_label,
                "date": "",
                "plotname": "CSV",
                "flags": "",
                # A fresh list per dataset: rename_variable mutates these
                # dictionaries, and shared entries would rename every series.
                "variables": [
                    {"index": 0, "name": "X", "type": "unknown"},
                    {"index": 1, "name": "Y", "type": "unknown"},
                ],
                "data": np.asarray(points, dtype=np.float64),
                "_is_ac_or_complex": False,
                "key": f"{source_id}#0.{index}",
                "source_plot_index": 0,
                "series_index": index,
                "series_label": series_label,
                "source_label": source_label,
                "source_path": source_path,
                "label": f"{source_label} · {series_label}",
            }
        )
    return datasets


def load_csv(path: str, source_id: str = "") -> List[dict]:
    """Parse *path* into one dataset per curve."""
    lines = _decode(path).splitlines()
    delimiter = _sniff_delimiter(lines)
    reader = csv.reader(lines, delimiter=delimiter)

    header: List[str] | None = None
    pairs: Optional[List[Tuple[int, int]]] = None
    table_rows: List[List[float]] = []
    series_points: List[List[Tuple[float, float]]] = []
    series_ended: List[bool] = []

    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue
        if row[0].lstrip().startswith("#"):
            continue

        if header is None:
            header = _normalise_header(row)
            pairs = _series_pairs(header)
            if pairs is not None:
                series_points = [[] for _ in pairs]
                series_ended = [False] * len(pairs)
            continue

        line_num = reader.line_num
        if pairs is None:
            table_rows.append(_parse_table_row(row, header, path, line_num))
            continue

        if len(row) > len(header):
            raise ValueError(
                f"CSV {path}: line {line_num} has {len(row)} fields, "
                f"expected at most {len(header)}"
            )
        row = row + [""] * (len(header) - len(row))

        for pair_index, (x_column, y_column) in enumerate(pairs):
            x_text = row[x_column].strip()
            y_text = row[y_column].strip()
            if not x_text and not y_text:
                if series_points[pair_index]:
                    series_ended[pair_index] = True
                continue
            if series_ended[pair_index]:
                raise ValueError(
                    f"CSV {path}: line {line_num}: series {pair_index + 1} "
                    f"resumes after a blank row"
                )
            if not x_text or not y_text:
                raise ValueError(
                    f"CSV {path}: line {line_num}: series {pair_index + 1} "
                    f"has one value missing"
                )
            series_points[pair_index].append(
                (
                    _parse_value(x_text, path, line_num, x_column + 1),
                    _parse_value(y_text, path, line_num, y_column + 1),
                )
            )

    if header is None:
        raise ValueError(f"CSV file is empty: {path}")

    if pairs is not None:
        datasets = _series_datasets(path, header, pairs, series_points, source_id)
        if not datasets:
            raise ValueError(f"CSV file has a header but no data rows: {path}")
        return datasets

    if not table_rows:
        raise ValueError(f"CSV file has a header but no data rows: {path}")
    return [_table_dataset(path, header, table_rows, source_id)]
