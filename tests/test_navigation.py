"""The navigation under the top bar: the pages across every system and the systems first, then one system's pages."""
import json
import re
import shutil
import subprocess
from datetime import timedelta

import pytest
import time_machine

from test_dashboard_shell import (FROZEN, celestrak_answers_with_nothing_new, run,  # noqa: F401 (fixtures)
                                  segmented_controls_rerun)
from ui import news as news_ui
from ui import shell, systems, time_range


@pytest.fixture(autouse=True)
def the_dashboard_opens_on_home(monkeypatch):
    monkeypatch.setattr(shell, "DEFAULT_PAGE", shell.HOME)


def group(at, key):
    return next(w for w in at.get("button_group") if w.key == key)


def keys(at):
    return {w.key for w in at.get("button_group")} | {b.key for b in at.button}


def options(at, key):
    return [option.content for option in group(at, key).options]


PATHS = dict(shell.PAGES)


def on(scope, page):
    """Arrive on `page` with `scope` chosen. AppTest keeps its own note of the page, so it is told of the switch."""
    def setup(at):
        at.session_state["scope"] = scope
        at.switch_page(PATHS[page]).run()
    return setup


def test_each_parts_score_on_its_overview_is_a_button_that_opens_that_part(monkeypatch):
    """29 Dec: BeiDou-3's two score boxes looked like buttons and did nothing when clicked."""
    from ui import scores
    real = scores.summary
    monkeypatch.setattr(scores, "summary", lambda name, params: {**real("BeiDou-3", params), "name": name})   # MEO has no data here
    at = run(on("BeiDou-3", "Overview"))
    here, other = (next(b for b in at.button if b.key.startswith("part_") and f"_{which}_" in b.key) for which in ("here", "other"))
    assert here.label.startswith("IGSO & GEO **") and other.label.startswith("MEO **") and here.label.endswith(" healthy and in place")

    other.click().run()

    assert at.session_state["scope"] == "BeiDou-3 MEO"
    assert not any(key.startswith("part_") for key in keys(run(on("NavIC", "Overview"))))   # one part: nothing to switch


def test_home_offers_the_pages_across_every_system_and_the_systems_with_no_system_chosen():
    at = run()

    assert group(at, "nav_all").value == shell.HOME and options(at, "nav_all") == shell.ALL_PAGES
    assert options(at, "nav_system") == list(systems.SYSTEMS) and not group(at, "nav_system").value
    assert not group(at, "nav_page").value                       # the second row is closed: none of its pages is chosen
    assert not {"compare_toggle", "nav_part"} & keys(at)         # and nothing that filters one system's page is drawn


def test_choosing_a_system_opens_its_overview_and_the_second_row():
    at = run(lambda at: group(at, "nav_system").set_value("GPS"))

    assert (at.session_state["scope"], at.session_state["page"]) == ("GPS", "Overview")
    assert group(at, "nav_page").value == "Overview" and options(at, "nav_page") == shell.SYSTEM_PAGES
    assert group(at, "nav_system").value == "GPS" and not group(at, "nav_all").value   # one page chosen across the rows
    assert "compare_toggle" in keys(at)


def test_a_system_of_two_parts_offers_them_one_step_deeper_and_a_system_of_one_part_does_not():
    def medium_orbit(at):
        on("BeiDou-3", "Overview")(at)
        group(at, "nav_part").set_value("BeiDou-3 MEO")

    at = run(medium_orbit)

    assert at.session_state["scope"] == "BeiDou-3 MEO" and group(at, "nav_system").value == "BeiDou-3"
    assert options(at, "nav_part") == ["IGSO & GEO", "MEO"]
    assert "nav_part" not in keys(run(on("NavIC", "Overview")))


def test_a_page_offers_only_the_controls_that_change_it(monkeypatch):
    """25 Dec: the time range changed no answer on Overview, and the orbit switch returned the same 30 news items."""
    monkeypatch.setattr(news_ui, "load_news", lambda: ({"items": [], "sources": {}, "rules": {}}, ""))

    def news(at):
        on("BeiDou-3 MEO", "News")(at)

    at = run(news)
    assert "nav_part" not in keys(at) and at.session_state["scope"] == "BeiDou-3 MEO"   # the part is kept for the other pages
    line = next(part.proto.body for part in at.get("html") if 'class="news-topline"' in part.proto.body)
    assert " for BeiDou-3 · " in line                         # the items are the whole constellation's, and the line says so

    at = run(on("BeiDou-3 MEO", "Overview"))
    assert "nav_part" in keys(at) and "compare_toggle" in keys(at)
    assert at.session_state["window_shown"] and not time_range_drawn(at)
    assert time_range_drawn(run(on("BeiDou-3", "Station-keeping")))


def test_overview_reads_the_same_whatever_range_was_chosen_on_another_page():
    """25 Dec: with no range button on Overview, 30 days carried over from Station-keeping could not be undone there."""
    def overview(days):
        def setup(at):
            at.session_state["window_days"] = days
            on("NavIC", "Overview")(at)
        at = run(setup)
        assert at.session_state["window_days"] == days   # the reader's range is kept for the pages that offer it
        return [re.sub(r"<[^>]+>", "\n", part.proto.body) for part in at.get("html") if "@keyframes" not in part.proto.body]

    assert overview(30) == overview(90)


def test_overview_counts_the_history_held_over_its_own_90_days_not_the_range_chosen_elsewhere(monkeypatch):
    """65 days held, none of them in the last 30: Overview said 90 d to a reader who had chosen 30 days."""
    first = FROZEN.date() - timedelta(days=65)
    monkeypatch.setattr(time_range, "firsts", lambda names, params: {name: first for name in names})

    def setup(at):
        at.session_state["window_days"] = 30
        on("GPS", "Overview")(at)
    assert run(setup).session_state["window_shown"] == 65


def time_range_drawn(at):
    return any("Time range, ending now" in part.proto.body for part in at.get("html"))


def test_every_pick_in_the_phones_menu_draws_it_afresh_so_it_closes():
    """25 Dec: the menu stayed open over the page after a pick. The browser keeps a popover open while it stands at the
    same place among its neighbours, so each pick moves it by one."""
    def place(at):
        """Where the popover stands in its container."""
        return [at_ for at_, child in _menu(at.main).children.items() if child.type == "popover"][0]

    at = run()
    places = [place(at)]
    with time_machine.travel(FROZEN, tick=False):
        for system in ("QZSS", "GPS", "GPS"):   # the constellation already chosen closes it too
            menu = group(at, "nav_system_menu")
            menu.set_value(None if menu.value == system else system).run()
            assert not at.exception and at.session_state["scope"] == system
            places.append(place(at))
    assert all(before != after for before, after in zip(places, places[1:]))


def _menu(block):
    """The container that holds only the phone's menu: the one whose popover holds the constellation menu."""
    for child in getattr(block, "children", {}).values():
        if any(getattr(inner, "type", "") == "popover" for inner in getattr(child, "children", {}).values()) and any(
                w.key == "nav_system_menu" for w in child.get("button_group")):
            return child
        if found := _menu(child):
            return found
    return None


def test_coming_back_to_a_system_returns_to_the_page_last_read_for_one():
    assert run(on("GPS", "Geometry")).session_state["system_page"] == "Geometry"   # a system's page is remembered

    def back_from_home(at):
        at.session_state["system_page"] = "Geometry"
        group(at, "nav_system").set_value("Galileo")

    at = run(back_from_home)

    assert (at.session_state["scope"], at.session_state["page"]) == ("Galileo", "Geometry")


def test_another_system_chosen_on_a_systems_page_keeps_the_page():
    def other(at):
        on("NavIC", "Station-keeping")(at)
        group(at, "nav_system").set_value("QZSS")

    at = run(other)

    assert (at.session_state["scope"], at.session_state["page"]) == ("QZSS", "Station-keeping")


def test_every_part_belongs_to_one_system_in_the_top_bars_order():
    assert [part for parts in systems.SYSTEMS.values() for part in parts] == list(shell.CONSTELLATIONS)
    assert systems.system_of("BeiDou-3 MEO") == "BeiDou-3" and systems.part_name("BeiDou-3 MEO") == "MEO"
    assert systems.system_of("GPS") == "GPS" and systems.part_name("GPS") == ""


def test_the_brand_is_one_button_holding_the_name_and_the_mark_and_it_opens_home():
    from ui import theme

    def brand_clicked_on_a_systems_page(at):
        on("GPS", "Geometry")(at)
        at.button(key="brand").click()

    at = run(brand_clicked_on_a_systems_page)

    assert at.session_state["page"] == shell.HOME
    assert at.button(key="brand").label == "GNSS Health Monitor"   # the name is the button's own label
    assert not any('class="brand' in html.proto.body for html in at.get("html"))   # no second, unclickable copy
    css = theme.theme_css()
    assert '.st-key-brand [data-testid="stButton"] button::before' in css   # the mark is drawn on the same button
    assert "mask: var(--logo)" in css and "--logo: url(data:image/svg+xml;base64," in css


def by_address(page, asked):
    """A new visit to `page`, its address asking for a constellation."""
    def setup(at):
        del at.session_state["scope"]
        at.query_params["c"] = asked
        at.switch_page(PATHS[page])
    return setup


def writes(at):
    """What the page writes into its address: one entry for each script that does."""
    return [re.search(r"\n  (\".*?\") \?", f.proto.srcdoc)[1].strip('"') for f in at.get("iframe") if "replaceState" in f.proto.srcdoc]


@pytest.mark.parametrize("page", shell.SYSTEM_PAGES)
def test_a_link_opens_each_page_with_each_constellation(page, monkeypatch):
    monkeypatch.setattr(news_ui, "load_news", lambda: ({"items": [], "sources": {}, "rules": {}}, ""))
    links = {"GPS": "GPS", "galileo": "Galileo", "GLONASS": "GLONASS", "navic": "NavIC", "QZSS": "QZSS", "BeiDou-3": "BeiDou-3",
             "BeiDou-3-MEO": "BeiDou-3 MEO", "beidou-3 meo": "BeiDou-3 MEO"}
    assert set(links.values()) == set(shell.CONSTELLATIONS)

    for asked, name in links.items():
        at = run(by_address(page, asked))
        assert not at.exception
        assert (at.session_state["scope"], at.session_state["page"]) == (name, page)
        assert writes(at) == [name.replace(" ", "-")]


def test_the_address_follows_the_constellation_the_reader_picks():
    at = run(by_address("Geometry", "GLONASS"))

    group(at, "nav_system").set_value("BeiDou-3").run()   # the reader's choice wins over the address they came by

    assert at.session_state["scope"] == "BeiDou-3" and writes(at) == ["BeiDou-3"]


@pytest.mark.parametrize("asked", ["", "no such one", "<script>"])
def test_an_unknown_constellation_in_the_address_opens_the_first(asked):
    at = run(by_address("Overview", asked))

    assert not at.exception and at.session_state["scope"] == shell.CONSTELLATIONS[0]
    assert writes(at) == [shell.CONSTELLATIONS[0]]


def test_home_and_the_pages_across_every_constellation_have_none_in_the_address():
    assert writes(run()) == [""]
    at = run(by_address("Library", "GPS"))   # one put there by hand is taken out, and picks nothing
    assert writes(at) == [""] and at.session_state["scope"] == shell.CONSTELLATIONS[0]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's script")
def test_each_change_of_page_is_one_step_for_the_back_button():
    """26 Dec: Back took two presses. Streamlit's page change adds the page being left (its address without what follows
    the ?) to the history, then the page asked for. The first is a step to where the reader already is."""
    script = re.search(r"<script>(.*)</script>", next(f.proto.srcdoc for f in run().get("iframe") if "replaceState" in f.proto.srcdoc), re.S)[1]
    browser = """
      const steps = [new URL("http://site/overview?c=GPS")];
      const location = {get href() { return steps.at(-1).href; }, get pathname() { return steps.at(-1).pathname; }};
      const history = {state: null, pushState: (s, t, url) => { steps.push(new URL(url, location.href)); },
                       replaceState: (s, t, url) => { steps[steps.length - 1] = new URL(url, location.href); }};
      Object.assign(globalThis, {location, history, Function, addEventListener() {}, removeEventListener() {}});
      globalThis.window = {parent: globalThis, addEventListener() {}};"""
    moves = """
      for (const left of ["/overview", "/geometry"]) { history.pushState({}, "", left); history.pushState({}, "", "/geometry"); }
      history.pushState({}, "", "/news");
      console.log(JSON.stringify(steps.map(at => at.pathname)));"""
    twice = f"{{{script}}} {{{script}}}"   # every page's own frame runs it: the second changes nothing
    done = subprocess.run(["node", "-e", browser + twice + moves], capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == ["/overview", "/geometry", "/news"]
