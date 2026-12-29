"""The news engine's AI reader: a model reads each news item, code checks the answer, and the Almanac keeps the record.

run() is the only function the news job calls. It gives back the answers that passed; evidence/news.py latest_news()
puts them on the items and leaves every other item to our keyword rules. The model answers a form about one item at a
time and has no tools. It never sets a grade, a score or a status.

The record (the Almanac's news_reading table) has one row for each attempt, with the model, prompt version, tokens, cost,
time and outcome. Those stay in the record and the console: the published news file carries the answer only.
"""
import hashlib
import json
import os
import re
import subprocess
import time
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import cache

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from almanac import client
from almanac import settings as almanac_settings
from evidence import article_claims, news_stories
from evidence import news_reader_settings as rs
from evidence.news import dashboard_systems, gives_orders, latest_news, text_key
from evidence.news_settings import LAUNCH_DAYS_BEFORE, LAUNCH_LATE_DAYS, SYSTEM_WORDS
from evidence.registry_settings import REGISTRY_SATELLITES_FILE
from evidence.registry_tables import launch_date, page_name, read_table

ANSWER_FIELDS = ("constellation", "constellation_words", "kind", "kind_words", "news_group", "item_use", "rocket", "satellites")
NOT_THE_FORM = "the answer was not the form"
REFUSED = "the model's service refused this item"
# A check that overruled the model whenever an item named GPS, BeiDou, NavIC, GLONASS or QZSS. It was wrong 5 times of 5
# (29 Dec 2026) and is gone; record() lets those five answers count, as the record takes no second one.
CHECK_REMOVED = "called not about navigation, but the item names a constellation"
UNREADABLE = KeyError, TypeError, ValueError, RecursionError   # the last: [[[[… deeper than Python follows
LONGEST_ADDRESS, LONGEST_WORDS = 2000, 200   # the record takes no longer ones (cloudflare/almanac/readings.js)
PROMPT_VERSION = "p-" + hashlib.sha256("\n".join([rs.PROMPT, json.dumps(rs.FORM), rs.LAUNCH_PROMPT, json.dumps(rs.LAUNCH_FORM)])
                                       .encode()).hexdigest()[:10]


def run(items, published, *, now=None, session=None):
    """(answers, problem) for this news run. answers go to latest_news(); None when the reader is off, or has
    no token and the page no answers. Without the model's key the recorded answers still count, and nothing new is read.
    published is the news file as it stands: its answers are used again when the Almanac cannot be read. problem is one
    plain sentence when a person should look, else ""."""
    token, key = (os.getenv(name, "").strip() for name in (almanac_settings.TOKEN_ENV["news"], rs.MODEL_KEY_ENV))
    if not rs.READER_ON:
        return None, ""
    if not token:
        kept = published_answers(published)
        return (kept, "the token for the Almanac's news record is missing: nothing new was read") if kept else (None, "")
    now, session = now or datetime.now(timezone.utc), session or web()
    try:
        rows = record(token, session)
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        return published_answers(published), f"the Almanac's news record could not be read ({type(error).__name__}): nothing new was read"
    new, trouble = [], ""

    def save(part):
        batch = {"news_readings": part, "run": {"job": "news-reader", "code_version": commit(), "started_at": _stamp(now),
                                              "finished_at": _stamp(datetime.now(timezone.utc)), "result": "ok"}}
        batch["idempotency_key"] = "news:" + hashlib.sha256(client.serialise(batch)).hexdigest()
        try:
            client.post(client.serialise(batch), token, session=session, sleep=short_wait)
        except (client.AlmanacRefused, client.AlmanacUnavailable) as error:   # not in the record: not on the page
            raise NotSaved(f"the Almanac did not take {len(part)} readings (HTTP {getattr(error, 'status', 'none')})") from error
        new.extend(part)

    try:
        if key:
            read_new(items, rows, key, now, session, save)
    except NotSaved as error:   # no more is asked, as it would be paid for and lost
        trouble = str(error)
    rows = rows + [{**row, "id": float("inf")} for row in new]   # newer than any id the record holds
    return answers(rows), trouble or problem([row for row in rows if row["read_at"][:10] == _stamp(now)[:10]], new)


class NotSaved(Exception):
    """The Almanac did not take these readings."""


# ---- The record

def web():
    """A session that asks again, three times, when a server does not answer. Reading only: a question to the model or a
    write to the Almanac is never repeated by it."""
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1, status_forcelist=(500, 502, 503, 504),
                                                            allowed_methods=("GET",), raise_on_status=False,
                                                            respect_retry_after_header=False)))   # it can ask for an hour
    return session


def record(token, session):
    """Every row of the news engine's own table, oldest first.

    ponytail: the whole table each time, about 300 rows a month; ask only for new rows when that takes seconds."""
    base = (os.getenv("ALMANAC_URL", "").strip() or almanac_settings.ALMANAC_URL).rstrip("/")

    def ask(path, **headers):
        reply = session.get(base + path, headers={"User-Agent": client.USER_AGENT, **headers}, timeout=almanac_settings.TIMEOUT_SECONDS,
                            allow_redirects=False)
        reply.raise_for_status()
        return reply.json()

    newest, rows, after = int(ask("/v1/snapshot/latest")["version"]), [], 0
    while after is not None:
        page = ask(f"/v1/export/news_reading?after={int(after)}&until={newest}", Authorization=f"Bearer {token}")
        rows, after = rows + page["rows"], page["next"]
    return [{**row, "outcome": "passed", "reason": None} if row["reason"] == CHECK_REMOVED else row for row in rows]


def listed_under(row):
    """The page's constellations for an answer: the one it chose, then the others when its quoted words are a list with that
    one in it, as in "GPS, GLONASS, and Galileo". Quoted alone, the "GPS" of "India's own GPS" is only its words for NavIC."""
    chosen, listed = page_name(row["constellation"].partition("-")[0]), []
    for piece in re.split(r"[,/&;]|\band\b", row["constellation_words"] or ""):
        listed += [page_name(name) for name, words in SYSTEM_WORDS.items() if piece.strip().casefold() in (word.casefold() for word in words)]
    return list(dict.fromkeys([chosen, *listed])) if chosen in listed else [chosen]


def answers(rows):
    """{text_key: the answer that counts}: a person's newest reading, else the newest answer of any model. One a check
    turned down, or that makes no sense, is absent, so our keyword rules decide."""
    def usable(row):
        return row["outcome"] == "held" or (row["constellation"] in rs.ANSWERED_CONSTELLATIONS and row["news_group"] in (*rs.GROUPS, rs.NOT_NAVIGATION)
                                            and (row["constellation"] == "none") == (row["item_use"] != "page"))
    best = {}
    for row in sorted((row for row in rows if row["outcome"] != "failed"), key=lambda row: (row["model"].startswith(rs.PERSON), row["id"])):
        best[row["item_address"], row["text_sha256"]] = row
    return {key: {**row, "constellations": listed_under(row) if row["item_use"] == "page" else []}
            for key, row in best.items() if row["outcome"] in ("passed", "held") and usable(row)}


def published_answers(published):
    """The answers the published news file already carries, in the shape of answers()."""
    # as if by a person: the file does not say whose answer it was, and a copy of what a person took off must stay off too
    left_out = {tuple(key): {"outcome": "passed", "item_use": "ignored", "model": rs.PERSON} for key in published.get("left_out", [])}
    return left_out | {text_key(item["address"], item["title"], item["summary"]):
            {"outcome": "passed", "item_use": "page", "constellations": item["constellations"], "news_group": item["impact"],
             "kind_words": item["impact_words"]} for item in published.get("items", []) if item.get("impact") in rs.GROUPS and item["constellations"]
            and all(name in map(page_name, SYSTEM_WORDS) for name in item["constellations"])}


def problem(day_rows, new):
    """What a person should look at after a run, or "". day_rows are the day's readings, new the ones of this run."""
    failed = [row for row in new if row["outcome"] == "failed"]
    answered = [row for row in day_rows if row["outcome"] != "failed" and not row["model"].startswith(rs.PERSON)]
    down = sum(row["outcome"] == "turned down" for row in answered)
    if new and len(failed) == len(new):
        return f"the model gave no usable answer: {failed[-1]['reason']}"
    if sum(row["cost_usd"] or 0 for row in day_rows) >= rs.DAY_COST_USD:
        return "the day's reading reached its cost limit: no more is read today"   # no figure: this log is public
    if len(answered) >= rs.TURNED_DOWN_FROM and down > rs.TURNED_DOWN_SHARE * len(answered):
        return f"our checks turned down {down} of the day's {len(answered)} answers"
    return ""


# ---- Reading

def read_new(items, rows, key, now, session, save):
    """Asks about the items the page would show or hold and that neither a person nor this model with this prompt has read,
    newest first, those that failed before last. save() gets their record rows, SAVED_TOGETHER at a time."""
    done, misses, failed = set(), Counter(), Counter()
    standing = [row for row in rows if row["model"].startswith(rs.PERSON) or (row["model"], row["prompt_version"]) == (rs.MODEL, PROMPT_VERSION)]
    for row in standing:
        at = row["item_address"], row["text_sha256"]
        if row["model"].startswith(rs.PERSON) or row["outcome"] != "failed":
            done.add(at)
        else:
            failed[at] += 1
            misses[at] += row["reason"] in (NOT_THE_FORM, REFUSED)   # its own fault, not a service that was away
    done |= {at for at, times in misses.items() if times >= rs.FORM_FAILURES_PER_ITEM}
    spent = sum(row["cost_usd"] or 0 for row in rows if row["read_at"][:10] == _stamp(now)[:10])
    new, started = [], time.monotonic()
    waiting = [(text_key(item["address"], item["title"], item["summary"]), item) for item in latest_news(items, answers(standing), hold=False)["items"]]
    for _, item in sorted(((at, item) for at, item in waiting if at not in done and len(at[0]) <= LONGEST_ADDRESS), key=lambda one: failed[one[0]]):
        in_a_row = len(new) >= rs.FAILURES_IN_A_ROW and all(row["outcome"] == "failed" for row in new[-rs.FAILURES_IN_A_ROW:])
        if len(new) >= rs.ITEMS_PER_RUN or time.monotonic() - started > rs.SECONDS_PER_RUN or spent >= rs.DAY_COST_USD or in_a_row:
            break
        new.append(read_item(item, key, session))
        spent += new[-1]["cost_usd"] or 0
        if len(new) % rs.SAVED_TOGETHER == 0:
            save(new[-rs.SAVED_TOGETHER:])
    if rest := len(new) % rs.SAVED_TOGETHER:
        save(new[-rest:])


def read_item(item, key, session):
    """One item asked about and checked: a row for the record, whatever happened."""
    began, asked_at = time.monotonic(), datetime.now(timezone.utc)
    address, sha = text_key(item["address"], item["title"], item["summary"])
    row = {**dict.fromkeys(ANSWER_FIELDS), "item_address": address, "text_sha256": sha, "outcome": "failed", "reason": None,
           "model": rs.MODEL, "prompt_version": PROMPT_VERSION, "tokens_in": None, "tokens_cached": None, "tokens_out": None,
           "cost_usd": None, "rules_answer": json.dumps(rules_answer(item), ensure_ascii=False), "read_at": _stamp(asked_at)}
    text = f"{item['title']}\n{item['summary']}"
    try:
        said = _ask(rs.PROMPT, rs.FORM, item, key, session, row, asked_at)
        row.update(_answer(said, text))
        row["outcome"], row["reason"] = _check(said, row, text, item.get("published_at", ""))
        if row["kind"].startswith("launch") or row["item_use"] == "context":
            try:
                named = _ask(rs.LAUNCH_PROMPT, rs.LAUNCH_FORM, item, key, session, row, asked_at)
                row.update({name: _words(named.get(name)) for name in rs.LAUNCH_FORM if _is_in(named.get(name), text)})
            except (requests.RequestException, *UNREADABLE):
                pass   # the first answer stands without its rocket
    except requests.HTTPError as error:
        status = error.response.status_code
        row["reason"] = REFUSED if status in (400, 413, 422) else f"the model's service answered HTTP {status}"
    except (requests.RequestException, *UNREADABLE) as error:
        row["reason"] = (f"the model's service did not answer ({type(error).__name__})"
                         if isinstance(error, requests.RequestException) and not isinstance(error, ValueError) else NOT_THE_FORM)
    row["duration_ms"] = round(1000 * (time.monotonic() - began))
    return row


def _ask(prompt, form, item, key, session, row, asked_at):
    """The model's answer as a dict; what it used and cost is added to row first, so a bad answer is still paid for in it."""
    asked = {"model": rs.MODEL, "thinking": {"type": "disabled"}, "temperature": 0, "max_tokens": rs.ANSWER_TOKENS,
             "response_format": {"type": "json_object"}, "messages": [
                 {"role": "system", "content": f"{prompt}\nReply with one json object with exactly these fields, in this order: {json.dumps(form)}"},
                 {"role": "user", "content": f"<item>\nTitle: {item['title']}\nText: {item['summary']}\n</item>"}]}
    until, body = time.monotonic() + rs.MODEL_ANSWER_SECONDS, bytearray()
    reply = session.post(rs.MODEL_URL, json=asked, headers={"Authorization": f"Bearer {key}"}, timeout=rs.MODEL_TIMEOUT_SECONDS,
                         allow_redirects=False, stream=True)
    reply.raise_for_status()
    for part in reply.iter_content(1):   # one byte at a time, so that blank lines cannot hold it past its time
        body += part
        if time.monotonic() > until:
            reply.close()
            raise requests.Timeout("no whole answer in time")
    told = json.loads(body)
    used = {"tokens_in": int(told["usage"]["prompt_tokens"]), "tokens_cached": int(told["usage"].get("prompt_cache_hit_tokens") or 0),
            "tokens_out": int(told["usage"]["completion_tokens"])}
    row.update({name: (row[name] or 0) + count for name, count in used.items()})
    row["cost_usd"] = round((row["cost_usd"] or 0) + cost(**used, at=asked_at), 9)
    said = json.loads(told["choices"][0]["message"]["content"])
    if not isinstance(said, dict):
        raise ValueError("not an object")
    return said


def cost(tokens_in, tokens_cached, tokens_out, at):
    """Dollars for one question, at the price of that hour."""
    price = rs.PRICE_PER_MILLION
    full = ((tokens_in - tokens_cached) * price["in"] + tokens_cached * price["cached"] + tokens_out * price["out"]) / 1e6
    peak = at.weekday() < 5 and any(start <= at.hour < end for start, end in rs.PEAK_HOURS_UTC)
    return full if peak else full * rs.OFF_PEAK_SHARE


def _answer(said, text):
    """The model's form as record fields, with what code decides itself: an item that is not about navigation, which
    BeiDou generation the item names, and that a launch still to come is a plan. ValueError when it is not the form."""
    about = {"true": True, "false": False}.get(str(said.get("about_navigation")).lower())   # it writes them as text
    if (about is None or said.get("constellation") not in rs.CONSTELLATIONS or said.get("kind") not in rs.KINDS or said.get("group") not in rs.GROUPS
            or not all(isinstance(said.get(name, ""), str) for name in ("constellation_words", "kind_words"))):
        raise ValueError(NOT_THE_FORM)
    constellation, group = (said["constellation"], said["group"]) if about else ("none", rs.NOT_NAVIGATION)
    generations = set(rs.BEIDOU_GENERATION.findall(text))
    if constellation == "BeiDou" and len(generations) == 1:
        constellation = f"BeiDou-{generations.pop()}"
    if about and said["kind"] == "launch planned":
        group = "plans and policy"
    use = "page" if about else "context" if rs.ROCKETS.search(text) else "ignored"
    return {"constellation": constellation, "constellation_words": _words(said.get("constellation_words")), "kind": said["kind"],
            "kind_words": _words(said.get("kind_words")), "news_group": group, "item_use": use}


def _check(said, row, text, published_at):
    """(outcome, reason): whether an answer in the right form may be used."""
    if gives_orders(text):
        return "held", "the item's text gives orders"
    if row["constellation"] == "none" and row["item_use"] == "page":
        return "turned down", "about navigation, but it names no constellation"
    if row["constellation"] == "none" and not text.partition("\n")[2].strip() and "Galileo" in dashboard_systems(text):
        return "turned down", "called not about navigation on its headline alone"   # the satellites or the astronomer?
    # Named by its own name, or by words the answer quotes: "India's GPS" is NavIC.
    if row["constellation"] != "none" and not re.search(r"\w", row["constellation_words"] or "") and page_name(row["constellation"].partition("-")[0]) not in dashboard_systems(unicodedata.normalize("NFKC", text)):
        return "turned down", "it quotes no words for a constellation the item does not name"
    # constellation_words can be a list of names ("GPS, GPS IIIF"): each must be in the item. The page quotes kind_words only.
    if not all(_is_in(words, text, empty=True) for words in (said.get("kind_words", ""), *said.get("constellation_words", "").split(","))):
        return "turned down", "its quoted words are not in the item"
    if row["kind"] == "launch happened" and row["item_use"] == "page" and not launched_near(row["constellation"], published_at):
        return "turned down", "it reports a launch that our list of launches does not have"
    if row["kind"] == "launch planned" and launched_near(row["constellation"], published_at, first=1, last=rs.JUST_FLOWN_DAYS):
        return "turned down", "it calls planned a launch that our list of launches shows as flown"
    return "passed", None


def launched_near(constellation, published_at, first=-LAUNCH_DAYS_BEFORE, last=LAUNCH_LATE_DAYS):
    """Whether our registry has a launch of that constellation from `first` to `last` days before the article."""
    try:
        day = date.fromisoformat(published_at[:10])
    except ValueError:
        return False
    return any(timedelta(days=first) <= day - launch <= timedelta(days=last)
               for launch in _launches().get(constellation.partition("-")[0], ()))


@cache
def _launches():
    days = {}
    for row in read_table(REGISTRY_SATELLITES_FILE):
        if day := launch_date(row.get("note")):
            days.setdefault(row["constellation"], set()).add(day)
    return days


def rules_answer(item):
    """What our keyword rules say of an item, for the comparison in the console: never an earlier AI answer it carries."""
    item = {name: value for name, value in item.items() if name != "impact"} | {"constellations": item.get("named", item["constellations"])}
    claims = article_claims.read_claims(item)
    kind = ("other" if not claims else "satellite status" if claims[0].event == "status" else
            "launch happened" if claims[0].happened else "launch planned")
    return {"constellations": item["constellations"], "kind": kind, "group": news_stories.impact(item)[0]}


_QUOTES = str.maketrans("’‘`“”", "'''\"\"")


def _plain(text):
    """Text as a quote is compared: a model writes ’ as ' and 𝐍𝐚𝐯𝐈𝐂 as NavIC."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_QUOTES).split()).casefold()


def _is_in(words, text, empty=False):
    """Whether words are in the text letter for letter (case, spacing, quote marks and letter styles aside)."""
    return isinstance(words, str) and (_plain(words) in _plain(text) if words.strip() else empty)


def _words(words):
    """Words as the record takes them: no control characters or halves of a letter, and no longer than it counts, which is in
    UTF-16 units: 𝐍 is two."""
    plain = "".join(letter if letter.isprintable() else " " if letter.isspace() else "" for letter in words or "").strip()
    return plain.encode("utf-16-le")[:2 * LONGEST_WORDS].decode("utf-16-le", "ignore").strip() or None


def _stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit():
    return os.getenv("GITHUB_SHA") or subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def short_wait(seconds):
    """The news goes out with or without this run's readings: no long wait for the Almanac."""
    if seconds > 40:
        raise client.AlmanacUnavailable("no receipt after about a minute")
    time.sleep(seconds)
