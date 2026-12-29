"""System design, for the administration console: one picture of the whole system, each part explained when clicked,
and one item followed from a source to the change a person approves.

The page is ui/components/system_design.html (plain JavaScript, no network); the words are here. They are a summary of
docs/system-design.md, the settings files and the workflows, as of 27 Dec 2026: a pull request that changes how the
system works changes this file too, as it changes that page. Text reaches the page as JSON escaped by embed() and is
put in with textContent, so it is never read as markup.
"""
from datetime import date, datetime
from pathlib import Path
import re

from almanac.settings import EXPORT_SINGLE_COPY_NIGHTS
from evidence import jobs, source_overview, sources
from evidence.console_settings import (ALMANAC_EXPORT_WORKFLOW, ARCHIVE_WORKFLOW, COVERAGE_MAP_WORKFLOW, LIVE_FILES_WORKFLOW,
                                       ORBIT_AGES_WORKFLOW, REGISTRY_UPDATE_WORKFLOW, RINEX_CHECK_WORKFLOW, UERE_MAP_WORKFLOW, UPDATE_TLE_WORKFLOW)
from evidence.news_settings import GRADE_MOVES_FROM, GRADE_MOVES_PER_WEEK, X_LAST_READ, X_SERVICE_CLOSED
from evidence.settings import (CANDIDATE_BLUESKY_KIND, BACKOFF_FIRST, BACKOFF_LONGEST, DOWNLOAD_TRIES, MAX_COPY_BYTES, MIN_GAP_BETWEEN_DOWNLOADS,
                               WAIT_BETWEEN_TRIES_SECONDS)
from ui.components.frame import embed, fill

PAGE_FILE = Path(__file__).with_name("system_design.html")


def _schedule_word(workflow_file, group):
    crons = jobs.schedules(workflow_file).get(group, [])
    return jobs.schedule_words(crons[0]) if crons else ""


def _daily_times(words):
    found = re.fullmatch(r"daily (.+)", words or "")
    return [part.strip() for part in found.group(1).split(",")] if found else []


def _daily_time(words):
    times = _daily_times(words)
    return times[0] if times else words


def _hourly_words(words):
    found = re.fullmatch(r"every (\d+) hours from (\d{2}:\d{2})", words or "")
    return f"every {found.group(1)} hours" if found else words


def _duration_words(delta):
    seconds = int(delta.total_seconds())
    if seconds % 86400 == 0:
        days = seconds // 86400
        return f"{days} day{'s' if days != 1 else ''}"
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''}"
    if seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def _twice_daily(workflow_file):
    """A job with a line for each of its times: "23:30 and 07:15"."""
    return " and ".join(_daily_time(jobs.schedule_words(cron)) for cron in jobs.schedules(workflow_file)[""])


def _schedule_label(group):
    return {"orbital": "orbits"}.get(group, group)


_SCHEDULES = jobs.schedules(ARCHIVE_WORKFLOW)
_ARCHIVE_GROUPS = list(_SCHEDULES)
_CATALOGUES_SCHEDULE = _schedule_word(ARCHIVE_WORKFLOW, "catalogues")
_ORBITAL_SCHEDULE = _schedule_word(ARCHIVE_WORKFLOW, "orbital")
_NEWS_SCHEDULE = _schedule_word(ARCHIVE_WORKFLOW, "news")
_REGISTRY_SCHEDULE = _schedule_word(REGISTRY_UPDATE_WORKFLOW, "")
_OVERVIEW = source_overview.overview()
_CANDIDATE_COUNT = _OVERVIEW["candidates"]
_AWAITING_COUNT = sum(row["group"] == "awaiting a grade" for row in source_overview.source_rows())
_NEWS_SOURCE_COUNT = len(sources.ARCHIVED_SOURCES["news"])
_X_ACCOUNT_COUNT = len(sources.ARCHIVED_SOURCES["x"])
_BLUESKY_COUNT = sum(row["kind"] == CANDIDATE_BLUESKY_KIND for row in sources.working_candidates())
_X_ACCOUNT_WORD = "account" if _X_ACCOUNT_COUNT == 1 else "accounts"
_X_CLOSED = (lambda d: f"{d.day} {d:%b %Y}")(date.fromisoformat(X_SERVICE_CLOSED))   # 19 Dec 2026
_X_LAST_READ = (lambda t: f"{t.day} {t:%b %H:%M}")(datetime.fromisoformat(X_LAST_READ.replace("Z", "+00:00")))   # 19 Dec 06:56
_CELESTRAK_GAP_WORDS = _duration_words(MIN_GAP_BETWEEN_DOWNLOADS["celestrak.org"])
_REGISTRY_WEEKDAY_EACH = _REGISTRY_SCHEDULE.split()[0].removesuffix("s")   # "Sundays 01:00" gives "Sunday"

# Each part: (name, built | unused (built, not in use yet) | planned | key (where a person decides), in simple terms, key technical details,
# limits and risks, where it lives). The keys are the boxes' ids in the page's picture.
PARTS = {
    "igs": ("IGS satellite file", "built",
            "The International GNSS Service's list of every navigation satellite: which spacecraft is which, its signal ID, its block.",
            ["Copied into the archive by the documents job",
             f"The registry is rebuilt from the archived copy each {_REGISTRY_WEEKDAY_EACH}",
             "Graded B: a scientific body"],
            ["One file with one maintainer (DLR, for IGS); if its layout changes, the rebuild stops and says so"],
            "evidence/igs_metadata.py · scripts/build_registry.py"),
    "gcat": ("GCAT catalogue", "built",
             "One expert's catalogue of every object launched, with owner, state and dates: a second opinion on each satellite, and the Library's counts.",
             [f"Archived daily at {_daily_time(_CATALOGUES_SCHEDULE)} UTC, after its own daily rebuild",
              "Graded C: widely cited, not an institution"],
             ["Its author updates some dates patchily, so its status is read as his latest word, not a live one"],
             "evidence/gcat.py · evidence/catalogue_check.py"),
    "cel": ("Orbit records: CelesTrak and Space-Track", "built",
            "Where every satellite is: published orbit records (two-line elements). The dashboard's orbit maths starts here.",
            [f"CelesTrak: only the collector downloads its GNSS group, {_ORBITAL_SCHEDULE} UTC, never sooner than {_CELESTRAK_GAP_WORDS} apart, CelesTrak's own limit",
             "The dashboard asks neither: it reads the collector's copy of CelesTrak's records, and a job's of Space-Track's newer ones, in the Almanac",
             "Space-Track, with a login: a year of history, the list of recent launches, and a newer record where CelesTrak's is two days old, asked for by one job (live-files.yml), at most once an hour",
             "CelesTrak is graded B"],
            ["If the newest copy cannot be read, the dashboard keeps its last one and says since when it has been failing",
             "Space-Track allows one download of current records an hour, and one account per person"],
            "data/celestrak.py · data/spacetrack.py · evidence/settings.py"),
    "live": ("Broadcast files and operators' notices", "built",
             "What each satellite says of itself in its own navigation message, and what its operator says about it. Jobs read these directly, not through the collector.",
             ["Navigation messages: BKG's real-time, hourly and IGS daily files",
              f"A job (live-files.yml) reads the first two {_schedule_word(LIVE_FILES_WORKFLOW, '')} UTC and sends the newest health of every satellite to the Almanac, where the pages read it",
              "Operators: Galileo's status page and its notices (NAGU), and the GPS advisory and its notices (NANU)",
              "For the maps: the newest global ionosphere map, from CODE or else ESA"],
             ["The daily file is often late, so it stands in only where the live files do not give a satellite",
              "GLONASS, BeiDou, QZSS and NavIC: no operator's page is read for status, only the broadcast health flag"],
             "data/broadcast_live.py · scripts/live_files.py · almanac/gsc.py · almanac/nanu.py · ui/uere_settings.py"),
    "news": ("News and official feeds", "built",
             "Operator pages, advisories, specialist press and newsletters: what people say about the satellites.",
             [f"{_CANDIDATE_COUNT} candidate sources, {_AWAITING_COUNT} with a proposed grade waiting for approval",
              f"{_NEWS_SOURCE_COUNT} read {_hourly_words(_NEWS_SCHEDULE)}; a copy is kept only when the page changed",
              f"{_X_ACCOUNT_COUNT} X {_X_ACCOUNT_WORD} were read through twitterapi.io until it shut down for good on "
              f"{_X_CLOSED}; last read {_X_LAST_READ} UTC. Their archived posts stay",
              f"{_BLUESKY_COUNT} Bluesky accounts are among them: each is an outlet's own, and counts as that outlet, never as a second source",
              "Substack newsletters arrive by email and are read as feeds from feeds.opengnss.org (Substack refuses GitHub's servers)",
              "Reddit is no longer read: its feeds answer 404 since 18 Nov 2026. Its archived posts stay",
              "An AI model reads each item once: which constellation, what kind of news, which group on the News page, and for a launch the rocket and satellites. "
              "Our checks refuse an answer whose words are not in the item, or a launch our list does not have; then our keyword rules decide. The News engine page shows each model's results, time and cost, in all and week by week",
              "The News page shows them. They change no satellite's record; each Sunday the launches and status reports a source got right or wrong are counted, one launch once",
              f"That record changes a source's grade by a written rule: up to D, or down by one, by itself, at most {GRADE_MOVES_PER_WEEK} a week "
              f"and each through its own pull request; anything higher, or a grade the team set, a person decides. Only reported until {GRADE_MOVES_FROM.day} {GRADE_MOVES_FROM:%b %Y}"],
             ["Some fail in every run; the Jobs page shows which",
              "The model or the Almanac fails: the news is published as before, by our keyword rules and the answers already in the file, and the job says so",
              "Two tracker sites are never fetched, by a rule in the settings"],
             "evidence/source_candidates.csv · evidence/news.py · evidence/news_reader.py"),
    "job": ("Collector", "built",
            "On a timer it visits every source within that source's limits, keeps a copy of anything new, and writes one line per run saying how it went.",
            [f"Runs on GitHub Actions, started on time by the clock Worker; {len(_ARCHIVE_GROUPS)} schedules: {', '.join(_schedule_label(group) for group in _ARCHIVE_GROUPS)}",
             f"Up to {DOWNLOAD_TRIES} tries per download, {WAIT_BETWEEN_TRIES_SECONDS} s apart; a site that refuses is left for {_duration_words(BACKOFF_FIRST)}, doubling up to {_duration_words(BACKOFF_LONGEST)}",
             f"Copies over {MAX_COPY_BYTES // (1024 * 1024)} MB are not kept"],
            ["A start waits while another archive run is going; GitHub keeps only one waiting, so a third start cancels the waiting one"],
            "evidence/schedule.json · .github/workflows/archive.yml · evidence/archive.py"),
    "hc": ("Healthchecks.io", "built",
           "A watchdog outside GitHub: it emails when a run fails, or does not arrive at all, and when the clock fails to start a job.",
           ["Each scheduled job, and the Almanac's status job, reports its result at the end",
            "The clock Worker reports each tick that started a job, or failed to, to the check clock",
            "The server reports its updates and its hourly copy of the orbit history",
            "Nothing is sent until its key is set: a GitHub secret for the runs, a Worker secret for the clock, a file on the server"],
           ["It reports whether a job ran and ended well, not whether its figures are right"], ".github/workflows/*.yml · cloudflare/clock/ · server/"),
    "arc": ("Archive", "built",
            "The memory: every copy ever fetched, dated and never overwritten, so any claim can be traced back to exactly what a source said, and when.",
            ["A separate private repository", "Each copy is named by its fingerprint (a SHA-256 hash), so an unchanged page is never stored twice",
             "versions.csv lists every change; runs/ holds the run logs this console reads",
             "It holds a year of orbit records from Space-Track; the dashboard's server copies them every hour, checks them and swaps them in whole",
             f"almanac/parts/ holds the Almanac's backup, one part a night, each written once. A whole copy of every table is kept beside the parts for their first {EXPORT_SINGLE_COPY_NIGHTS} nights, fewer if a file nears GitHub's 100 MB limit"],
            ["It grows for ever; moving it to object storage is parked (issue 45) until its size matters"],
            "the …-archive repository · evidence/archive.py"),
    "regjob": ("Registry job", "built",
               "Once a week it rebuilds the satellite tables from the archived IGS file and, if anything changed, proposes the change in plain words.",
               [f"{_REGISTRY_SCHEDULE} UTC, after that day's fetch",
                "Opens one pull request labelled 'decision: registry update' and starts the tests on it"],
               ["It never writes to the main copy itself"], ".github/workflows/registry-update.yml"),
    "store": ("Query store", "unused",
              "A small database made from the archive, the registry and the source grades, for questions like 'what has been said about this satellite'.",
              ["SQLite, built from scratch by a script that a person runs; no job builds it and no page reads it",
               "Its tables follow the evidence model: source, document, claim, event, observation"],
              ["Out of date from the day after it is built",
               "Disposable by design: losing it loses nothing"], "scripts/build_store.py · evidence/store.py · evidence/store_schema.sql"),
    "orb": ("Orbit checks and history", "built",
            "Three jobs on the orbit records: one compares each with the satellite's own broadcast orbit and reads its health flag, one measures how old they are, one keeps a year of them.",
            [f"Orbit record check, {_schedule_word(RINEX_CHECK_WORKFLOW, '')} UTC: reads the IGS daily navigation file (BKG's hourly copy on a day without it), stations' files and our orbit records. It publishes health flags, fitted orbits and the signals heard on the branch orbit-checks",
             f"Orbit ages, {_schedule_word(ORBIT_AGES_WORKFLOW, '')} UTC: writes to the archive, and an email goes out when a satellite's newest record is too old",
             f"Orbit history, {_schedule_word(UPDATE_TLE_WORKFLOW, '')} UTC and when a satellite is added: 365 days from Space-Track, kept in the archive. The server copies it every hour"],
            ["Check fails: orbit-checks keeps its last files, which carry their day, and the clock starts the job again once",
             "Ages fails: no page changes. History fails, or its copy to the server: the last whole history stays in use"],
            "scripts/orbit_record_gap.py · scripts/orbit_ages.py · scripts/update_orbit_history.py · server/history-pull.sh"),
    "maps": ("Coverage and position-error maps", "built",
             "Two jobs work out ahead of time, for every place and through the day, how well a receiver could find its position. The pages work out only the satellite geometry at the places they list.",
             [f"Position error, {_twice_daily(UERE_MAP_WORKFLOW)} UTC, for the Geometry page: branch uere-data. Galileo's satellites take Galileo's own ionosphere correction, NeQuick-G; the rest take GPS's",
              f"Coverage, {_twice_daily(COVERAGE_MAP_WORKFLOW)} UTC, for Overview and for each satellite's dependability: branch coverage-data",
              "The evening run makes tomorrow's file; the morning run makes today's again with a newer ionosphere map",
              "The dashboard reads a day's position-error file once and holds its numbers, until the Almanac has a newer one",
              "They read the orbit records, which satellites the Almanac says are in service, the orbit-checks files, the broadcast file and the ionosphere map"],
             ["Morning run fails: the file made the evening before is used. With none for today, Overview shows yesterday's with its date and Geometry says no data",
              "The pages hold three days; older maps are in the kept files, and no page reads those yet"],
             "scripts/uere_map.py · scripts/coverage_map.py · ui/coverage_data.py"),
    "data": ("Data branches", "built",
             "Small public files on GitHub, one branch for each kind, so that a job reads what another has finished instead of working it out again. The dashboard reads the same files in the Almanac.",
             ["orbit-data: CelesTrak's newest records, when they changed",
              "news-data: the News page's items, when they changed",
              "orbit-checks, coverage-data and uere-data: from the orbit check and the two map jobs",
              "almanac: the status and risk engines' unsent and sent writes, and the last snapshot that passed its check",
              "The jobs send the same orbit, news, orbit-check and map files to the Almanac"],
             ["Never delete a branch: the jobs read them by name"],
             "branches of this repository"),
    "kept": ("Kept files", "built",
             "Every file the pages are given, day and night: maps, orbits, orbit checks, news, and the live files every 15 minutes and every hour. It is the record that lets a past day be looked up later.",
             ["The Almanac's Worker stores a second copy of each file a job sends, as it came and named by its fingerprint (SHA-256), and one line for each send: which files, when, from which run",
              "The pages' own list still holds three days of each map",
              "For each night's position-error maps also what they were made from: the ionosphere map, the broadcast ionosphere coefficients, and every satellite counted with its orbit record, accuracy and signals. The day can be worked out again from that alone, for any place",
              "Private: no public address reads it. It can be opened later; what has been public can never be taken back",
              "The same file sent twice is stored once",
              "About 10 GB a year (an estimate from the files of 28 December 2026). With the Almanac's snapshots, stored compressed, the free 10 GB are full between late August and early November 2027"],
             ["No page and no job reads it yet",
              "One copy, in Cloudflare R2; the nightly backup does not include it",
              "A copy that fails never holds back the pages: the job tries it again, then ends red, and its check emails"],
             "cloudflare/almanac/files.js · R2 bucket almanac-snapshots, folder kept/"),
    "eng": ("Status, risk and scores", "built",
            "The engines that judge: is each satellite in service, how much risk it carries, and one score for each satellite and constellation.",
            ["Status, then risk: after every orbit record check that finished, a failed one included, and when a registry table changes",
             "Status reads the operators' notices, the broadcast files, the registry and the orbit history; risk reads that status, design lives, launch dates checked against SATCAT, and the plane each satellite is measured in",
             "Every risk finding stays and the worst word wins; the risk card under a constellation's score shows the word, its planes and why",
             "Scores (health × dependability): after each orbit run, status run and coverage map, and when their code changes, by the pages' own code. Each is stored in the Almanac when it changes"],
            ["Status or risk fails: the last ones stay, and the dashboard says how old the status is. If an operator's page cannot be read, no status changes in that run",
             "Scores fail: every page keeps the last stored ones and says of when they are. A release with a new rule waits until its scores are stored"],
            "almanac/ · scripts/almanac_*.py"),
    "alm": ("The Almanac", "built",
            "The one record of what each source said, what we measured, and what we hold to be true, with the reason for every value shown. Nothing in it is ever edited.",
            ["Cloudflare D1 (SQLite) behind one Worker at almanac.opengnss.org; engines write only through its API, one transaction per request",
             "Engines write assertions; a separate decider writes decisions, each naming every assertion it used, beat, or was confirmed or contradicted by",
             "Operating status: a person's reviewed exclusion first, then the operator's own notices (Galileo's status page and NAGU, the GPS NANU in force), then the broadcast health flag",
             "The database refuses UPDATE and DELETE; a wrong row is withdrawn by a retraction row with a reason and a name",
             "After each write an immutable, hashed snapshot with each decision's winning evidence goes to R2; the dashboard reads only that and keeps the last good copy",
             "It also hands out the files the jobs publish for the pages, each checked by its fingerprint (SHA-256): the dashboard fetches them there and nowhere else, keeps the last good copy of each for when the Almanac does not answer, and uses a file only when its SHA-256 is the one in the list",
             "Reads are open, except how each engine did its work",
             "The news engine's own record: a row for each time a model reads an item: which model, what it cost, how long it took, whether our checks passed the answer, and a person's own reading where there is one. Only the answer is public",
             f"Backed up {_schedule_word(ALMANAC_EXPORT_WORKFLOW, '')} UTC: each night adds one part to the private archive with only the new rows. It is kept only if all parts, joined, hold the same rows as the live record and restore into SQLite. D1 can also go back to any minute of the last 30 days"],
            ["The dashboard counts satellites from the status decisions; a satellite with no decision has no data",
             "Down: status and risk writes wait in their outbox for the next run, and the dashboard keeps its last good snapshot. The clock Worker starts a silent status engine or scores job again once, and reports scores that stay silent"],
            "cloudflare/almanac/ · almanac/ · scripts/almanac_export.py · docs/almanac.md"),
    "ext": ("Claim extraction", "planned",
            "Reading each new article and pulling out the statements it makes about a satellite, for example 'satellite X has been retired'.",
            ["Issue 15, about 20 hours (a guess)",
             "A language model will extract the statements; ordinary code, never the model, decides what happens next"],
            ["Waiting on a choice of model and a spending ceiling"], "issue 15"),
    "pr": ("Pull request", "key",
           "The one record of every change. A change is proposed, the tests run on it, a person approves it, and merging it is the moment it goes live.",
           ["GitHub pull requests in Open-GNSS/GNSS-Constellation-Health-Monitoring-System", "The tests run on every pull request, on Python 3.11; GitHub merges nothing into main until they pass, whoever asks",
            "GitHub refuses a push that holds a known kind of key or password, and lists packages with known faults",
            "Approving in this console writes the decision on it, then merges it"],
           ["No job changes reference data without one"], "GitHub · evidence/decisions.py"),
    "tab": ("Registry tables", "built",
            "The answer to 'which satellite is which': every identifier of a spacecraft tied to one master ID, and who held each signal ID when.",
            ["Plain-text tables: satellites, signal IDs, catalogue, the dashboard's tracked list, planned launches and their rockets' record", "Jobs and this console change them through a pull request",
             "The dashboard reads each table once and keeps it; a new version brings new ones"],
            ["The Almanac's status engine decides which satellites are in service from written rules"],
            "registry/*.csv"),
    "bar": ("The bar and labels", "unused",
            "How sure we are. Written rules, not judgement, label an item confirmed, probable or unconfirmed.",
            ["The rules are built and tested, but nothing is labelled yet: they wait for claim extraction",
             "A grade-A source clears the bar alone",
             "Grade B clears with a second independent source, or with our own orbit data agreeing", "Social posts never corroborate"],
            ["The rules are a starting proposal, to be confirmed with the team"], "evidence/confidence.py · evidence/settings.py"),
    "prop": ("Change proposals", "planned",
             "When a statement clears the bar and would change the registry (status, slot, signal ID or retirement), the system opens a pull request for a person.",
             ["Issue 16, about 12 hours", "One proposal per event; a second report of the same event joins it",
              "The rule is ordinary code with a test for each clause"],
             ["Specialist press and general news never trigger one on their own"], "issue 16"),
    "dash": ("Dashboard", "built",
             "The team's view of the satellites: where each one is, whether it is where it should be, and how good positioning is from any place.",
             ["Streamlit, with the orbit maths in SGP4 and Skyfield",
              "Reads its tracked satellites from the registry, a year of orbits from the server's copy of the archive, and all else from the Almanac: newest orbits, broadcast health, orbit checks, maps and news as files, status, risk and scores as its snapshot",
              "Works a score out itself only for a reader who moved a limit or uses a Space-Track login of their own",
              "An open page counts down to the next orbit check in the browser and asks the server about every five minutes. The first page to ask after the check is due makes it; the others follow within five minutes",
              "Public at dashboard.opengnss.org, on the server opengnss (a Google Compute Engine e2-micro)"],
             ["If the Almanac does not answer, it keeps the last copy it read and says from when"],
             "dashboard.py · views/ · ui/"),
    "rel": ("Releases", "built",
            "How a merged change reaches visitors: the new version is tried beside the old one, and visitors move to it only when every page opens.",
            ["Every 5 minutes the server takes the newest commit of main whose four checks have passed, and builds it in a folder of its own",
             "The new version starts as a second copy and every page is opened there first; a copy that fails is stopped, and no visitor sees it",
             "Home's scores in it are compared with those visitors see; a release that changes them much is refused, unless the score rule has a new name",
             "The version before keeps running for about 15 minutes. If a page of the new one fails twice and the one before is fine, visitors and the console go back to it, and no release goes live until a person lets one through",
             "The console restarts on the same version, after the dashboard",
             "The Cloudflare Workers are put live by a person, with one command after their tests"],
            ["While GitHub does not answer, or a commit is not tested yet, visitors keep the version they have; after an hour it alerts",
             "If memory is short, the update waits",
             "It goes back one version, never further; anything older is done by hand",
             "For the first 10 releases it only reports that it would have gone back"],
            "server/update.sh · server/tested_commit.py · server/compare_copies.py · scripts/open_pages.py · docs/infrastructure.md"),
    "mail": ("Contact inbox", "built",
             "Messages to the team, from the dashboard's Contact us form and from contact@opengnss.org, read in this console.",
             ["Both arrive at the Cloudflare Worker opengnss-newsletters, which keeps them privately",
              "An attachment waits for a virus scan before anyone can open it (contact-scan.yml, started when the inbox is opened)",
              "Replies go from a person's own email"],
             ["A daily limit on messages keeps the inbox usable"],
             "cloudflare/newsletters/ · ui/contact.py · .github/workflows/contact-scan.yml"),
    "admin": ("Administration console", "key",
              "This console: what the system is doing, all in one place, and the place a person approves changes.",
              ["Google sign-in with an allow-list; one GitHub token, kept in the console's secrets",
               "Reads GitHub's record of jobs, issues and pull requests, and the archive's run logs",
               "Every change it makes goes out as a pull request"],
              ["Shared copy at console.opengnss.org, on an Apple M1 computer; its standby is the e2-micro",
               "The Ask page needs a model: DeepSeek's hosted one when its key is in the secrets, which each question is then sent to, or an Ollama on the same computer"],
              "admin.py · console/ · evidence/decisions.py"),
    "host": ("Hosting and the domain", "built",
             "Where each part runs, and the project's own name on the internet, opengnss.org, so addresses outlive any one person's account.",
             ["opengnss.org is held in the project's own Cloudflare account, which answers for every name under it",
              "Every address uses https: a plain http link is sent on to https, with TLS 1.2 or newer",
              "dashboard.opengnss.org: one Google Compute Engine e2-micro (always-free tier); console.opengnss.org: an Apple M1 computer. Each has its own Cloudflare Tunnel and pulls main every 5 minutes",
              "feeds.opengnss.org: a Cloudflare Worker turns the posts Substack signed into feeds; the same Worker keeps the contact inbox, privately",
              "almanac.opengnss.org: the Almanac, a third Cloudflare Worker with its D1 database and R2 snapshots (Workers Paid, $5 a month)",
              "The jobs run on GitHub Actions; a second Cloudflare Worker, the clock, starts them on time from evidence/schedule.json",
              "Code, tables and approvals live on GitHub"],
             ["The dashboard's server is small: 1 GB of memory plus 1 GB of swap"],
             "server/ · cloudflare/newsletters/ · cloudflare/clock/ · cloudflare/almanac/ · docs/infrastructure.md"),
    "plan": ("Backend made ready for the AI layer", "planned",
             "Making the server and the Almanac ready for more work.",
             ["Each problem is measured before a fix is chosen, and the gain after it"],
              ["Being built since 27 Dec 2026: a lighter dashboard server. It joins its own box when it is live"], "pull requests to come"),
}

# Following one item: (what happens, the parts it lights, the arrows it lights).
STEPS = [
    ("A source publishes or changes something", ["news"], []),
    ("The collector fetches it on its schedule, within the source's limits", ["job"], ["src-job"]),
    ("A copy is kept, named by its fingerprint, only if it changed", ["arc"], ["job-arc"]),
    ("Planned: statements about satellites are pulled out of it", ["ext"], ["arc-ext"]),
    ("Planned: each statement is judged against the bar: confirmed, probable or unconfirmed", ["bar"], ["ext-bar", "store-bar"]),
    ("Planned: if it clears the bar and changes the registry, a pull request is opened", ["prop", "pr"], ["bar-prop", "prop-pr"]),
    ("A person approves it here; merging updates the registry, and the dashboard follows", ["admin", "pr", "tab", "rel", "dash"],
     ["admin-pr", "pr-tab", "tab-rel", "rel-dash"]),
]


def payload():
    """What the picture shows: the parts and the follow-one-item steps (no live figures; those sit outside the iframe)."""
    return {"parts": {key: {"name": p[0], "kind": p[1], "simple": p[2], "tech": p[3], "limits": p[4], "where": p[5]}
                      for key, p in PARTS.items()},
            "steps": [{"words": words, "nodes": nodes, "edges": edges} for words, nodes, edges in STEPS]}


def system_design_html(tokens_css, font):
    """The finished page: the console's colours first, the data last so it is never searched for placeholders."""
    return fill(PAGE_FILE.read_text(encoding="utf-8"), payload(), __TOKENS__=tokens_css, __FONT__=font,
                __NEWS_READ__=f"{_NEWS_SOURCE_COUNT} read {_hourly_words(_NEWS_SCHEDULE)}".replace(" hours", " h"),
                __ARCHIVE_SCHEDULES__=f"{len(_ARCHIVE_GROUPS)} schedules", __REGISTRY_TIMES__=f"{_REGISTRY_SCHEDULE} UTC")


def facts_strip_html(tokens_css, font, facts):
    """Live figures read from GitHub, shown under the picture so the diagram never waits on the network."""
    facts_json = embed([{"figure": figure, "words": words} for figure, words in facts])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
__TOKENS__
*, *::before, *::after {{ box-sizing: border-box; }}
html, body {{ margin: 0; background: var(--pane); color: var(--ink); font: 13px/1.45 __FONT__; }}
.facts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); border: 2px solid var(--outline); box-shadow: var(--hard); }}
.facts div {{ padding: 8px 12px; border-right: 1px solid var(--edge); border-top: 4px solid var(--c-info); min-width: 0; }}
.facts b {{ display: block; font-size: 22px; font-weight: 800; line-height: 1.2; }}
.facts span {{ color: var(--muted); }}
</style></head><body><div class="facts" id="facts"></div><script>
const FACTS = {facts_json};
function el(tag, text) {{ const e = document.createElement(tag); if (text !== undefined) e.textContent = text; return e; }}
for (const f of FACTS) {{ const d = el("div"); d.append(el("b", f.figure), el("span", f.words)); document.getElementById("facts").append(d); }}
// The frame takes the page's own height, so the console scrolls as one page and nothing scrolls inside the frame.
// Streamlit 1.54 ignores "streamlit:setFrameHeight" from these frames, but they share the page's origin (as live_pipeline).
function fitFrame() {{
  if (!window.frameElement) return;
  const parts = [...document.body.children].filter((e) => e.tagName !== "SCRIPT");
  const bottom = Math.max(0, ...parts.map((e) => e.getBoundingClientRect().bottom + window.scrollY));
  window.frameElement.style.height = Math.ceil(bottom) + 12 + "px";   // room for the hard shadow
  window.frameElement.dataset.fitted = "";
}}
if ("ResizeObserver" in window) {{ const fitter = new ResizeObserver(fitFrame); [document.body, ...document.body.children].forEach((e) => fitter.observe(e)); }}
fitFrame();
</script></body></html>""".replace("__TOKENS__", tokens_css, 1).replace("__FONT__", font, 1)
