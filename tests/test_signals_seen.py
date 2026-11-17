"""Signals as declared: which NavIC bands each satellite is heard on, from tiny hand-made RINEX observation files."""
import gzip
from datetime import date

import pytest

from analysis.signals_seen import NOT_SEEN, NOT_TRACKED, SEEN, UNDECLARED, bands_recorded, bands_seen, compare
from evidence.registry_tables import declared_signals
from scripts import signals_check


def _label(text, label):
    return f"{text:<60}{label}"


def _types(system, codes):
    """SYS / # / OBS TYPES, 13 codes a line, continuation lines as RINEX 3 writes them."""
    lines = []
    for start in range(0, len(codes), 13):
        lead = f"{system}  {len(codes):3d}" if start == 0 else " " * 6
        lines.append(_label(lead + "".join(f" {code}" for code in codes[start:start + 13]), "SYS / # / OBS TYPES"))
    return lines


def _obs(*values):
    return "".join(" " * 16 if value is None else f"{value:14.3f}  " for value in values)


def _file(types, epochs):
    head = [_label("     3.04           OBSERVATION DATA    M", "RINEX VERSION / TYPE"), *types,
            _label("", "END OF HEADER")]
    body = []
    for second, lines in enumerate(epochs):
        body.append(f"> 2026 11 15 00 00 {30.0 * second:10.7f}  0{len(lines):3d}")
        body += lines
    return "\n".join(head + body) + "\n"


# Like BHPL00IND: Trimble, L5 and S, satellite numbers unpadded, out-of-range pseudoranges pinned at 2^24 or 2^26.
S_BAND_STATION = _file(
    [*_types("G", ["C1C", "L1C"]), *_types("I", ["C5A", "L5A", "S5A", "C9A", "L9A", "S9A"])],
    [["I 2" + _obs(38306333.602, 1.5e8, 46.1, 38306329.742, 3.1e8, 42.2),
      "I 3" + _obs(16777216.000, -9.2e7, 51.6, None, None, None),            # pinned at 2^24: not a measurement
      "I 6" + _obs(67108862.992, 1.1e9, 45.3, 67108838.273, 1.6e9, 43.9),    # a metre under 2^26; S follows it
      "G01" + _obs(2.0e7, 1.0e8)],
     ["I 2" + _obs(38306300.000, 1.5e8, 46.0, None, None, None),
      "I09" + _obs(36301194.336, 1.4e8, 49.5, 36301190.551, 3.0e8, 45.9)]])

# Like NNOR00AUS: Septentrio, L5 and L1 (the L1 code on a continuation line), padded numbers.
L1_STATION = _file(
    _types("I", ["C5A", "L5A", "D5A", "S5A", "C5B", "L5B", "D5B", "S5B", "C5C", "L5C", "D5C", "S5C", "D1P", "C1P"]),
    [["I03" + _obs(47202663.932, *[None] * 13),
      "I10" + _obs(36761192.025, *[None] * 12, 36761186.928)],
     ["I10" + _obs(None, *[None] * 12, 36761186.500)],
     # A special event (flag 4) with one header record after it: skipped, never read as an observation.
     ["I03" + _obs(47202600.000, *[None] * 13)]])
L1_STATION = L1_STATION.replace("  0  1\nI03", "  4  1\nI03")


def test_bands_recorded_reads_the_navic_header_lines_only():
    assert bands_recorded(S_BAND_STATION) == ["L5", "S"]
    assert bands_recorded(L1_STATION) == ["L1", "L5"]


def test_bands_seen_normalises_ids_and_drops_placeholders_and_blanks():
    assert bands_seen(S_BAND_STATION) == {"I02": {"L5": 2, "S": 1}, "I09": {"L5": 1, "S": 1}}


def test_bands_seen_counts_one_per_epoch_and_skips_special_event_records():
    assert bands_seen(L1_STATION) == {"I03": {"L5": 1}, "I10": {"L5": 1, "L1": 2}}


def test_a_file_without_a_header_end_is_refused():
    with pytest.raises(ValueError):
        bands_seen("I02  38306333.602\n")


def test_compare_says_seen_not_seen_or_not_tracked():
    stations = [(["L5", "S"], bands_seen(S_BAND_STATION)), (["L1", "L5"], bands_seen(L1_STATION))]
    declared = {"I02": ["L5", "S"], "I03": ["L5", "S"], "I06": ["L5", "S"], "I10": ["L5", "S", "L1"]}
    stations.append((["L5", "S"], {"I10": {"L5": 5}}))   # an S-band station with I10 in view, but no S on it

    assert compare(declared, stations) == {
        "I02": {"L5": SEEN, "S": SEEN},
        "I03": {"L5": SEEN, "S": NOT_TRACKED},     # in view only where S is not recorded
        "I06": {"L5": NOT_TRACKED, "S": NOT_TRACKED},
        "I09": {"L5": UNDECLARED, "S": UNDECLARED},
        "I10": {"L5": SEEN, "S": NOT_SEEN, "L1": SEEN},
    }


def test_the_declared_table_names_bands_the_settings_know():
    table = declared_signals()

    assert table["I02"] == ["L5", "S"] and table["I10"] == ["L5", "S", "L1"]
    assert {band for bands in table.values() for band in bands} == {"L5", "S", "L1"}


def test_crinex_31_is_relabelled_30_and_nothing_else_is():
    line = b"3.1                 COMPACT RINEX FORMAT                    CRINEX VERS   / TYPE\n"
    older = line.replace(b"3.1 ", b"3.0 ")

    assert signals_check.crinex_as_30(line + b"rest") == older + b"rest"
    assert signals_check.crinex_as_30(older) == older
    assert signals_check.crinex_as_30(b"1.0" + line[3:]) == b"1.0" + line[3:]


def test_clock_offsets_on_epoch_lines_are_noticed():
    assert signals_check.no_clock_records(S_BAND_STATION)
    assert not signals_check.no_clock_records(S_BAND_STATION.replace("  0  4\n", "  0  4      .000000004000\n", 1))


def test_a_crinex_31_file_decodes_through_the_relabel():
    hatanaka = pytest.importorskip("hatanaka")
    crinex = hatanaka.rnx2crx(S_BAND_STATION.encode())
    as_31 = b"3.1" + crinex[3:]

    with pytest.raises(hatanaka.HatanakaException):
        hatanaka.crx2rnx(as_31)
    assert bands_seen(signals_check.observation_text(gzip.compress(as_31))) == bands_seen(S_BAND_STATION)


def test_payload_names_a_skipped_station_and_what_each_station_heard():
    stations = [{"station": "BHPL00IND", "file": "b.crx.gz", "read": True, "note": "", "bands": ["L5", "S"],
                 "seen": bands_seen(S_BAND_STATION)},
                {"station": "MAL200KEN", "file": "m.crx.gz", "read": False, "note": "not at BKG (HTTP 404)",
                 "bands": [], "seen": {}}]

    result = signals_check.payload(date(2026, 11, 15), "2026-11-17T06:00:00Z", {"I02": ["L5", "S", "L1"]}, stations,
                                   {"I02": "IRNSS-1B"})

    assert result["stations"][1] == {"station": "MAL200KEN", "file": "m.crx.gz", "read": False,
                                     "note": "not at BKG (HTTP 404)", "bands": []}
    assert result["satellites"][0] == {"signal_id": "I02", "satellite": "IRNSS-1B", "declared": ["L5", "S", "L1"],
                                       "seen": {"L5": {"BHPL00IND": 2}, "S": {"BHPL00IND": 1}},
                                       "verdict": {"L5": SEEN, "S": SEEN, "L1": NOT_TRACKED}}
    assert [row["signal_id"] for row in result["satellites"]] == ["I02", "I09"]
