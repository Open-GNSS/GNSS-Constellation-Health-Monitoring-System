"""Which signals a receiver recorded, from a hand-written RINEX 3 observation file. No network."""
import json

from analysis.observed_signals import combine, read_observations
from scripts import signals_heard
from ui import signal_settings, signals_view
from ui.signal_settings import signal_name


def _header():
    rows = [("     3.04           OBSERVATION DATA    M: Mixed            ", "RINEX VERSION / TYPE"),
            ("G    6 C1C L1C C2W L2W C5Q L5Q                              ", "SYS / # / OBS TYPES"),
            ("I    3 C5A L5A S5A                                          ", "SYS / # / OBS TYPES"),
            ("E    4 C1C C7Q L7Q D1C                                      ", "SYS / # / OBS TYPES"),
            ("", "END OF HEADER")]
    return "\n".join(text.ljust(60) + label for text, label in rows) + "\n"


def _satellite(name, *values):
    """One satellite line: 14-character values (blank for none), each followed by its two flag characters."""
    return name + "".join((f"{v:14.3f}" if v is not None else " " * 14) + "  " for v in values)


def _epoch(second, flag, *lines):
    return f"> 2026 11 16 00 00 {second:02d}.0000000  {flag}{len(lines):3d}\n" + "\n".join(lines) + "\n"


FILE = (_header()
        + _epoch(0, 0, _satellite("G05", 2.1e7, 1.1e8, 2.1e7, 8.0e7, None, None),   # L1 C/A and L2 P(Y), no L5
                 _satellite("G09", 2.2e7, 1.1e8, None, None, 2.2e7, 8.8e7),         # L1 C/A and L5
                 _satellite("I06", 3.6e7, None, 40.0),                              # NavIC: a code range on L5
                 _satellite("I07", None, None, 40.0),                               # signal strength alone is not a signal
                 _satellite("E11", 2.5e7, None, None, 1234.0))                      # Doppler alone is not a signal
        + _epoch(30, 0, _satellite("E11", 2.5e7, 1.0e8, None, 1234.0), _satellite("G05", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        + _epoch(60, 4, "event text line one", "event text line two")
        + _epoch(90, 0, _satellite("C99", 2.0e7)))                                  # constellation not in the header


def test_signal_names_are_plain_and_unknown_codes_are_kept():
    assert signal_name("G", "1C") == "L1 C/A" and signal_name("G", "1L") == "L1C" and signal_name("G", "5Q") == "L5"
    assert signal_name("E", "7Q") == "E5b" and signal_name("C", "2I") == "B1I" and signal_name("I", "9A") == "S"
    assert signal_name("J", "6E") == "L6E" and signal_name("J", "6L") == "L6" and signal_name("R", "3Q") == "G3"
    assert signal_name("C", "7I") == "B2I" and signal_name("C", "7D") == "B2b"
    assert signal_name("G", "1M") == "L1 M" and signal_name("G", "2W") == "L2 P(Y)" and signal_name("G", "2D") == "L2 P(Y)"
    assert signal_name("G", "9X") == "band 9"   # not dropped


def test_a_signal_counts_when_a_code_range_or_phase_was_recorded():
    heard = read_observations(FILE, every=1)
    assert heard["G05"] == {"L1 C/A", "L2 P(Y)"}      # the zero row of epoch 2 adds nothing
    assert heard["G09"] == {"L1 C/A", "L5"}
    assert heard["I06"] == {"L5"} and "I07" not in heard
    assert heard["E11"] == {"E1", "E5b"}               # E5b only appears in epoch 2; Doppler alone adds nothing
    assert "C99" not in heard                          # a constellation the header did not declare is skipped


def test_event_epochs_are_skipped_not_read_as_satellites():
    assert "event" not in "".join(read_observations(FILE, every=1))


def test_sampling_reads_one_epoch_in_every_n_and_skips_the_rest_unread():
    sampled = read_observations(FILE, every=2)         # epochs 0 and 2 (the event does not count): epoch 1 is skipped
    assert sampled["E11"] == {"E1"} and sampled["G05"] == {"L1 C/A", "L2 P(Y)"} and "I06" in sampled


def test_combine_lists_stations_per_signal_in_a_fixed_order():
    rows = combine({"WTZR": {"G05": {"L1 C/A", "L5"}}, "IISC": {"G05": {"L1 C/A"}}},
                   [("GPS BIIF-3", "G05"), ("GPS no ID", None), ("GPS BIII-1", "G04")])
    assert rows[0] == {"satellite": "GPS BIIF-3", "signal_id": "G05",
                       "signals": {"L1 C/A": ["IISC", "WTZR"], "L5": ["WTZR"]}}
    assert rows[1]["signals"] == {} and rows[2]["signals"] == {}


def test_every_station_has_its_why_and_a_bkg_address():
    for code, (short, place, why) in signal_settings.STATIONS.items():
        assert code.startswith(short) and place and why
    assert [name for name, _ in signal_settings.FILE_SOURCES] == ["BKG", "ESA GSSC"]
    for _, address in signal_settings.FILE_SOURCES:
        assert address.format(year=2026, doy=320, code="IISC00IND").endswith("/2026/320/IISC00IND_R_20263200000_01D_30S_MO.crx.gz")


def test_measure_leaves_out_a_station_it_cannot_read_and_fails_when_none_can_be_read(monkeypatch):
    from datetime import date

    def text(code, day):
        if code.startswith("WTZR"):
            raise OSError("no file")
        return FILE, 1_000_000, "ESA GSSC" if code.startswith("IISC") else "BKG"

    monkeypatch.setattr(signals_heard, "observation_text", text)
    monkeypatch.setattr(signals_heard, "tracked", lambda day: [("x", "GPS BIIF-3", 1, "G05"), ("y", "NVS-03", 2, None)])
    payload = signals_heard.measure(date(2026, 11, 16))
    assert [s["read"] for s in payload["stations"]].count(False) == 1
    assert payload["stations"][0]["from"] == "ESA GSSC"   # which source served each station's file
    assert payload["satellites"][0]["signals"]["L1 C/A"] == sorted(s[0] for c, s in signal_settings.STATIONS.items() if not c.startswith("WTZR"))
    assert signals_heard.summary(payload) == "1 of 2 satellites heard by 5 of 6 stations"
    json.dumps(payload)
    monkeypatch.setattr(signals_heard, "observation_text", lambda code, day: (_ for _ in ()).throw(OSError("down")))
    try:
        signals_heard.measure(date(2026, 11, 16))
    except RuntimeError as error:
        assert "no station" in str(error)
    else:
        raise AssertionError("expected a RuntimeError")


def test_each_tile_says_what_was_heard(monkeypatch):
    monkeypatch.setattr(signals_view, "read_table", lambda name: [])   # no declared list: what was heard, as it is
    monkeypatch.setattr(signals_view.dashboard_data, "signals_heard", lambda: {"satellites": [
        {"satellite": "NVS-01", "signal_id": "I10", "signals": {"S": ["IISC"], "L5": ["IISC", "MIZU"]}},
        {"satellite": "IRNSS-1D", "signal_id": "I04", "signals": {}}]})
    tags = signals_view.tile_tags("NavIC")
    assert "L5 · S tracked" in tags["NVS-01"] and "not tracked" in tags["IRNSS-1D"] and 'class="sig-tag off"' in tags["IRNSS-1D"]
    assert "IRNSS-1B" not in tags   # not in the file: no mark rather than a guess
    assert "S: IISC" in tags["NVS-01"] and "L5: IISC, MIZU" in tags["NVS-01"]   # who heard each, in its tooltip


def test_each_declared_signal_is_heard_missing_or_no_data_and_says_why():
    can = {("I", "L5"): {"IISC", "MIZU"}, ("I", "S"): {"IISC"}}
    declared = [{"name": "L5", "access": "open"}, {"name": "S", "access": "open"}, {"name": "L1", "access": "open"},
                {"name": "RS", "access": "authorized"}]
    heard = signals_view.compare(declared, {"signal_id": "I10", "signals": {"L5": ["IISC"], "X": ["MIZU"]}}, can)
    states = {signal: state for signal, state, _ in heard}
    # IISC recorded this satellite and records S from others, yet not from it: likely not sent
    assert states == {"L5": "heard", "S": "missing", "L1": "untracked", "RS": "closed", "X": "extra"}
    assert "IISC tracked this satellite" in dict((s, w) for s, _, w in heard)["S"]
    # heard by none: no data, never "missing"
    silent = signals_view.compare(declared, {"signal_id": "I04", "signals": {}}, can)
    assert {state for _, state, _ in silent} == {"unseen", "closed"}
    # MIZU records L5 but did not see the satellite; IISC saw it but records no L1 from anyone: no data either way
    elsewhere = signals_view.compare([{"name": "L5", "access": "open"}], {"signal_id": "I05", "signals": {"S": ["IISC"]}},
                                     {("I", "L5"): {"MIZU"}, ("I", "S"): {"IISC"}})
    assert elsewhere[0][1] == "untracked" and "MIZU" in elsewhere[0][2]


def test_a_tile_with_a_declared_list_shows_a_chip_per_declared_signal(monkeypatch):
    monkeypatch.setattr(signals_view.dashboard_data, "signals_heard", lambda: {"day": "2026-11-16", "stations": [
        {"name": "IISC", "place": "Bengaluru, India", "read": True}], "satellites": [
        {"satellite": "NVS-01", "signal_id": "I10", "signals": {"L5": ["IISC"]}},
        {"satellite": "IRNSS-1F", "signal_id": "I06", "signals": {"L5": ["IISC"], "S": ["IISC"]}}]})
    monkeypatch.setattr(signals_view, "read_table", lambda name: [
        {"block": "IRS-2G", "kind": "signal", "name": "L5", "access": "open", "declared_by": "NavIC SPS ICD", "note": ""},
        {"block": "IRS-2G", "kind": "signal", "name": "S", "access": "open", "declared_by": "NavIC SPS ICD", "note": ""},
        {"block": "IRS-2G", "kind": "service", "name": "Messaging service", "access": "open", "declared_by": "NavIC SPS ICD",
         "note": "one-way broadcast"}])
    monkeypatch.setattr(signals_view, "dashboard_registry_rows", lambda c: {"NVS-01": {"block": "IRS-2G"},
                                                                            "IRNSS-1F": {"block": "IRS-1G"}})
    tags = signals_view.tile_tags("NavIC")
    assert 'class="chip ok sig-link" href="#signals_NavIC" data-open="signals_NavIC">L5<' in tags["NVS-01"]
    assert 'class="chip bad sig-link"' in tags["NVS-01"] and ">S<" in tags["NVS-01"]
    assert "1 tracked · 1 not tracked where a station should have" in tags["NVS-01"]   # the tooltip counts; the section says why
    assert "L5 · S tracked" in tags["IRNSS-1F"]   # no declared list for its design: what was heard, as before


def test_the_declared_list_names_known_designs_each_row_sourced_and_never_from_a_russian_or_chinese_site():
    from urllib.parse import urlparse
    from evidence.registry_settings import REGISTRY_SATELLITES_FILE, REGISTRY_SIGNALS_DECLARED_COLUMNS, REGISTRY_SIGNALS_DECLARED_FILE
    from evidence.registry_tables import read_table
    rows = read_table(REGISTRY_SIGNALS_DECLARED_FILE)
    blocks = {row["block"] for row in read_table(REGISTRY_SATELLITES_FILE)}
    assert rows and list(rows[0]) == REGISTRY_SIGNALS_DECLARED_COLUMNS
    for row in rows:
        assert row["block"] in blocks and row["kind"] in ("signal", "service") and row["access"] in ("open", "authorized")
        host = urlparse(row["source_link"]).hostname or ""
        assert row["declared_by"] and row["source_link"].startswith("https://") and not host.endswith((".ru", ".cn")), row
    assert len({(r["block"], r["kind"], r["name"]) for r in rows}) == len(rows)   # one row per design and signal


def test_the_signals_section_is_a_bar_per_declared_signal_with_its_steps_services_and_documents(monkeypatch):
    drawn = []
    monkeypatch.setattr(signals_view.dashboard_data, "signals_heard", lambda: {"day": "2026-11-16", "stations": [
        {"name": "IISC", "place": "Bengaluru, India", "read": True}], "satellites": [
        {"satellite": "NVS-01", "signal_id": "I10", "signals": {"L5": ["IISC"]}},
        {"satellite": "IRNSS-1F", "signal_id": "I06", "signals": {"L5": ["IISC"], "S": ["IISC"]}}]})
    monkeypatch.setattr(signals_view, "read_table", lambda name: [
        {"block": "IRS-2G", "kind": "signal", "name": "L5", "access": "open", "declared_by": "Doc A", "source_link": "https://a", "note": ""},
        {"block": "IRS-2G", "kind": "signal", "name": "L1", "access": "open", "declared_by": "Doc A", "source_link": "https://a", "note": ""},
        {"block": "IRS-1G", "kind": "signal", "name": "L5", "access": "open", "declared_by": "Doc B", "source_link": "https://b", "note": ""},
        {"block": "IRS-1G", "kind": "service", "name": "Messaging", "access": "open", "declared_by": "Doc B", "source_link": "https://b",
         "note": "one-way broadcast"}])
    monkeypatch.setattr(signals_view, "dashboard_registry_rows", lambda c: {"NVS-01": {"block": "IRS-2G"},
                                                                            "IRNSS-1F": {"block": "IRS-1G"}})
    monkeypatch.setattr(signals_view.reveal, "section", lambda *args, **kwargs: drawn.append(args))
    monkeypatch.setattr(signals_view.reveal, "links", lambda: None)
    signals_view.section("NavIC")
    key, title, summary, body = drawn[0]
    assert key == "signals_NavIC" and title == "Signals: declared by the operator, tracked by IGS stations"
    # a row per signal (L5, L1, and S tracked but not declared), each a bar cut by state; no filler for a design without it
    assert body.count('class="sv-bar"') == 3 and "S: tracked, not declared on 1 satellite" in body
    assert "L5: tracked on 2 satellites" in body and "not declared for this satellite" not in body
    # how a signal comes to count as tracked: the three steps, the station read named
    assert body.count("<li>") >= 3 and "2 documents from the operator" in body and "1 IGS ground station:" in body
    assert "Messaging" in body and "one-way broadcast" in body and 'href="https://a"' in body and 'href="https://b"' in body
