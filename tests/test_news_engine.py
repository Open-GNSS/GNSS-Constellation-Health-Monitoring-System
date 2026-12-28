"""The news engine's figures and its console page: read from the record, private, and corrected by a person's reading."""
import json
from datetime import datetime, timezone

import pytest
import requests
import streamlit as st

from console import common
from evidence import news_engine, news_reader
from evidence import news_reader_settings as rs
from evidence.news import latest_news
from test_console import SECRETS, fresh_reading, run, segmented_controls_rerun, signed_in, text  # noqa: F401
from test_news_reader import form, keys, one, raw  # noqa: F401

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)
KEYS = {**SECRETS, "almanac": {"news_token": "s3cret-news"}}


def row(n, outcome="passed", group="background", rules_group="background", **values):
    told = outcome != "failed"
    return {"id": n, "run_id": 1, "item_address": f"https://a.example/{n}", "text_sha256": f"{n:064x}", "constellation": "NavIC" if told else None,
            "constellation_words": None, "kind": "other" if told else None, "kind_words": None, "news_group": group if told else None,
            "item_use": "page" if told else None, "rocket": None, "satellites": None, "outcome": outcome,
            "reason": None if outcome == "passed" else f"why {n}", "model": rs.MODEL, "prompt_version": "p-1", "tokens_in": 600, "tokens_cached": 0,
            "tokens_out": 50, "cost_usd": 0.0002, "duration_ms": 900, "read_at": "2026-10-20T09:00:00Z",
            "rules_answer": json.dumps({"constellations": ["NavIC"], "kind": "other", "group": rules_group}), **values}


ROWS = [row(1), row(2, rules_group="plans and policy"), row(3, "held"), row(4, "turned down"), row(5, "failed", duration_ms=4000)]


def test_each_models_figures_come_from_its_own_rows_and_a_persons_readings():
    wrong = news_engine.person_reading(ROWS[0], "GPS", "other", "background", "A", NOW)
    right = news_engine.person_reading(ROWS[1], "NavIC", "other", "background", "A", NOW)
    rows = ROWS + [{**wrong, "id": 6, "run_id": 2}, {**right, "id": 7, "run_id": 2}, row(8, model="other", read_at="2026-10-19T00:00:00Z")]

    newest, other = news_engine.performance(rows, rows)
    assert (newest["model"], newest["asked"], newest["answered"], newest["passed"], newest["held"], newest["turned down"], newest["failed"]) == (
        rs.MODEL, 5, 4, 2, 1, 1, 1)
    assert (newest["checked"], newest["wrong"], newest["usual_ms"], newest["slowest_ms"]) == (2, 1, 900, 4000)
    assert newest["cost"] == pytest.approx(0.001) and newest["per_100"] == pytest.approx(0.025) and other["model"] == "other"
    assert news_engine.month_cost(rows, NOW) == pytest.approx(0.0012)
    assert len(news_engine.since(rows, 1, NOW)) == 7


def test_each_week_has_its_own_figures_newest_first():
    rows = [row(1, read_at="2026-10-18T23:59:59Z"), row(2, "turned down", read_at="2026-10-19T00:00:00Z"), row(3), row(4, model="other"),
            {**news_engine.person_reading(row(3), "GPS", "other", "background", "A", NOW), "id": 5}]
    weeks = [(f"{monday}", one["model"], one["answered"], one["turned down"], one["wrong"]) for monday, one in news_engine.weekly(rows)]
    assert sorted(weeks[:2]) == sorted([("2026-10-19", rs.MODEL, 2, 1, 1), ("2026-10-19", "other", 1, 0, 0)])
    assert weeks[2:] == [("2026-10-12", rs.MODEL, 1, 0, 0)]


def test_held_items_come_first_then_those_where_the_model_and_our_keyword_rules_differ():
    assert [(r["id"], r["why"]) for r in news_engine.to_look_at(ROWS)] == [(3, "why 3"), (2, "Plans and policy")]
    read = {**news_engine.person_reading(ROWS[2], "none", "other", "background", "A", NOW), "id": 9}
    assert [r["id"] for r in news_engine.to_look_at([*ROWS, read])] == [2]


def test_a_limit_that_is_reached_says_what_it_means(monkeypatch):
    assert {tone for *_, tone, _ in news_engine.limits(ROWS, NOW)} == {"ok"}
    monkeypatch.setattr(rs, "DAY_COST_USD", 0.0005)
    monkeypatch.setattr(rs, "TURNED_DOWN_FROM", 4)
    assert [tone for *_, tone, _ in news_engine.limits(ROWS, NOW)] == ["bad", "bad"]


def test_an_item_listed_under_the_same_constellations_as_our_keyword_rules_say_needs_no_look():
    title = "GPS, GLONASS, and Galileo jamming"
    row = {**one(title, form("GPS", words="GPS, GLONASS, and Galileo", group="affects service now")), "id": 1}
    assert news_engine.differs({**row, "rules_answer": json.dumps({"constellations": ["GPS", "GLONASS", "Galileo"], "group": "affects service now"})}) == ""
    assert "GPS" in news_engine.differs({**row, "rules_answer": json.dumps({"constellations": ["GPS"], "group": "affects service now"})})


def test_a_wrong_extra_constellation_counts_against_the_model():
    row = {**one("NavIC, India's rival to GPS", form("NavIC", words="NavIC, GPS")), "id": 1}
    for also, wrong in (((), 1), (("GPS",), 0)):
        mine = {**news_engine.person_reading(row, "NavIC", row["kind"], row["news_group"], "A", NOW, also=also), "id": 2}
        assert news_engine.performance([row], [row, mine])[0]["wrong"] == wrong


def test_a_persons_reading_decides_the_page_whatever_a_model_says_later():
    item = raw("NavIC satellite explained")
    model = {**one(item["title"], form(kind_words="explained")), "id": 1, "run_id": 1}
    model["item_address"] = item["address"]
    person = {**news_engine.person_reading(model, "GPS", "other", "plans and policy", "A Member", NOW), "id": 2}
    later = {**model, "id": 3, "model": "a newer one"}

    shown = latest_news([item], news_reader.answers([model, person, later]))["items"][0]
    assert (shown["constellations"], shown["impact"], shown["impact_words"]) == (["GPS"], "plans and policy", "")
    off = {**news_engine.person_reading(model, "none", "other", "background", "A Member", NOW), "id": 4}
    assert latest_news([item], news_reader.answers([model, person, later, off]))["items"] == []
    assert "A Member" not in json.dumps(latest_news([item], news_reader.answers([model, person])))


def test_the_page_says_how_the_model_did_and_saves_a_correction(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    saved = []
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.setattr(news_reader, "record", lambda token, session: ROWS)
    monkeypatch.setattr(news_engine, "save", lambda reading, token: saved.append((reading, token)))
    at = run(monkeypatch, page="console/news_engine.py", secrets=KEYS)

    page = text(at)
    assert rs.MODEL in page and "2 of 4 (50%)" in page and "held off the page" in page and "why 3" in page
    assert "s3cret-news" not in page
    assert "Week by week" in page and "19 Oct 2026" in page and "1 of 4 (25%)" in page
    at.selectbox(key="news_engine_c_3").set_value("none").run()
    at.button(key="news_engine_save").click().run()
    assert not at.exception and "Saved." in text(at)
    reading, token = saved[0]
    assert token == "s3cret-news" and (reading["item_address"], reading["item_use"], reading["model"]) == ("https://a.example/3", "ignored", "person: A Member")


def test_an_item_past_the_end_of_the_list_can_still_be_corrected(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.setattr(news_reader, "record", lambda token, session: [row(n, rules_group="plans and policy") for n in range(1, 60)])
    at = run(monkeypatch, page="console/news_engine.py", secrets=KEYS)
    assert not at.exception and len(at.selectbox(key="news_engine_item").options) == 59


def test_a_correction_is_saved_for_the_item_picked_when_two_addresses_start_alike(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    saved, notice = [], "https://www.gsc-europa.eu/notice-advisory-to-galileo-users-nagu-"
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.setattr(news_reader, "record", lambda token, session: [row(1, "held", item_address=notice + "2026001"), row(2, "held", item_address=notice + "2026002"),
                                                                       row(3, "held", item_address=notice + "2026002")])   # the same page, its text changed
    monkeypatch.setattr(news_engine, "save", lambda reading, token: saved.append(reading))
    at = run(monkeypatch, page="console/news_engine.py", secrets=KEYS)
    labels = at.selectbox(key="news_engine_item").options
    assert len(set(labels)) == 3 and sum("2026002" in label for label in labels) == 2
    at.selectbox(key="news_engine_item").select(2).run()
    at.button(key="news_engine_save").click().run()
    assert [reading["item_address"] for reading in saved] == [notice + "2026002"]


@pytest.mark.parametrize("listed_then, saved_for", [([1, 2, 3], [("https://a.example/1", "GPS")]), ([1, 2, 3, 4], [("https://a.example/1", "GPS")]), ([2, 3], [])])
def test_a_correction_is_never_saved_for_an_item_that_was_not_on_screen(monkeypatch, listed_then, saved_for):
    """The list can change between picking an item and pressing Save. An item still listed stays picked; when it has gone,
    the page shows another one."""
    signed_in(monkeypatch, "member@example.com")
    saved, listed = [], [1, 2, 3]
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.setattr(news_reader, "record", lambda token, session: [row(number, "held") for number in listed])
    monkeypatch.setattr(news_engine, "save", lambda reading, token: saved.append(reading))
    at = run(monkeypatch, page="console/news_engine.py", secrets=KEYS)
    at.selectbox(key="news_engine_item").set_value(1).run()
    at.selectbox(key="news_engine_c_1").set_value("GPS").run()
    listed[:] = listed_then
    st.cache_data.clear()   # its ten minutes are over
    at.button(key="news_engine_save").click().run()
    assert not at.exception and [(reading["item_address"], reading["constellation"]) for reading in saved] == saved_for
    assert ("Nothing was saved" in text(at)) == (not saved_for)


@pytest.mark.parametrize("secrets, fault, words", [(SECRETS, None, "Not connected"), (KEYS, requests.ConnectionError("s3cret-news"), "did not give")])
def test_without_the_record_the_page_says_why_and_the_costs_page_shows_no_figure(monkeypatch, secrets, fault, words):
    signed_in(monkeypatch, "member@example.com")

    def record(token, session):
        raise fault
    monkeypatch.setattr(news_reader, "record", record)
    for page in ("console/news_engine.py", "console/costs.py"):
        shown = text(run(monkeypatch, page=page, secrets=secrets))
        assert words in shown and "s3cret-news" not in shown


def test_the_costs_page_takes_the_news_line_from_the_record(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.setattr(news_reader, "record", lambda token, session: ROWS)
    assert "$0.0010" in text(run(monkeypatch, page="console/costs.py", secrets=KEYS))
