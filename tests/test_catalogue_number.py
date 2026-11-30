"""Catalogue numbers past 99999 (Alpha-5, e.g. NVS-03's "A1228") are read everywhere TLE text is read."""
import re
import subprocess
from pathlib import Path

from analysis.dop_calculations import parse_tle_data
from data.catalogue_number import line_one_number

ROOT = Path(__file__).resolve().parent.parent
NVS03 = ("NVS-03",
         "1 A1228U 26245A   26303.55358259  .00008689  15040-6  43421-3 0  9992",
         "2 A1228  20.7000 100.0000 7200000 180.0000 180.0000  2.25000000    19")


def test_line_one_reads_five_digits_and_alpha5():
    assert line_one_number("1 39635U 14017A   26323.89141573") == 39635
    assert line_one_number(NVS03[1]) == 101228
    assert line_one_number("1 I1228U") is None


def test_the_geometry_parser_keeps_a_satellite_with_a_six_digit_number():
    assert "NVS-03" in parse_tle_data("\n".join(NVS03), {"NVS-03": 101228})


def test_no_code_reads_the_catalogue_field_with_int():
    # The 29 Nov 2026 weekly orbit job died reading "A1228" (NVS-03) as an integer. Read it with data.catalogue_number.
    files = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    found = [f"{name}:{n}" for name in files.split() for n, line in
             enumerate((ROOT / name).read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"int\([^)]*\[2:7\]", line)]
    assert not found, found
