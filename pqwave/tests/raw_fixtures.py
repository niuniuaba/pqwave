"""Helpers that write binary SPICE raw files for parser tests.

Not collected by pytest: this module holds only fixture builders.
"""

import struct


def write_binary_raw(path, plots):
    """Write a binary raw file holding one or more plots.

    plots: [{"title", "plotname", "variables": [(name, type)], "rows": [[...]]}]
    """
    with open(path, "wb") as f:
        for p in plots:
            hdr = (f"Title: {p['title']}\nDate: test\nPlotname: {p['plotname']}\n"
                   f"Flags: {p.get('flags', 'real')}\n"
                   f"No. Variables: {len(p['variables'])}\n"
                   f"No. Points: {len(p['rows'])}\nVariables:\n")
            for i, (name, typ) in enumerate(p["variables"]):
                hdr += f"\t{i}\t{name}\t{typ}\n"
            hdr += "Binary:\n"
            f.write(hdr.encode())
            for row in p["rows"]:
                f.write(struct.pack("<" + "d" * len(row), *row))


def dc_plot(title, vg, n=3):
    return {
        "title": title,
        "plotname": "DC transfer characteristic",
        "variables": [("v-sweep", "voltage"), ("i(vd)", "current"), ("v(g)", "voltage")],
        "rows": [[float(k * 10), -0.1 * k * 10 * vg, vg] for k in range(n)],
    }


def ac_plot(title, n=2):
    """Return an AC-analysis plot with complex (real/imag) binary rows.

    Each row holds two doubles per variable: the real and imaginary parts of
    ``frequency`` followed by those of ``v(out)``.
    """
    return {
        "title": title,
        "plotname": "AC Analysis",
        "flags": "complex",
        "variables": [("frequency", "frequency"), ("v(out)", "voltage")],
        "rows": [
            [float(k + 1), 0.0, 1.0 + k, 0.5 * k] for k in range(n)
        ],
    }
