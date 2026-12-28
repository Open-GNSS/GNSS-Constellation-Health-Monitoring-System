"""What the news engine's own record says about its AI reader: how each model did, what it cost, and what a person should
look at. The console's News engine page and Costs page read it here; nothing on the public dashboard does."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from statistics import median

from almanac import client
from evidence import news_reader
from evidence import news_reader_settings as rs
from evidence.news_settings import IMPACT_LABELS

FIELDS = ("constellation", "kind", "news_group")   # what a person can correct, with the constellations it is listed under
SECRETS_SECTION, SECRET = "almanac", "news_token"   # in the console's secrets file
READ_EVERY_SECONDS = 600


def by_person(row):
    return row["model"].startswith(rs.PERSON)


def _at(row):
    return row["item_address"], row["text_sha256"]


def _corrections(rows):
    """{an item and its text: a person's newest reading of it}."""
    return {_at(row): row for row in sorted(filter(by_person, rows), key=lambda row: row["id"])}


def _said(row):
    return [row[field] for field in FIELDS] + [set(news_reader.listed_under(row))]


def since(rows, days, now):
    """The rows of the last `days` days; every row when days is None."""
    start = (now - timedelta(days=days)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if days else ""
    return [row for row in rows if row["read_at"] >= start]


def performance(rows, every):
    """One dict per model and prompt version in rows, newest first. every is the whole record: a person can correct an
    answer long after it was given."""
    people, groups = _corrections(every), {}
    for row in rows:
        if not by_person(row):
            groups.setdefault((row["model"], row["prompt_version"]), []).append(row)
    found = []
    for (model, version), own in groups.items():
        answered = [row for row in own if row["outcome"] != "failed"]
        passed = [row for row in answered if row["outcome"] == "passed"]
        checked = [row for row in passed if _at(row) in people]
        spent = sum(row["cost_usd"] or 0 for row in own)
        found.append({"model": model, "version": version, "asked": len(own), "answered": len(answered), "passed": len(passed),
                      "turned down": sum(row["outcome"] == "turned down" for row in answered), "held": sum(row["outcome"] == "held" for row in answered),
                      "failed": len(own) - len(answered), "checked": len(checked),
                      "wrong": sum(_said(row) != _said(people[_at(row)]) for row in checked),
                      "usual_ms": median(row["duration_ms"] for row in own), "slowest_ms": max(row["duration_ms"] for row in own),
                      "cost": spent, "per_100": 100 * spent / len(answered) if answered else None, "last": datetime.fromisoformat(max(row["read_at"] for row in own).replace("Z", "+00:00"))})
    return sorted(found, key=lambda one: one["last"], reverse=True)


def weekly(rows):
    """[(the week's Monday in UTC, figures as performance() gives them)], newest week first: how a model does over time."""
    weeks = {}
    for row in rows:
        day = datetime.fromisoformat(row["read_at"].replace("Z", "+00:00")).date()
        weeks.setdefault(day - timedelta(days=day.weekday()), []).append(row)
    return [(monday, one) for monday in sorted(weeks, reverse=True) for one in performance(weeks[monday], rows)]


def to_look_at(rows):
    """The newest answer for each item no person has read yet, when a person's look is worth it: those held first, then those
    where the model and our keyword rules differ, newest first. Each is a row with "why" added."""
    people, newest = _corrections(rows), {}
    for row in sorted(rows, key=lambda row: row["id"]):
        if row["outcome"] in ("passed", "held") and not by_person(row):
            newest[_at(row)] = row
    found = []
    for at, row in newest.items():
        if at not in people and (why := row["reason"] if row["outcome"] == "held" else differs(row)):
            found.append({**row, "why": why})
    return sorted(sorted(found, key=lambda row: row["id"], reverse=True), key=lambda row: row["outcome"] != "held")


def differs(row):
    """What our keyword rules say where the model says something else, in words, or ""."""
    rules = json.loads(row["rules_answer"] or "{}")
    if not rules:
        return ""
    parts = []
    if set(news_reader.listed_under(row)) - {"none"} != set(rules["constellations"]):
        parts.append(", ".join(rules["constellations"]) or "none")
    if row["news_group"] != rules["group"]:
        parts.append(IMPACT_LABELS[rules["group"]])
    return "; ".join(parts)


def month_cost(rows, now):
    """Dollars spent reading since the first of this month (UTC)."""
    return sum(row["cost_usd"] or 0 for row in rows if row["read_at"][:7] == f"{now:%Y-%m}")


def limits(rows, now):
    """[(what, today's figure, its limit, tone, how it stands)]: the limits evidence/news_reader.py stops at or reports."""
    day = [row for row in rows if row["read_at"][:10] == f"{now:%Y-%m-%d}" and not by_person(row)]
    answered = [row for row in day if row["outcome"] != "failed"]
    spent, down = sum(row["cost_usd"] or 0 for row in day), sum(row["outcome"] == "turned down" for row in answered)
    share = down / len(answered) if answered else 0
    largest = max((sum(row["run_id"] == run for row in day) for run in {row["run_id"] for row in day}), default=0)
    return [("Cost today", f"${spent:.4f}", f"${rs.DAY_COST_USD:.2f}", *_stands(spent >= rs.DAY_COST_USD, "bad", "reached: no more is read today")),
            ("Answers turned down today", f"{down} of {len(answered)}", f"{rs.TURNED_DOWN_SHARE:.0%}, once there are {rs.TURNED_DOWN_FROM}",
             *_stands(len(answered) >= rs.TURNED_DOWN_FROM and share > rs.TURNED_DOWN_SHARE, "bad", "too many: look at the model's answers")),
            ("Largest run today", str(largest), f"{rs.ITEMS_PER_RUN} items", *_stands(largest >= rs.ITEMS_PER_RUN, "info", "a full run: the rest waited for the next"))]


def _stands(reached, tone, words):
    return (tone, words) if reached else ("ok", "within it")


def person_reading(row, constellation, kind, group, who, now, also=()):
    """A person's reading of the same item, as a row for the record: it outranks the model's, which stays as it was.
    also: other constellations to list it under, by the names news_reader.listed_under() reads."""
    stamp, off = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), constellation == "none"
    return {**{name: row[name] for name in ("item_address", "text_sha256", "rocket", "satellites", "rules_answer")},
            "constellation": constellation, "constellation_words": None if off or not also else ", ".join([constellation.partition("-")[0], *also]), "kind": kind, "kind_words": None,
            "news_group": rs.NOT_NAVIGATION if off else group,
            "item_use": "page" if not off else "context" if row["item_use"] == "context" else "ignored",
            "outcome": "passed", "reason": None, "model": f"{rs.PERSON}{who}"[:100], "prompt_version": f"read {stamp}",
            "tokens_in": 0, "tokens_cached": 0, "tokens_out": 0, "cost_usd": 0, "duration_ms": 0, "read_at": stamp}


def save(reading, token):
    """Writes one person's reading to the record. Raises client.AlmanacRefused or client.AlmanacUnavailable."""
    batch = {"news_readings": [reading], "run": {"job": "news-reader-console", "code_version": news_reader.commit(),
                                                "started_at": reading["read_at"], "finished_at": reading["read_at"], "result": "ok"}}
    batch["idempotency_key"] = "news:" + hashlib.sha256(client.serialise(batch)).hexdigest()
    client.post(client.serialise(batch), token, sleep=news_reader.short_wait)
