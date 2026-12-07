#!/usr/bin/env python3
"""Test extracted RawFile class"""

import sys
import os

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == '__main__':
    try:
        from pqwave.models.rawfile import RawFile
        print("✓ Successfully imported RawFile from pqwave.models.rawfile")
    except ImportError as e:
        print(f"✗ Failed to import RawFile: {e}")
        sys.exit(1)


def _write_dc_sweep_raw(tmp_path):
    raw = tmp_path / "dc.raw"
    raw.write_text(
        "Title: dc sweep\n"
        "Plotname: DC transfer characteristic\n"
        "Flags: real\n"
        "No. Variables: 2\n"
        "No. Points: 3\n"
        "Variables:\n"
        "\t0\tv-sweep\tvoltage\n"
        "\t1\tv(1)\tvoltage\n"
        "Values:\n"
        "0\t0.0\n"
        "\t0.0\n"
        "1\t1.0\n"
        "\t0.5\n"
        "2\t2.0\n"
        "\t0.9\n"
    )
    return raw


def test_dc_transfer_characteristic_is_not_ac(tmp_path):
    """Regression: ``'ac' in plotname`` matched "characteristic", so a real
    DC sweep was exposed with mag/real/imag/ph AC variants for every signal."""
    from pqwave.models.rawfile import RawFile

    rf = RawFile(str(_write_dc_sweep_raw(tmp_path)))
    dataset = rf.datasets[0]

    assert dataset["_is_ac_or_complex"] is False
    assert rf.get_variable_names() == ["v-sweep", "v(1)"]


def test_ac_analysis_is_still_ac(tmp_path):
    from pqwave.models.rawfile import _parse_header_variables

    header = (
        b"Title: ac sweep\n"
        b"Plotname: AC Analysis\n"
        b"Flags: complex\n"
        b"No. Variables: 1\n"
        b"No. Points: 2\n"
        b"Variables:\n"
        b"\t0\tfrequency\tfrequency\n"
        b"Binary:\n"
    )
    _, is_ac = _parse_header_variables(header)
    assert is_ac is True


def test_xyce_dialect_fallback():
    """Test that RawFile falls back to xyce/ngspice dialect when auto-detect fails."""
    from pqwave.models.rawfile import RawFile

    # bridge_xyce.raw is a Qucs+Xyce file without a Command: header line
    # that spicelib cannot auto-detect
    xyce_file = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "tests", "bridge_xyce.raw"
    )
    if not os.path.exists(xyce_file):
        print("SKIP: bridge_xyce.raw not found")
        return

    rf = RawFile(xyce_file)
    assert len(rf.datasets) == 1, f"Expected 1 dataset, got {len(rf.datasets)}"
    var_names = rf.get_variable_names()
    assert len(var_names) == 10, f"Expected 10 variables, got {len(var_names)}"
    assert "time" in var_names, "Expected 'time' variable"
    assert "VOUT" in var_names, "Expected 'VOUT' variable"
    assert rf.get_num_points() == 499, f"Expected 499 points, got {rf.get_num_points()}"
    print("OK: Xyce dialect fallback works")


if __name__ == '__main__':
    # Test with a sample raw file if provided
    if len(sys.argv) > 1:
        raw_file = sys.argv[1]
        if os.path.exists(raw_file):
            try:
                rf = RawFile(raw_file)
                print(f"✓ Successfully parsed {raw_file}")
                print(f"  Number of datasets: {len(rf.datasets)}")
                if rf.datasets:
                    var_names = rf.get_variable_names()
                    print(f"  Variables: {len(var_names)}")
                    for i, var in enumerate(var_names[:10]):  # Show first 10
                        print(f"    {i+1}. {var}")
                    if len(var_names) > 10:
                        print(f"    ... and {len(var_names) - 10} more")
            except Exception as e:
                print(f"✗ Error parsing {raw_file}: {e}")
                sys.exit(1)
        else:
            print(f"✗ File not found: {raw_file}")
    else:
        print("ℹ No raw file provided for parsing test")
        print("  Usage: python test_rawfile.py <rawfile>")

    print("\n✓ RawFile extraction test completed")
