"""GSC constellation status: parse, assertions, decider and writer integration."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
import requests

from almanac import decider, gsc, risk, settings, status
from scripts import almanac_status as script

FIXTURES = Path(__file__).parent / "fixtures" / "gsc"
PAGE = FIXTURES / "constellation-information.html"
AT = "2026-12-18T12:00:00Z"
DAY = "2026-12-15"


def _page():
    return PAGE.read_bytes()


def test_parse_fixture_table():
    rows = gsc.parse_table(_page())
    assert len(rows) == 32
    by_name = {row["name"]: row for row in rows}
    for name, nagu in (("GSAT0209", "2026048"), ("GSAT0210", "2023048"), ("GSAT0204", "2017045"),
                       ("GSAT0201", "2021008"), ("GSAT0202", "2021008")):
        assert by_name[name]["value"] == "not usable"
        assert by_name[name]["nagu"] == nagu
    assert by_name["GSAT0101"]["value"] == "in service"
    assert by_name["GSAT0101"]["nagu"] == ""


@pytest.mark.parametrize("nagu, start", [
    ("2026048", "2026-11-17T14:01:00Z"),
    ("2023048", "2023-09-05T00:00:00Z"),
    ("2017045", "2017-12-08T07:30:00Z"),
    ("2021008", "2021-02-18T09:30:00Z"),
])
def test_notice_start_fixture(nagu, start):
    name = {"2026048": "GSAT0209", "2023048": "GSAT0210", "2017045": "GSAT0204", "2021008": "GSAT0201"}[nagu]
    text = (FIXTURES / f"nagu-{nagu}.txt").read_bytes()
    assert gsc.notice_start(text, nagu, name) == start


def test_refuse_unknown_status_word():
    raw = _page().replace(b"NOT USABLE", b"MARGINAL", 1)
    with pytest.raises(ValueError, match="unknown status"):
        gsc.parse_table(raw)


def test_refuse_changed_header():
    raw = _page().replace(b"Satellite Name", b"Spacecraft Name")
    with pytest.raises(ValueError, match="no matching table"):
        gsc.parse_table(raw)


def test_refuse_duplicate_row():
    rows = gsc.parse_table(_page())
    duplicate = copy.deepcopy(rows[0])
    raw = _page()  # inject duplicate by re-parsing won't work; append duplicate row in HTML
    text = raw.decode()
    extra = text.replace("</tbody>", f"<tr><td>{duplicate['name']}</td><td>{duplicate['sv_id']}</td>"
                                   "<td>RAFS</td><td>USABLE</td><td></td><td></td><td></td></tr></tbody>")
    with pytest.raises(ValueError, match="duplicate"):
        gsc.parse_table(extra.encode())


def test_notice_start_refuses_another_notice_and_leaves_an_undated_one_to_the_read_time():
    text = (FIXTURES / "nagu-2023048.txt").read_bytes()
    with pytest.raises(ValueError, match="not that notice"):
        gsc.notice_start(text, "2026048", "GSAT0210")
    assert gsc.notice_start(text, "2023048", "GSAT0209") is None   # names another satellite: no date for this one
    assert gsc.notice_start(text.replace(b"2023-09-05 00:00", b"N/A"), "2023048", "GSAT0210") is None
    assert gsc.notice_start(text.replace(b"SATELLITE AFFECTED: GSAT0210", b"SATELLITE AFFECTED: ALL"),
                            "2023048", "GSAT0210") is None


def test_an_undated_notice_still_gives_the_status_dated_from_the_read_time():
    gsc_rows = _gsc_input()
    for row in gsc_rows["rows"]:
        if row["name"] == "GSAT0210":
            row["start"] = None
    rows, decisions, _ = _decide(_inputs([{"svn": "E210", "dashboard_name": "GSAT0210"}], [], gsc_rows))
    assert decisions[settings.STATUS_KIND]["value"] == "not usable"
    assert decisions[settings.STATUS_KIND]["valid_from"] == AT
    assert "nagu=2023048" in rows[0]["evidence"] and "nagu_start=not stated for this satellite" in rows[0]["evidence"]


def _gsc_input():
    rows = gsc.parse_table(_page())
    digest = hashlib.sha256(_page()).hexdigest()
    for row in rows:
        if row["nagu"]:
            row["start"] = gsc.notice_start((FIXTURES / f"nagu-{row['nagu']}.txt").read_bytes(),
                                            row["nagu"], row["name"])
        else:
            row["start"] = None
    return {"rows": rows, "read_at": AT, "sha256": digest}


def _gap(satellites):
    return json.dumps({"day": DAY, "satellites": satellites}).encode()


def _inputs(dashboard, gap_satellites, gsc_rows=None):
    data = {"dashboard_rows": dashboard, "left_out_rows": [], "satellites_rows": [], "catalogue_rows": [],
            "registry_commit_time": AT, "observed_at": AT, "commissioning": {},
            "orbit_gap_bytes": _gap(gap_satellites)}
    if gsc_rows is not None:
        data["gsc"] = gsc_rows
    return data


def _decide(data):
    rows = status.assertions(data)
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES,
               "tracked": [row["svn"] for row in data["dashboard_rows"]], "observed_at": AT}
    indexed = [{**row, "id": index} for index, row in enumerate(rows, 1)]
    decisions = decider.decide(indexed, {}, context)
    return rows, {row["kind"]: row for row in decisions}, indexed


def test_gsc_decides_galileo_without_broadcast():
    gsc_rows = _gsc_input()
    for svn, name, start in (("E210", "GSAT0210", "2023-09-05T00:00:00Z"), ("E204", "GSAT0204", "2017-12-08T07:30:00Z")):
        _, decisions, _ = _decide(_inputs([{"svn": svn, "dashboard_name": name}], [], gsc_rows))
        assert decisions[settings.STATUS_KIND]["value"] == "not usable"
        assert decisions[settings.STATUS_KIND]["rule"] == "rule_2_operator_status"
        assert decisions[settings.STATUS_KIND]["valid_from"] == start


def test_gsc_beats_broadcast_and_usable_wins():
    gsc_rows = _gsc_input()
    data = _inputs([{"svn": "E209", "dashboard_name": "GSAT0209"}],
                   [{"satellite": "GSAT0209", "health": 130}], gsc_rows)
    _, decisions, indexed = _decide(data)
    assert decisions[settings.STATUS_KIND]["value"] == "not usable"
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_2_operator_status"
    by_id = {row["id"]: row for row in indexed}
    for inp in decisions[settings.STATUS_KIND]["inputs"]:
        if by_id[inp["assertion"]]["source"] == settings.BROADCAST_SOURCE:
            assert inp["role"] == "beat"
            assert inp["why"].startswith("Outranked by rule_2_operator_status")

    data = _inputs([{"svn": "E211", "dashboard_name": "GSAT0211"}],
                   [{"satellite": "GSAT0211", "health": 130}], gsc_rows)
    _, decisions, _ = _decide(data)
    assert decisions[settings.STATUS_KIND]["value"] == "in service"
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_2_operator_status"


def test_galileo_not_in_gsc_table_uses_broadcast():
    gsc_rows = _gsc_input()
    data = _inputs([{"svn": "E040", "dashboard_name": "GSAT0240"}],
                   [{"satellite": "GSAT0240", "health": 0}], gsc_rows)
    _, decisions, _ = _decide(data)
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_3_broadcast_health"


def test_risk_s1_not_yet_confirmed_for_gsc_only_not_usable():
    data = {
        "snapshot": {"version": 42, "published_at": AT,
                     "satellites": [{"svn": "E210", "constellation": "E", "slot": "E/2/B05"}],
                     "slots": [{"id": "E/2/B05", "plane": "E/2"}],
                     "planes": [{"id": "E/2", "constellation": "E", "name": "2"}],
                     "constellations": [{"id": "E", "name": "Galileo"}],
                     "decisions": [{"entity": "E210", "kind": "operating_status", "value": "not usable",
                                    "inputs": [{"role": "won", "value": "not usable",
                                                "source": {"origin": "operator"}}]}]},
        "snapshot_sha256": "a" * 64,
        "dashboard_rows": [{"svn": "E210", "dashboard_name": "GSAT0210"}],
        "satellites_rows": [{"svn": "E210", "constellation": "Galileo", "block": "GAL-2", "plane": "2",
                             "slot": "B05", "signal_id_now": "E01", "catalogue_no": "41550",
                             "note": "Launched 2016-05-24"}],
        "design_life_rows": [{"block": "GAL-2", "years": "12", "source": "EUSPA", "url": "https://example.test",
                              "other_years": "", "other_source": ""}],
        "budget_rows": [], "satcat_rows": [], "orbit_rows": [],
        "orbit_source": {"name": "orbit-data/latest_gnss.json", "sha256": "b" * 64},
        "satcat_sources": [],
    }
    from tests.test_almanac_risk import told
    row = {r["entity"]: r for r in risk.assertions(told(data))}["E210"]
    assert row["value"] == "out of service"
    findings = json.loads(row["evidence"])["findings"]
    assert any(f["rule"] == "S1" and "not yet confirmed" in f["says"] for f in findings)


def test_read_gsc_fetches_notices(monkeypatch):
    calls = []

    def get(url, timeout=None, headers=None):
        calls.append(url)
        if url == settings.GSC_STATUS_URL:
            return type("R", (), {"raise_for_status": lambda self: None, "content": _page()})()
        number = url.rsplit("_", 1)[-1].replace(".txt", "")
        return type("R", (), {"raise_for_status": lambda self: None,
                               "content": (FIXTURES / f"nagu-{number}.txt").read_bytes()})()

    out = script.read_gsc(get=get)
    assert len(out["rows"]) == 32
    assert len([u for u in calls if "NAGU_" in u]) == 5


def test_read_gsc_http_error_raises():
    class Bad:
        def raise_for_status(self):
            raise requests.HTTPError("500")

        content = b""

    with pytest.raises(script.SourceReadError):
        script.read_gsc(get=lambda *a, **k: Bad())


def test_build_skips_outbox_when_gsc_unreadable(monkeypatch, tmp_path):
    monkeypatch.setattr(script, "_git", lambda *args: AT if "log" in args else "sha")
    monkeypatch.setattr(script, "read_inputs", lambda *a, **k: (_ for _ in ()).throw(
        script.SourceReadError("gsc-europa.eu constellation status", "bad")))
    outbox = tmp_path / "out"
    outbox.mkdir()
    with pytest.raises(SystemExit):
        script.main(["build", "--outbox", str(outbox)])
    assert not any((outbox / settings.OUTBOX).glob("*.json")) if (outbox / settings.OUTBOX).exists() else True

def test_a_notice_dates_the_status_but_never_ahead_of_the_read():
    gsc_rows = _gsc_input()
    for row in gsc_rows["rows"]:
        if row["name"] == "GSAT0211":   # usable, with a planned outage notice that starts tomorrow
            row.update({"nagu": "2026050", "nagu_type": "PLN_OUTAGE", "start": "2026-12-19T08:00:00Z"})
        if row["name"] == "GSAT0209":   # not usable, but its notice starts after the read (refused by the write API)
            row["start"] = "2026-12-19T08:00:00Z"
        if row["name"] == "GSAT0212":   # usable since a notice that has started
            row.update({"nagu": "2026049", "nagu_type": "USABLE", "start": "2026-12-01T00:00:00Z"})
    rows, _, _ = _decide(_inputs([{"svn": "E211", "dashboard_name": "GSAT0211"},
                                  {"svn": "E209", "dashboard_name": "GSAT0209"},
                                  {"svn": "E212", "dashboard_name": "GSAT0212"}], [], gsc_rows))
    dated = {row["entity"]: row for row in rows}
    for svn in ("E211", "E209"):
        assert dated[svn]["valid_from"] == AT <= dated[svn]["observed_at"]
        assert "nagu_start=2026-12-19T08:00:00Z" in dated[svn]["evidence"]
    assert dated["E212"]["valid_from"] == "2026-12-01T00:00:00Z"


def test_a_notice_read_later_that_dates_the_same_status_earlier_renews_the_decision():
    undated = _gsc_input()
    for row in undated["rows"]:
        if row["name"] == "GSAT0210":
            row["start"] = None
    dash = [{"svn": "E210", "dashboard_name": "GSAT0210"}]
    _, first, _ = _decide(_inputs(dash, [], undated))
    current = {settings.STATUS_KIND: {"E210": {**first[settings.STATUS_KIND], "id": 7}}}
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "tracked": ["E210"], "observed_at": AT}
    rows = status.assertions(_inputs(dash, [], _gsc_input()))
    again = [d for d in decider.decide([{**r, "id": i} for i, r in enumerate(rows, 1)], current, context)
             if d["kind"] == settings.STATUS_KIND]
    assert again and again[0]["valid_from"] == "2023-09-05T00:00:00Z" and again[0]["supersedes"] == 7
    # the same date again, or a later one, keeps the decision
    current = {settings.STATUS_KIND: {"E210": {**again[0], "id": 8}}}
    assert not [d for d in decider.decide([{**r, "id": i} for i, r in enumerate(rows, 1)], current, context)
                if d["kind"] == settings.STATUS_KIND]
    later = status.assertions(_inputs(dash, [], undated))
    assert not [d for d in decider.decide([{**r, "id": i} for i, r in enumerate(later, 1)], current, context)
                if d["kind"] == settings.STATUS_KIND]
