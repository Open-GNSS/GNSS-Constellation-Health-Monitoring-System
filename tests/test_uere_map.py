"""scripts/uere_map.py: what the job refuses to write."""
import gzip
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import pytest
import requests
from skyfield.api import EarthSatellite, load

from data import last_good
from scripts import coverage_map, uere_map

GAP = {"satellites": [{"satellite": "NAVSTAR 64", "signal_id": "G05", "accuracy_m": 2.0}]}
SIGNALS = {"day": "2026-12-23", "satellites": [{"satellite": "NAVSTAR 64", "signal_id": "G05", "signals": {"L1 C/A": 9, "L5": 9}}]}
# the real readers: tests/conftest.py puts stand-ins in their place for every test
READ_GAP, READ_SIGNALS = uere_map.data._published_gap, uere_map.data.signals_heard


def test_no_broadcast_accuracy_rows_stops_the_job():
    # Grok review: an unreadable orbit-gap file gave {} and every satellite silently took the assumed figure
    with pytest.raises(SystemExit):
        uere_map._accuracy_dict({})
    assert uere_map._accuracy_dict({"satellites": [{"satellite": "NAVSTAR 64", "signal_id": "G05",
                                                    "accuracy_m": 2.0}]}) == {"NAVSTAR 64": ("G05", 2.0)}


def test_a_broken_first_map_falls_back_to_the_next_source(monkeypatch):
    import gzip
    from datetime import date
    from pathlib import Path
    good = gzip.compress((Path(__file__).parent / "fixtures" / "ionex_esa_rapid_2026351_india.inx").read_bytes())
    replies = iter([good[:-4], good])   # CODE cut short, then ESA whole

    class Reply:
        status_code = 200

        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

    monkeypatch.setattr(uere_map.requests, "get", lambda *a, **k: Reply(next(replies)))
    gim, name, _ = uere_map._download_ionex(date(2026, 12, 17))
    assert gim is not None and name.startswith("ESA")


def test_a_map_that_does_not_come_is_looked_for_elsewhere_then_a_day_earlier(monkeypatch):
    """25 Dec: the newest file was two days late. A site that times out and a map not out yet must not stop the job."""
    import gzip
    from datetime import date
    from pathlib import Path
    from types import SimpleNamespace
    good = gzip.compress((Path(__file__).parent / "fixtures" / "ionex_esa_rapid_2026351_india.inx").read_bytes())
    answers = [uere_map.requests.ConnectTimeout("timed out"), 404] + [404] * (2 * len(uere_map.us.IONEX_SOURCES))
    answers = answers[:len(uere_map.us.IONEX_SOURCES)] + [uere_map.requests.ConnectTimeout("timed out"), good]
    asked = []

    def get(url, **_):
        asked.append(url)
        answer = answers[len(asked) - 1]
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(status_code=answer if isinstance(answer, int) else 200, content=answer, raise_for_status=lambda: None)

    monkeypatch.setattr(uere_map.requests, "get", get)
    monkeypatch.setattr(uere_map, "broadcast_model", lambda day: ({}, {}))
    monkeypatch.setattr(uere_map.data, "orbit_gap", lambda: GAP)
    monkeypatch.setattr(uere_map.data, "signals_heard", lambda: SIGNALS)
    assert uere_map.inputs(date(2026, 12, 18))["map_day"] == date(2026, 12, 16)


def test_a_failed_write_leaves_no_half_file(tmp_path):
    out = tmp_path / "GPS.json"
    with pytest.raises(TypeError):
        uere_map._write(out, {"bad": object()})
    assert not out.exists() and not list(tmp_path.iterdir())


def test_the_day_is_tomorrow_only_from_20_utc():
    # Grok: a 07:00 run starting late (12:10 UTC) built tomorrow's file and skipped today's remake
    from datetime import datetime, timezone
    at = lambda h, m=0: datetime(2026, 12, 18, h, m, tzinfo=timezone.utc)
    assert [str(uere_map.file_day(at(h, m))) for h, m in ((7, 0), (12, 10), (19, 59), (20, 0), (23, 30))] == \
        ["2026-12-18", "2026-12-18", "2026-12-18", "2026-12-19", "2026-12-19"]


# Real header lines of DLR's merged navigation file for 23 Dec 2026 (BRDM00DLR_S_20263570000_01D_MN.rnx, BKG), lines 2,
# 6-14, 25 and 26. IGS's file for that day was still not out on 25 Dec 06:23 UTC.
DLR_HEADER = """\
BCEmerge            congo               20261224 025404 GMT PGM / RUN BY / DATE 
GPSA   8.3819e-09 -1.4901e-08 -5.9605e-08  1.1921e-07       IONOSPHERIC CORR    
GPSB   9.4208e+04 -1.3107e+05 -1.3107e+05  8.5197e+05       IONOSPHERIC CORR    
GAL    6.8500e+01  7.4219e-02 -2.4414e-04                   IONOSPHERIC CORR    
BDSA   3.3528e-08  6.7055e-08 -1.0133e-06  1.6093e-06       IONOSPHERIC CORR    
BDSB   1.1878e+05  3.2768e+04  7.8643e+05 -7.8643e+05       IONOSPHERIC CORR    
QZSA  -2.4214e-08 -9.5367e-07 -6.4969e-06 -7.6294e-06       IONOSPHERIC CORR    
QZSB   1.2902e+05  1.2124e+06  8.0609e+06  2.4248e+06       IONOSPHERIC CORR    
IRNA   3.2596e-08 -3.7253e-08 -1.3113e-06 -2.8014e-06       IONOSPHERIC CORR    
IRNB   2.0070e+05 -2.0808e+06  8.3231e+06  8.3231e+06       IONOSPHERIC CORR    
    18    18  1929     7                                    LEAP SECONDS        
                                                            END OF HEADER       
"""
# and of IGS's for 22 Dec (BRDC00IGS_R_20263560000_01D_MN.rnx, BKG), its stamp set after the day under test
IGS_HEADER = """\
MergeMNfile.tcl     IGS                 20261224 173506 GMT PGM / RUN BY / DATE
GPSA   8.3819D-09 -1.4901D-08 -5.9605D-08  1.1921D-07       IONOSPHERIC CORR
GPSB   9.4208D+04 -1.3107D+05 -1.3107D+05  8.5197D+05       IONOSPHERIC CORR
GAL    7.8000D+01  1.0547D-01 -3.2349D-03                   IONOSPHERIC CORR
QZSA   1.6764D-08  1.4901D-08 -2.9802D-07 -5.9605D-07       IONOSPHERIC CORR
QZSB   1.2698D+05  9.8304D+04 -1.3107D+05  3.3423D+06       IONOSPHERIC CORR
    18    18  1929     7                                    LEAP SECONDS
                                                            END OF HEADER
"""
IGS_FILE, DLR_FILE = "BRDC00IGS_R_20263570000_01D_MN.rnx", "BRDM00DLR_S_20263570000_01D_MN.rnx"


def _inputs(monkeypatch, tmp_path, serve):
    """uere_map.inputs for 24 Dec 2026 (map day 23 Dec), each address answered by serve(address): text, or None for no
    such file. Returns (a call that runs it, the addresses asked)."""
    import gzip
    from datetime import date
    org, asked = uere_map.org, []

    def get(address, timeout=60):
        asked.append(address)
        text = serve(address)
        return None if text is None else gzip.compress(text.encode())

    monkeypatch.setattr(org, "SAVED", tmp_path)
    monkeypatch.setattr(org, "_UNREACHABLE", set())
    monkeypatch.setattr(org, "_get", get)
    monkeypatch.setattr(uere_map, "_download_ionex", lambda day: ({}, "CODE", "x.INX.gz"))
    monkeypatch.setattr(uere_map.data, "orbit_gap", lambda: GAP)
    monkeypatch.setattr(uere_map.data, "signals_heard", lambda: SIGNALS)
    return lambda: uere_map.inputs(date(2026, 12, 24)), asked


def test_dlrs_file_gives_the_broadcast_model_and_igss_is_not_asked_for(monkeypatch, tmp_path):
    # 24-25 Dec 2026: six runs of both maps failed, IGS's 23 Dec file at neither source, DLR's out since 24 Dec 02:59
    run, asked = _inputs(monkeypatch, tmp_path, lambda address: DLR_HEADER if DLR_FILE in address else IGS_HEADER)
    got = run()
    assert got["sources"]["broadcast_model"] == {"file": DLR_FILE, "day": "2026-12-23", "source": "BKG"}
    assert got["coeffs"]["GPSA"] == pytest.approx([8.3819e-09, -1.4901e-08, -5.9605e-08, 1.1921e-07])
    assert got["coeffs"]["GPSB"] == pytest.approx([94208.0, -131070.0, -131070.0, 851970.0])
    assert got["coeffs"]["leap_seconds"] == 18
    assert len(asked) == 1
    assert not list(tmp_path.glob("*.json"))   # never saved where the RINEX check would read it as IGS's


def _without_gps_lines(header):
    """DLR's files for 11 and 15 Dec 2026 came like this: GAL, BDS, QZS and IRN lines, none for GPS."""
    return "".join(line for line in header.splitlines(keepends=True) if not line.startswith("GPS"))


@pytest.mark.parametrize("dlr", [
    None, _without_gps_lines(DLR_HEADER), DLR_HEADER.replace("20261224 025404", "20261223 145404"),
    DLR_HEADER.replace("LEAP SECONDS", "COMMENT     "), DLR_HEADER.replace(" 8.3819e-09", " **********")],
    ids=["not out", "no GPS lines", "made before the day ended", "no leap seconds", "unreadable number"])
def test_igss_file_is_read_when_dlrs_cannot_be_used(monkeypatch, tmp_path, dlr):
    run, asked = _inputs(monkeypatch, tmp_path, lambda address: (
        dlr if DLR_FILE in address else IGS_HEADER if "gssc.esa.int" in address else None))
    got = run()
    assert got["sources"]["broadcast_model"] == {"file": IGS_FILE, "day": "2026-12-23", "source": "ESA GSSC"}
    assert got["coeffs"]["GPSB"] == pytest.approx([94208.0, -131070.0, -131070.0, 851970.0])
    assert [DLR_FILE in address for address in asked] == [True, True, False, False]   # DLR's at both sources first


def test_an_early_dlr_copy_is_passed_over_for_the_next_source(monkeypatch, tmp_path):
    early = DLR_HEADER.replace("20261224 025404", "20261223 145404")
    run, _ = _inputs(monkeypatch, tmp_path, lambda address: (
        IGS_HEADER if DLR_FILE not in address else DLR_HEADER if "gssc.esa.int" in address else early))
    assert run()["sources"]["broadcast_model"] == {"file": DLR_FILE, "day": "2026-12-23", "source": "ESA GSSC"}


@pytest.mark.parametrize("dlr", [DLR_HEADER, None], ids=["DLR's file", "IGS's file"])
def test_qzss_takes_gpss_coefficients_from_either_file(monkeypatch, tmp_path, dlr):
    # both files carry QZSA/QZSB lines, neither fit for the maps (ui/uere_settings.py IONO_MODEL)
    run, _ = _inputs(monkeypatch, tmp_path, lambda address: dlr if DLR_FILE in address else IGS_HEADER)
    coeffs = run()["coeffs"]
    assert "QZSA" in coeffs
    assert uere_map.um.iono_model("J", coeffs) == "klobuchar-gps"
    assert uere_map.um.iono_model("E", coeffs) == "nequick-g"   # both files carry Galileo's own line, too


def test_with_neither_file_the_job_stops_and_names_both(monkeypatch, tmp_path):
    run, asked = _inputs(monkeypatch, tmp_path, lambda address: None)
    with pytest.raises(SystemExit) as stopped:
        run()
    said = str(stopped.value)
    assert IGS_FILE in said and DLR_FILE in said and "nothing written" in said
    assert said.count(" BKG: no such file yet") == said.count("ESA GSSC: no such file yet") == 2 and len(asked) == 5


def test_with_no_gps_lines_in_either_file_the_job_stops_and_says_so(monkeypatch, tmp_path):
    run, _ = _inputs(monkeypatch, tmp_path, lambda address: _without_gps_lines(
        DLR_HEADER if DLR_FILE in address else IGS_HEADER))
    with pytest.raises(SystemExit, match="nothing written") as stopped:
        run()
    assert str(stopped.value).count("no GPSA, GPSB in its header") == 3   # DLR's twice, IGS's once


@pytest.fixture
def almanac(monkeypatch):
    """Answers for the two files of the Almanac's the maps need, each a list with one answer per try, the last one repeated:
    a payload, a status code, or an exception. Also "asked" (the files asked for) and "waits" (the seconds waited)."""
    says = {"orbit_gap": [GAP], "signals_heard": [SIGNALS], "asked": [], "waits": []}

    def packed(name):
        return gzip.compress(json.dumps(next((said for said in says[name] if isinstance(said, dict)), {})).encode(), mtime=0)

    def get(url, timeout, **_):
        reply = requests.Response()
        reply.status_code, reply.url = 200, url
        if url.endswith("/v1/files"):
            shas = {name: hashlib.sha256(packed(name)).hexdigest() for name in ("orbit_gap", "signals_heard")}
            reply._content = json.dumps({"schema": "almanac-files/1", "files": [
                {"name": name, "day": None, "sha256": sha, "key": f"files/{name}/current/{sha}.json.gz"}
                for name, sha in shas.items()]}).encode()
            return reply
        name = url.split("/files/")[1].split("/")[0]
        says["asked"].append(name)
        answer = says[name].pop(0) if len(says[name]) > 1 else says[name][0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            reply.status_code = answer
        reply._content = packed(name)
        return reply

    last_good.clear()
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(uere_map.data, "orbit_gap", READ_GAP)
    monkeypatch.setattr(uere_map.data, "signals_heard", READ_SIGNALS)
    monkeypatch.setattr(uere_map.time, "sleep", says["waits"].append)
    monkeypatch.setattr(uere_map, "_download_ionex", lambda day: ({}, "CODE", "x.INX.gz"))
    monkeypatch.setattr(uere_map, "broadcast_model", lambda day: ({}, {}))
    monkeypatch.setattr(uere_map.data, "refresh", lambda: None)
    monkeypatch.setattr(uere_map.data, "load", lambda name: {"history": []})
    monkeypatch.setattr(uere_map.almanac_snapshot, "read", lambda **_: {"snapshot": {"version": 1}})
    yield says
    last_good.clear()


def _run(job, monkeypatch, out):
    """The job's main() for 24 Dec 2026, everything after its inputs answered by stand-ins."""
    monkeypatch.setattr(uere_map.cd, "counted", lambda *_: [])
    monkeypatch.setattr(uere_map.cd, "others_in_service", lambda *_: ({}, []))
    monkeypatch.setattr(uere_map.gd, "satellites_from_history", lambda *_: {"NAVSTAR 64": None})
    monkeypatch.setattr(uere_map.uere_data, "build", lambda *_, **__: {"made": "now"})
    monkeypatch.setattr(coverage_map.cd, "build", lambda *_, **__: {"made": "now"})
    monkeypatch.setattr(coverage_map.cd, "build_fine", lambda *_, **__: {"made": "now"})
    monkeypatch.setattr(sys, "argv", ["job", "--out-dir", str(out), "--day", "2026-12-24"])
    job.main()


@pytest.mark.parametrize("job", [uere_map, coverage_map], ids=["UERE map", "Coverage map"])
@pytest.mark.parametrize("file", ["orbit_gap", "signals_heard"])
def test_a_file_refused_once_is_asked_for_again_and_the_map_is_written(monkeypatch, tmp_path, almanac, job, file):
    # 25 Dec 2026, 18:30 and 18:31 UTC: two runs stopped at one refused download; the next, two minutes later, did not
    almanac[file].insert(0, 429)
    _run(job, monkeypatch, tmp_path)
    assert (tmp_path / "GPS-2026-12-24.json").exists()
    assert almanac["waits"] == [20]
    assert sorted(almanac["asked"]) == sorted(["orbit_gap", "signals_heard", file])   # the one held is not asked again


@pytest.mark.parametrize("job", [uere_map, coverage_map], ids=["UERE map", "Coverage map"])
@pytest.mark.parametrize("file, words", [("orbit_gap", "orbit-gap file"), ("signals_heard", "signals file")])
@pytest.mark.parametrize("answer, reason", [(429, "429 Client Error"), (requests.ReadTimeout("Read timed out."), "Read timed out.")],
                         ids=["refused", "no answer"])
def test_a_file_refused_three_times_stops_the_job_and_the_reason_is_named(monkeypatch, tmp_path, almanac, job, file, words,
                                                                          answer, reason):
    almanac[file] = [answer]
    with pytest.raises(SystemExit) as stopped:
        _run(job, monkeypatch, tmp_path)
    said = str(stopped.value)
    assert words in said and file in said and reason in said and "nothing written" in said
    assert almanac["waits"] == [20, 60] and almanac["asked"].count(file) == 3
    assert not list(tmp_path.glob("*.json"))


@pytest.mark.parametrize("file", ["orbit_gap", "signals_heard"])
def test_a_file_that_names_no_satellite_stops_the_job(almanac, file):
    almanac[file] = [{"day": "2026-12-23", "satellites": []}]
    with pytest.raises(SystemExit, match="nothing written"):
        uere_map.inputs(date(2026, 12, 24))


LINES = ("1 24876U 97035A   26357.50000000  .00000012  00000-0  00000-0 0  9995",
         "2 24876  55.9107 119.1234 0094321  55.1234 305.7654  2.00562345215432")


def test_what_the_maps_were_made_from_is_written_apart_whole_and_by_catalogue_number(monkeypatch, tmp_path, almanac):
    out, kept = tmp_path / "maps", tmp_path / "inputs"
    satellite = EarthSatellite(*LINES, "NAVSTAR 64", load.timescale(builtin=True))
    monkeypatch.setattr(uere_map, "_download_ionex", lambda day: ({"text": "the map's own text"}, "CODE", "x.INX.gz"))
    monkeypatch.setattr(uere_map, "broadcast_model", lambda day: ({"GPSA": [1.0, 2.0]}, {}))
    monkeypatch.setattr(uere_map.cd, "counted", lambda result, name, reading: [name])
    monkeypatch.setattr(uere_map.cd, "others_in_service", lambda *_: ({}, ["QZSS"]))
    monkeypatch.setattr(uere_map.gd, "satellites_from_history", lambda history, names: {"NAVSTAR 64": satellite} if names == ["GPS"] else {})
    monkeypatch.setattr(uere_map.uere_data, "build", lambda *_, **__: {"made": "now"})
    monkeypatch.setattr(sys, "argv", ["job", "--out-dir", str(out), "--day", "2026-12-24", "--inputs-dir", str(kept)])
    uere_map.main()
    assert [path.name for path in out.iterdir()] == ["GPS-2026-12-24.json"]   # what is published: not one word of the inputs
    [file] = kept.iterdir()
    assert file.name == "uere-inputs-2026-12-24.json"
    said = json.loads(file.read_text())
    assert said["ionosphere_map"] == "the map's own text" and said["broadcast_coefficients"] == {"GPSA": [1.0, 2.0]}
    assert said["almanac_snapshot"] == 1 and said["sources"]["signals_day"] == SIGNALS["day"]
    assert said["missing"]["GPS"] == ["QZSS"]
    row = said["satellites"].pop("24876")
    assert not said["satellites"] and "NAVSTAR" not in file.read_text()
    assert {key: row[key] for key in ("constellation", "signal_id", "accuracy_m", "dual_frequency")} == {
        "constellation": "GPS", "signal_id": "G05", "accuracy_m": 2.0, "dual_frequency": True}
    when = load.timescale(builtin=True).utc(2026, 12, 24, 6)
    again = EarthSatellite(*row["orbit"], "", load.timescale(builtin=True))
    assert list(again.at(when).position.km) == list(satellite.at(when).position.km)   # the same orbit to the last digit


def test_the_orbits_kept_are_the_ones_every_map_counted(monkeypatch, tmp_path, almanac):
    """A record that turns two days old during the run gives way to a fitted one: the next load then answers another orbit.
    And a constellation whose own load failed may still be counted in the maps after it."""
    asked, used = [], []

    def answer(name):
        asked.append(name)
        if name == next(iter(uere_map.gs.PLACES)) and asked.count(name) == 1:
            raise ValueError("not read")
        return {"history": (name, asked.count(name)), "set_aside": [], "moving": {}}

    def orbit(history, names):
        name, time_asked = history
        number = 10000 * (list(uere_map.data.SATELLITES).index(name) + 1) + time_asked
        lines = [f"{line[:2]}{number}{line[7:]}" for line in LINES]
        return {f"{name} 1": EarthSatellite(*lines, f"{name} 1", load.timescale(builtin=True))}

    monkeypatch.setattr(uere_map.data, "load", answer)
    monkeypatch.setattr(uere_map.cd, "counted", lambda *_: [])
    monkeypatch.setattr(uere_map.gd, "satellites_from_history", orbit)
    monkeypatch.setattr(uere_map.uere_data, "build", lambda name, own, others, *_, **__: used.extend(
        satellite.model.satnum for found in (own, *others.values()) for satellite in found.values()) or {"made": "now"})
    monkeypatch.setattr(uere_map, "_download_ionex", lambda day: ({"text": "map"}, "CODE", "x.INX.gz"))
    monkeypatch.setattr(sys, "argv", ["job", "--out-dir", str(tmp_path / "maps"), "--day", "2026-12-24", "--inputs-dir", str(tmp_path / "inputs")])
    uere_map.main()
    [file] = (tmp_path / "inputs").iterdir()
    assert set(json.loads(file.read_text())["satellites"]) == {str(number) for number in used}
    assert len(used) > len(set(used))   # the same satellites, counted in map after map


def test_the_job_never_publishes_what_the_maps_were_made_from():
    workflow = (Path(uere_map.__file__).parent.parent / ".github/workflows/uere-map.yml").read_text()
    uses = [line.strip() for line in workflow.splitlines() if "/uere-inputs" in line]
    assert len(uses) == 2 and "scripts/uere_map.py" in uses[0]
    assert uses[1] == 'run: python -m almanac.files "$RUNNER_TEMP/uere-inputs" --keep'


@pytest.mark.parametrize("trouble", ["contents", "folder"])
def test_inputs_that_cannot_be_written_do_not_take_the_maps_with_them(monkeypatch, tmp_path, almanac, capsys, trouble):
    if trouble == "folder":
        (tmp_path / "inputs").write_text("a file stands where the folder should")
    else:
        monkeypatch.setattr(uere_map, "made_from", lambda *_: 1 / 0)
    monkeypatch.setattr(sys, "exit", lambda code=0: pytest.fail(f"stopped: {code}"))
    argv = ["job", "--out-dir", str(tmp_path / "maps"), "--day", "2026-12-24", "--inputs-dir", str(tmp_path / "inputs")]
    monkeypatch.setattr(uere_map.argparse.ArgumentParser, "parse_args", lambda self, real=uere_map.argparse.ArgumentParser.parse_args: real(self, argv[1:]))
    _run(uere_map, monkeypatch, tmp_path / "maps")
    assert (tmp_path / "maps" / "GPS-2026-12-24.json").exists() and not list(tmp_path.glob("inputs/*"))
    assert "::error::" in capsys.readouterr().out
