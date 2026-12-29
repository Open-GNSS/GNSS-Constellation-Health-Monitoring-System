"""News items read from the archived feeds (issue 13): one record per article a feed pointed to.

An item is a pointer to an article, with its title and dates. It is not a claim and decides
nothing; claims are taken from articles later (issue 15). Records are worked out afresh from
the archive's raw copies each time, like the query store, so they cannot drift from them.

Feed text is untrusted data: it is parsed, never followed. Python's XML parser fetches no
outside entities, and its expat (2.4.1 or later) refuses runaway entity expansion.
"""
import csv
import hashlib
import html
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

from evidence.archive import object_path, read_runs, read_versions
from evidence.confidence import read_source_grades
from evidence.news_settings import (NEWS_CATEGORIES, NEWS_ITEMS_PER_SYSTEM, NEWS_MAX_AGE_DAYS, NEWS_SAME_TITLE_PREFIX,
                                    NEWS_SAME_TITLE_SHARE, NEWS_TEXT_MATCH_KINDS, SAME_OUTLET, SUMMARY_CHARACTERS)
from evidence.news_reader_settings import ORDERS, PERSON, SAME_NEWS_DAYS
from evidence.settings import (
    CANDIDATE_BLUESKY_KIND,
    CANDIDATE_FEED_TYPE,
    CANDIDATE_SEARCH_KIND,
    CANDIDATE_SOCIAL_KIND
)
from evidence.news_settings import (
    BLUESKY_EMBED_NOTE,
    FEED_REPORT_COLUMNS,
    LABELLING_SHEET_SIZE,
    NAGU_FIELD_ORDER,
    NEWS_DATES_FILE,
    NOT_AN_ARTICLE_HOSTS,
    NOTICE_HOSTS,
    SOCIAL_PLATFORM_HOSTS,
    SYSTEM_WORDS
)
from evidence.sources import ARCHIVED_SOURCES, PROVISIONAL_GROUPS, candidate_rows, working_candidates
from evidence.registry_tables import page_name
from evidence.x_reader import post_title

ATOM = "{http://www.w3.org/2005/Atom}"
LINK = re.compile(r"""href=["'](https?://[^"']+)["']""")
POST_LINK = re.compile(r"""href=["'](https?://[^"']+)["'][^>]*>\s*\[link\]""")  # a Reddit post's own link
TAGS = re.compile(r"<[^>]+>")


def host_id(address):
    """A source ID from an address: its host name, without a leading "www.", as the candidate list writes it."""
    host = (urlsplit(address).hostname or "").lower()
    return host.removeprefix("www.")


def when(text):
    """A feed's date (RFC 822 in RSS, ISO 8601 in Atom) as UTC "YYYY-MM-DDTHH:MM:SSZ", or "" if unreadable."""
    text = (text or "").strip()
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)  # a feed that gives no zone: taken as UTC (guess)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(element, *tags):
    for tag in tags:
        found = element.find(tag)
        if found is not None and (found.text or "").strip():
            return found.text.strip()
    return ""


def parse_feed(body):
    """The items of one RSS 2.0 or Atom feed, in the order the feed lists them.

    Each item is a dict: title, link, published_at, outlet (the <source> words, if any), outlet_url (its URL),
    and summary (the feed text, for finding links in a social post and for the dashboard). Raises ValueError for
    anything that is not a feed, such as a web page.
    """
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as error:
        raise ValueError(f"not readable as a feed: {error}") from error
    if root.tag == "rss":
        items = []
        for entry in root.iter("item"):
            source = entry.find("source")
            outlet_name = (source.text or "").strip() if source is not None else ""
            title = _text(entry, "title")
            if outlet_name:
                title = title.removesuffix(f" - {outlet_name}")  # a news search adds the outlet's name to each title
            items.append({"title": title, "link": _text(entry, "link"),
                          "published_at": when(_text(entry, "pubDate", "{http://purl.org/dc/elements/1.1/}date")),
                          "outlet": outlet_name, "outlet_url": source.get("url", "") if source is not None else "",
                          "summary": _text(entry, "description", "{http://purl.org/rss/1.0/modules/content/}encoded")})
        return items
    if root.tag == f"{ATOM}feed":
        items = []
        for entry in root.iter(f"{ATOM}entry"):
            links = [link for link in entry.findall(f"{ATOM}link") if link.get("rel", "alternate") == "alternate"]
            items.append({"title": _text(entry, f"{ATOM}title"), "link": links[0].get("href", "") if links else "",
                          "published_at": when(_text(entry, f"{ATOM}published", f"{ATOM}updated")),
                          "outlet": "", "outlet_url": "", "summary": _text(entry, f"{ATOM}content", f"{ATOM}summary")})
        return items
    raise ValueError(f"not a feed: its top element is <{root.tag}>")


def _on(host, hosts):
    return any(host == name or host.endswith("." + name) for name in hosts)


def outside_link(text):
    """The link a social post gives as its source, or "" when it gives none.

    That is the post's own "[link]" when it leads off the platform; otherwise the first link in the post that
    leads off the platform to something other than a clock, an image or a video (NOT_AN_ARTICLE_HOSTS).
    """
    text = text or ""
    own = POST_LINK.search(text)
    for address in ([own.group(1)] if own else []) + LINK.findall(text):
        address = html.unescape(address)
        host = (urlsplit(address).hostname or "").lower()
        if not _on(host, SOCIAL_PLATFORM_HOSTS + NOT_AN_ARTICLE_HOSTS):
            return address
    return ""


def items_from(candidate, body, fetched_at):
    """News item records from one archived copy of a candidate's feed.

    A direct feed's items belong to its own source. A news search's items belong to the outlet it names, and a
    social post's to the page it links to: the post counts only if it holds such a link (decision 5).
    """
    records = []
    social = candidate["kind"] == CANDIDATE_SOCIAL_KIND   # its items are filed under the page they link to
    for item in parse_feed(body):
        if candidate["kind"] == CANDIDATE_BLUESKY_KIND:   # its feed gives a post's text and no title
            text = item["summary"].replace(BLUESKY_EMBED_NOTE, "").strip()
            item = {**item, "title": post_title(text), "summary": text}
        address, source_id, outlet = item["link"], candidate["source_id"], ""
        if social:
            address = outside_link(item["summary"])
            if not address:
                continue  # a post with no link to its source is not collected
            source_id = host_id(address)
        elif item["outlet_url"]:
            source_id = host_id(item["outlet_url"])
            outlet = item["outlet"]
        else:
            outlet = candidate.get("name") or source_id
        if address and item["title"]:
            records.append({"source_id": source_id, "address": address, "title": " ".join(item["title"].split()),
                            "summary": "" if social else item["summary"], "outlet": outlet,
                            "published_at": item["published_at"], "fetched_at": fetched_at,
                            "via": candidate["address"], "kind": candidate["kind"],
                            "social": social or candidate["kind"] == CANDIDATE_BLUESKY_KIND})
    return records


def true_dates():
    """{(source_id, plain title): date} for stories a news search lists under a wrong date (NEWS_DATES_FILE). By title, not
    address: Google News gives a story a new address each time it lists it."""
    with open(NEWS_DATES_FILE, newline="", encoding="utf-8") as handle:
        return {(row["source_id"], _title_key(row["title"])): when(row["published_on"]) for row in csv.DictReader(handle)}


def collected_items(archive):
    """Every news item in the archive's copies of the candidate feeds, each once, as first fetched.

    Returns (items, unreadable): unreadable lists (address, fetched_at, reason) for copies of a feed that
    could not be read as one, so a feed that has turned into a page is noticed, not skipped quietly.
    """
    # ponytail: re-reads every archived copy each call; keep a running item list when that gets slow.
    # Every feed on the list, also one that has closed since (its check_status says so): its archived items stay.
    feeds = {row["address"]: row for row in candidate_rows() if row["check_type"].startswith(CANDIDATE_FEED_TYPE)}
    seen, items, unreadable, dates = set(), [], [], true_dates()
    for version in read_versions(archive):
        candidate = feeds.get(version["address"])
        if candidate is None or not version["sha256"]:
            continue
        body = object_path(archive, version["sha256"]).read_bytes()
        try:
            found = items_from(candidate, body, version["fetched_at"])
        except ValueError as error:
            unreadable.append((version["address"], version["fetched_at"], str(error)))
            continue
        for item in found:
            if item["address"] not in seen:
                seen.add(item["address"])
                if item["kind"] == CANDIDATE_SEARCH_KIND:   # an outlet's own feed keeps its own dates
                    item["published_at"] = dates.get((item["source_id"], _title_key(item["title"])), item["published_at"])
                items.append(item)
    return items, unreadable


def systems_named(title):
    """The systems an item's title names, in SYSTEM_WORDS order."""
    return [system for system, words in SYSTEM_WORDS.items()
            if any(re.search(rf"\b{re.escape(word)}\b", title, re.I) for word in words)]


def summary_from(text, title, outlet):
    """A plain summary from feed text, cut at SUMMARY_CHARACTERS; blank when it only repeats the title."""
    cleaned = " ".join(TAGS.sub(" ", html.unescape(text or "")).split())
    title = " ".join((title or "").split())
    outlet = " ".join((outlet or "").split())
    if not cleaned:
        return ""
    if title and cleaned.casefold().startswith(title.casefold()):
        tail = cleaned[len(title):].strip(" -—|·")
        if not tail or (outlet and tail.casefold() == outlet.casefold()):
            return ""
    if len(cleaned) <= SUMMARY_CHARACTERS:
        return cleaned
    cut = cleaned[:SUMMARY_CHARACTERS + 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,.;:-") + "…"


def category_of(title, summary):
    """The first category whose words match the title, then the summary, else "other"."""
    title, summary = title or "", summary or ""
    for category, words in NEWS_CATEGORIES.items():
        if category == "other":
            continue
        for word in words:
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", title, re.I):
                return category
    for category, words in NEWS_CATEGORIES.items():
        if category == "other":
            continue
        for word in words:
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", summary, re.I):
                return category
    return "other"


def dashboard_systems(title):
    named = systems_named(title)
    return [page_name(system) for system in named]


def _moment(text):
    stamp = when(text)
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def _too_old(item, newest_fetched):
    if newest_fetched is None:
        return False
    published = _moment(item.get("published_at", ""))
    if published is None:
        return False
    return published < newest_fetched - timedelta(days=NEWS_MAX_AGE_DAYS)


def _item_systems(item):
    named = dashboard_systems(item.get("title", ""))
    if named or item.get("kind", "") not in NEWS_TEXT_MATCH_KINDS:
        return named
    # Feed text may hold markup: match on its words only.
    return dashboard_systems(re.sub(r"<[^>]+>", " ", html.unescape(item.get("summary", ""))))


def claim_items(items):
    """Archived items in the latest-news shape source-record checking reads."""
    rows = []
    for item in items:
        constellations = []
        for system in _item_systems(item):
            if system and system not in constellations:
                constellations.append(system)
        summary = summary_from(item.get("summary", ""), item.get("title", ""), item.get("outlet", ""))
        rows.append({
            "source_id": item.get("source_id", ""),
            "address": item.get("address", ""),
            "published_at": item.get("published_at", ""),
            "title": item.get("title", ""),
            "category": category_of(item.get("title", ""), summary),
            "constellations": constellations,
        })
    return rows


def _grade_tables():
    confirmed = {row["source_id"]: row for row in read_source_grades()}
    provisional = {}
    for row in candidate_rows():
        provisional.setdefault(row["source_id"], row)
    return confirmed, provisional


def _source_grade(source_id, confirmed, provisional):
    """(grade, standing, reason, who graded it). A source nobody graded has no grade: its record gives it one only through a
    pull request (evidence/source_record.py)."""
    if source_id not in confirmed and not provisional.get(source_id, {}).get("proposed_grade"):
        source_id = SAME_OUTLET.get(source_id, source_id)   # another address of an outlet: the outlet's grade
    if source_id in confirmed:
        row = confirmed[source_id]
        return row["reliability"], "confirmed", row["reason"], row["graded_by"]
    row = provisional.get(source_id, {})
    if row.get("proposed_grade"):
        return row["proposed_grade"], "provisional", row.get("grade_reason", ""), ""
    return "", "not graded", "", ""


def _title_key(title):
    """A title written plainly: entities and letter styles (𝐍𝐚𝐯𝐈𝐂) undone, apostrophes dropped, quotes, dashes and other
    punctuation made spaces, lower case, single spaces. Google News lists one article under titles that differ only so.
    Letters, digits and combining marks are kept by Unicode category, not by \\w, which drops the vowel signs of Hindi
    (काम and कामा would read alike)."""
    text = unicodedata.normalize("NFKC", html.unescape(title or "")).casefold()
    text = re.sub(r"['’‘`]", "", text)   # ISRO's and ISROs are one word
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    return " ".join(kept.split())


def _notice_source_id(source_id):
    source_id = (source_id or "").lower()
    for host in NOTICE_HOSTS:
        if source_id == host or source_id.endswith("." + host):
            return host
    return ""


def _nagu_field(text, label):
    """One field's value: from after "LABEL:" to the next known label, in whatever order the notice gives them.
    text is upper case (labels are matched without regard to case)."""
    start = text.find(f"{label}:")
    if start < 0:
        return ""
    start += len(label) + 1
    ends = [text.find(f"{other}:", start) for other in NAGU_FIELD_ORDER if other != label]
    return text[start:min([at for at in ends if at >= 0], default=len(text))].strip()


def notice_fields(text):
    """Fields of one operator notice from feed description text, or None when it names no satellite by name.

    satellites lists every one named under SATELLITE AFFECTED (a notice may name several); ALL or N/A names none."""
    cleaned = " ".join(TAGS.sub(" ", html.unescape(text or "")).split()).upper()
    number = _nagu_field(cleaned, "NAGU NUMBER")
    satellites = [name for name in re.findall(r"[A-Z]+\d+", _nagu_field(cleaned, "SATELLITE AFFECTED"))]
    if not number or not satellites:
        return None
    end = _nagu_field(cleaned, "END DATE EVENT (UTC)")
    return {
        "number": f"NAGU {number}",
        "type": _nagu_field(cleaned, "NAGU TYPE"),
        "subject": _nagu_field(cleaned, "NAGU SUBJECT"),
        "satellites": satellites,
        "signals": _nagu_field(cleaned, "SIGNAL(S) AFFECTED"),
        "start": _nagu_field(cleaned, "START DATE EVENT (UTC)"),
        "end": "" if end == "N/A" else end,
        "referenced": _nagu_field(cleaned, "NAGU REFERENCED TO"),
    }


def _notice_rank(number):
    match = re.search(r"(\d+)\s*$", number or "")
    return int(match.group(1)) if match else -1


def operator_notices(items):
    """{satellite: notice} from every archived item on a notice host; the highest notice number wins."""
    out = {}
    for item in items:
        host = _notice_source_id(item.get("source_id", ""))
        if not host:
            continue
        fields = notice_fields(item.get("summary") or item.get("title", ""))
        if fields is None:
            continue
        row = {**fields, "address": item.get("address", ""), "published_at": item.get("published_at", "")}
        for name in row["satellites"]:
            if _notice_rank(row["number"]) >= _notice_rank(out.get(name, {}).get("number")):
                out[name] = row
    return out


def same_title(a, b):
    """True when two plain titles (_title_key) are one article: equal, or one the start of the other and long enough."""
    shorter, longer = sorted((a, b), key=len)
    return shorter == longer or (len(shorter) >= max(NEWS_SAME_TITLE_PREFIX, NEWS_SAME_TITLE_SHARE * len(longer))
                                 and longer.startswith(shorter))


def text_key(address, title, summary):
    """What one AI reading belongs to: an address and the text shown for it. New text is a new item to read."""
    return address, hashlib.sha256(f"{title}\n{summary}".encode()).hexdigest()


def gives_orders(text):
    """Whether an item's text gives a reader or a model orders, in plain or styled letters."""
    return bool(ORDERS.search(unicodedata.normalize("NFKC", text)))


def latest_news(items, answers=None, hold=True):
    """A latest-news dict for the dashboard file, capped per constellation.

    answers (evidence/news_reader.py run()) are the AI readings that passed our checks, by text_key: an item with one is
    listed and grouped by it, any other by our keyword rules. None when nothing is read by AI. With answers, an item whose
    text gives orders stays off the page (hold) until a person has read it."""
    def shown_summary(item):
        return summary_from(item.get("summary", ""), item.get("title", ""), item.get("outlet", ""))

    def answer_for(item):
        return answers.get(text_key(item.get("address", ""), item.get("title", ""), shown_summary(item))) if answers else None

    def systems_of(item):
        said = answer_for(item)
        if hold and answers is not None and (said["outcome"] == "held" if said else gives_orders(f"{item.get('title', '')}\n{shown_summary(item)}")):
            return []
        if not said or said["outcome"] == "held":
            return _item_systems(item)
        return said["constellations"] if said["item_use"] == "page" else []

    confirmed, provisional = _grade_tables()
    counts = {page_name(system): 0 for system in SYSTEM_WORDS}
    picked, used_sources = [], set()
    fetched = [_moment(item.get("fetched_at", "")) for item in items]
    newest_fetched = max((moment for moment in fetched if moment), default=None)
    def by_person(item):
        return (answer_for(item) or {}).get("model", "").startswith(PERSON)

    def near(item, other):
        one, two = _moment(item.get("published_at", "")), _moment(other.get("published_at", ""))
        return not (one and two and abs(one - two) > timedelta(days=SAME_NEWS_DAYS))

    taken_off = [(_title_key(item.get("title", "")), item) for item in items
                 if by_person(item) and answer_for(item)["item_use"] != "page"]

    def copy_of_taken_off(item):
        """The same headline elsewhere, about the same time, that no person has read for itself."""
        return bool(taken_off) and not by_person(item) and any(
            near(item, off) and same_title(_title_key(item.get("title", "")), title) for title, off in taken_off)

    def rank(item):
        return by_person(item), not item.get("social")

    # Items that would not be shown go before the duplicate check, so they never take the place of one that would.
    recent = [item for item in items if not _too_old(item, newest_fetched) and systems_of(item) and not copy_of_taken_off(item)]
    newest_first = sorted(recent, key=lambda item: item["published_at"] or item["fetched_at"], reverse=True)
    deduped, keys = [], []
    for item in newest_first:
        key = _title_key(item.get("title", ""))
        # ponytail: compares with every kept title (a few hundred); index by first words if the feed grows to thousands
        # A person's reading stands for the copies of its own days only: a title that comes back later is news again.
        at = next((i for i, held in sorted(enumerate(keys), key=lambda one: not by_person(deduped[one[0]])) if same_title(key, held)
                   and (near(item, deduped[i]) or not (by_person(item) or by_person(deduped[i])))), None)
        if at is None:
            keys.append(key)
            deduped.append(item)
            continue
        if rank(item) > rank(deduped[at]):
            deduped[at] = item
    for item in deduped:
        address = item.get("address", "")
        if not (address.startswith("http://") or address.startswith("https://")):
            continue
        constellations, open_slots = [], []
        for system in systems_of(item):
            if system not in constellations:
                constellations.append(system)
            if counts[system] < NEWS_ITEMS_PER_SYSTEM:
                open_slots.append(system)
        if not open_slots:
            continue
        source_id = item.get("source_id", "")
        grade, standing, _, _ = _source_grade(source_id, confirmed, provisional)
        summary, said = shown_summary(item), answer_for(item)
        picked.append({
            "constellations": open_slots,
            "category": category_of(item.get("title", ""), summary),
            "title": item.get("title", ""),
            "summary": summary,
            "outlet": item.get("outlet") or source_id,
            "source_id": source_id,
            "address": address,
            "published_at": item.get("published_at", ""),
            "fetched_at": item.get("fetched_at", ""),
            "via": item.get("via", ""),
            "grade": grade,
            "grade_standing": standing,
            # Only the answer goes out, never which model gave it or what it cost. named: the constellations
            # its text names, which the source's grade is counted by (evidence/article_claims.py).
            **({"impact": said["news_group"], "impact_words": said["kind_words"] or "", "named": _item_systems(item)}
               if said and said["outcome"] == "passed" else {}),
        })
        for system in open_slots:
            counts[system] += 1
        used_sources.add(source_id)
    sources = {}
    for source_id in sorted(used_sources):
        grade, standing, reason, graded_by = _source_grade(source_id, confirmed, provisional)
        confirmed_row = confirmed.get(source_id, {})
        provisional_row = provisional.get(source_id, {})
        sources[source_id] = {
            "name": confirmed_row.get("name") or provisional_row.get("name") or source_id,
            "kind": provisional_row.get("kind", ""),
            "grade": grade,
            "grade_standing": standing,
            "reason": reason,
            "graded_by": graded_by if standing == "confirmed" else "",
            "note": provisional_row.get("note", ""),
        }
    seen = [item["fetched_at"] for item in items if item.get("fetched_at")]
    return {
        # The archive last saw news at this fetch time. It stays unchanged when nothing else changed.
        "generated_at": max(seen) if seen else "",
        "items": picked,
        "sources": sources,
        "rules": {category: list(words) for category, words in NEWS_CATEGORIES.items()},
        "notices": operator_notices(items),
        # Items an answer keeps off the page, so they stay off when the next run cannot read the answers.
        **({"left_out": sorted(key for item in items if not _too_old(item, newest_fetched) and _item_systems(item)
                               and ((said := answer_for(item)) and said["item_use"] != "page" or copy_of_taken_off(item))
                               for key in [list(text_key(item.get("address", ""), item.get("title", ""), shown_summary(item)))])} if answers else {}),
    }


def feed_report(archive, run_log="archive"):
    """FEED_REPORT_COLUMNS for every feed of the news, social and X groups, from the archive and its run log.

    runs counts the runs of the feed's group (or of every group) in the run log; copies counts the copies kept,
    each one a change. An item names a system when its title holds one of SYSTEM_WORDS.
    """
    items, _ = collected_items(archive)
    versions = read_versions(archive)
    jobs = [line["job"] for line in read_runs(archive, run_log)]
    feeds = {row["address"] for row in working_candidates() if row["check_type"].startswith(CANDIDATE_FEED_TYPE)}
    rows = []
    for group in PROVISIONAL_GROUPS:
        runs = sum(job in (f"archive {group}", "archive all") for job in jobs)
        for address in (address for address in ARCHIVED_SOURCES.get(group, ()) if address in feeds):
            copies = sum(row["address"] == address and bool(row["sha256"]) for row in versions)
            found = [item for item in items if item["via"] == address]
            naming = sum(bool(systems_named(item["title"])) for item in found)
            rows.append(dict(zip(FEED_REPORT_COLUMNS, [
                address, group, runs, copies, f"{copies / runs:.2f}" if runs else "", len(found), naming,
                f"{naming / len(found):.2f}" if found else ""])))
    return rows


def labelling_sample(items, size=LABELLING_SHEET_SIZE):
    """About `size` recent items spread across the six systems, newest first within each.

    Takes one item per system in turn, so a system with few items gives what it has and the rest come from the
    others. An item that names no system is left out; one that names several counts for the first. The same
    title from two feeds is taken once.
    """
    newest_first = sorted(items, key=lambda item: item["published_at"] or item["fetched_at"], reverse=True)
    queues = {system: [] for system in SYSTEM_WORDS}
    titles = set()
    for item in newest_first:
        named = systems_named(item["title"])
        key = item["title"].lower()
        if named and key not in titles:
            titles.add(key)
            queues[named[0]].append(item)
    sample = []
    while len(sample) < size and any(queues.values()):
        for system, queue in queues.items():
            if queue and len(sample) < size:
                sample.append({"system": system, **queue.pop(0)})
    return sample
