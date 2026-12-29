"""Settings for the latest-news file the dashboard reads."""
from collections import OrderedDict
from datetime import date
from pathlib import Path

# The branch that holds the latest-news file for the dashboard.
NEWS_BRANCH = "news-data"
# The latest-news file name on that branch.
NEWS_FILE_NAME = "latest_news.json"

# The newest items kept per constellation. At 150, NavIC's own news back to October 2026 no longer fitted once AI moved it there
# from GPS (28 Dec 2026).
NEWS_ITEMS_PER_SYSTEM = 200
# Items published longer ago than this stay in the archive but are left out of the latest-news file.
NEWS_MAX_AGE_DAYS = 365
# The summary is cut at this many characters.
SUMMARY_CHARACTERS = 300
# These feed kinds may match systems from feed text when the headline names none.
NEWS_TEXT_MATCH_KINDS = ("Substack feed", "newsletter feed", "X account", "Bluesky account")

# News collection runs on this cadence.
NEWS_CYCLE_HOURS = 3
# Two titles are one article when, written plainly (quotes, punctuation, case and letter styles set aside), they are the
# same or one is the start of the other and at least this long: a headline cut short ("...") or with the outlet's name
# added ("– Tech Times") is still the same article. The start must also be most of the longer title: "ISRO successfully
# launches NVS-03 satellite" is another outlet's shorter headline, not a cut-off copy of "...; India's NavIC system restored".
NEWS_SAME_TITLE_PREFIX = 40
NEWS_SAME_TITLE_SHARE = 0.7
# An item is new when it was published after the reader's last visit, less this many hours: a feed can carry an article
# a few hours after it went out. One published days earlier and found late (Google News re-lists old articles) is not new.
NEWS_NEW_GRACE_HOURS = 2 * NEWS_CYCLE_HOURS
# News older than this is shown as late.
NEWS_LATE_HOURS = 7

# ---- How a source's record moves its grade (evidence/source_record.py; approved 28 Dec 2026). The letters are the Admiralty
# code, which gives no number of reports and no share that must hold. So every number here is our own choice, and the News
# page says so.
# The share of its reports that must be right, at the one-sided 99% lower bound, for a source to hold each grade.
GRADE_BARS = {"A": 0.90, "B": 0.90, "C": 0.75, "D": 0.50}
# The chance the bound allows of being wrong. 1%, not 5%: the record is looked at again after every launch.
GRADE_BOUND_ERROR = 0.01
# A grade falls only after this many different events a source reported were confirmed wrong by a person.
GRADE_FALL_MIN_WRONG = 3
# More automatic changes than this in one week are more likely a fault than news: then all of them wait for a person.
GRADE_MOVES_PER_WEEK = 3
# Questions one weekly proposal puts to a person, and the characters its text may have (GitHub takes 65,536); the others wait.
GRADE_QUESTIONS_PER_WEEK, PROPOSAL_MAX_CHARACTERS = 10, 60_000
PROPOSAL_NEW_EVENTS_SHOWN = 20   # the table in the same pull request holds them all
# The accounts of the author of GCAT, the list launches are checked against: his reports are not checked against it.
LAUNCH_LIST_AUTHOR = {"planet4589.org", "x.com/planet4589"}
# How the catalogue names a navigation satellite whose launch failed: it gives those no programme.
FAILED_NAVIGATION_NAMES = {"GPS": r"^(Navstar |GPS I)", "GLONASS": r"^(Glonass|Uragan)", "Galileo": r"^Galileo",
                           "BeiDou": r"^(Beidou|Compass)", "NavIC": r"^(NVS|IRNSS)-", "QZSS": r"^(QZS-|Michibiki)"}
# Before this day the weekly job only reports what it would change: the runs of 3, 10, 17 and 24 January 2027.
GRADE_MOVES_FROM = date(2027, 1, 31)
# Launches and reports older than this many days no longer count: five years, since we see about five launches a year.
RECORD_WINDOW_DAYS = 1826
# A report of a launch counts from this many days before it (time zones) to this many after.
LAUNCH_DAYS_BEFORE = 1
LAUNCH_DAYS_AFTER = 10
# A report this many days after a launch is late: it gives no credit, and is not asked about either.
LAUNCH_LATE_DAYS = 30
# A launch missing from the list is asked about only once the list is this many days newer than the article.
LAUNCH_LIST_LEAD_DAYS = 14
# No grade moves while the list of launches is older than this many days.
LAUNCH_LIST_MAX_AGE_DAYS = 7
# Sites where many publishers post, under any of their addresses (m.facebook.com): no one source's record.
SHARED_PLATFORMS = {"facebook.com", "instagram.com", "linkedin.com", "msn.com", "reddit.com", "threads.net", "tiktok.com", "x.com",
                    "yahoo.com", "youtube.com"}
# One outlet under another address: its site and its own accounts are one source, under the address on the right.
SAME_OUTLET = {
    "x.com/SpaceflightNow": "spaceflightnow.com", "x.com/GPSWorld": "gpsworld.com", "x.com/RussianSpaceWeb": "russianspaceweb.com",
    "x.com/esa": "esa.int", "x.com/isro": "isro.gov.in", "x.com/LMSpace": "lockheedmartin.com",
    "news.lockheedmartin.com": "lockheedmartin.com", "investors.lockheedmartin.com": "lockheedmartin.com",
    "static.pib.gov.in": "pib.gov.in", "bbc.co.uk": "bbc.com", "economictimes.indiatimes.com": "m.economictimes.com",
    "m.rediff.com": "rediff.com", "xinhuanet.com": "english.news.cn", "newsroom.arianespace.com": "x.com/Arianespace",
    "x.com/EU4Space": "euspa.europa.eu", "x.com/iSpaceFlight_in": "indianspaceflight.in",
    "youtube.com/@indianspaceflight_in": "indianspaceflight.in",
}
# Corroboration counts only within this many days after the claim.
CORROBORATION_DAYS = 30
# Only these grades may corroborate another source's claim.
CORROBORATING_GRADES = ("A", "B")
# This marks grades set by the weekly source-record job and approved on the Approvals page.
RECORD_GRADED_BY = "the source record (weekly job), approved on the Approvals page"
# This marks a grade the weekly job changed by itself, under the rule above.
RECORD_MOVED_BY = "the source record, by its rule"
# A grade the record set and a person corrected. The record may still move it; a grade the team set stays with the team.
RECORD_CORRECTED_BY = "the source record, corrected by hand"
# A rejected move is proposed again only after this many more checked claims for that source.
REJECTED_WAIT_CLAIMS = 3

# Rules for category names by words in the headline, then the summary (first match wins).
NEWS_CATEGORIES = OrderedDict([
    ("launch", ("launch", "launched", "launches", "launching", "lift-off", "liftoff", "lifts off", "into orbit",
                "put into orbit", "rocket", "launch vehicle", "H3", "Long March", "Falcon 9", "Soyuz", "Ariane",
                "PSLV", "GSLV", "Vulcan")),
    ("satellite status and outages", ("outage", "outages", "anomaly", "failure", "failed", "fails", "fault",
                                      "malfunction", "out of service", "unhealthy", "unusable", "decommissioned",
                                      "retired", "end of life", "lost", "clock failure", "degraded")),
    ("signal and service", ("signal", "signals", "jamming", "jammed", "spoofing", "spoofed", "interference",
                            "accuracy", "service", "services", "open service", "high accuracy", "PPP", "SBAS",
                            "augmentation", "authentication", "frequency", "L1", "L5", "E6", "timing")),
    ("programme and policy", ("contract", "contracts", "funding", "budget", "agreement", "policy", "programme",
                              "program", "regulation", "minister", "ministry", "government", "procurement",
                              "strategy", "award", "awarded", "modernisation", "modernization", "plan", "plans")),
    ("other", ()),
])

# Impact on health and service: how the News page groups items (evidence/news_stories.py impact()) when AI did not read an item
# (evidence/news_reader.py). These are our keyword rules.
# Each impact's words are its own below plus every word of the categories it names (NEWS_CATEGORIES). Checked in
# IMPACT_CHECK_ORDER on the headline, then on the feed text; the first impact with a matching whole word wins. A
# headline that matches nothing but names a satellite or mission (NVS-03, SV10, QZS-7; not a notice number) takes
# IMPACT_OF_AN_ID. Anything else is background.
NEWS_IMPACTS = OrderedDict([
    ("affects service now", {
        "categories": ("satellite status and outages", "signal and service"),
        "words": ("NAGU", "NANU", "notice advisory", "advisory", "health", "healthy", "restore", "restores", "restored",
                  "revive", "revives", "revived", "reviving", "revival", "slips", "setback", "blackout",
                  "no longer working", "in-orbit upgrade", "in-orbit upgrades")}),
    ("changes the constellation", {
        "categories": ("launch",),
        "words": ("in orbit", "to orbit", "reaches orbit", "intended orbit", "geosynchronous orbit", "orbit raising",
                  "orbit-raising", "manoeuvre", "manoeuvres", "maneuver", "maneuvers", "enter service", "enters service",
                  "join the fleet", "joins the fleet", "deploys", "deployed", "places", "activated", "commissioned",
                  "decommissioned", "retired", "retires", "end of life", "slot", "spare", "spares", "refuel", "refuels",
                  "refuelled", "refueled", "new satellites")}),
    ("plans and policy", {
        "categories": ("programme and policy",),
        "words": ("order", "orders", "ordered", "procures", "contracted", "funds", "second generation",
                  "second-generation", "G2", "next generation", "next-generation", "white paper", "summit", "ownership",
                  "takes over", "spectrum", "FCC", "GAO", "talks", "replacement")}),
    ("background", {"categories": ("other",), "words": ()}),
])
# A launch or a retirement changes the constellation before it changes the service, so it is checked first.
IMPACT_CHECK_ORDER = ("changes the constellation", "affects service now", "plans and policy")
IMPACT_OF_AN_ID = "changes the constellation"

# What the pages call each impact. A word such as "signal" puts a story in the first, so its name claims no effect on service.
IMPACT_LABELS = {"affects service now": "Signals and service", "changes the constellation": "Changes the constellation",
                 "plans and policy": "Plans and policy", "background": "Background"}

# State news agencies, graded only by how the stories already in the news file quote them (evidence/news_stories.py
# agency_ledger()). Their sites are never opened or added as sources: a story quotes one when a report in it comes from
# one of its hosts (as Google News or another feed already pointed to it) or names it in its headline, feed text or outlet.
# {agency: (country, words named, hosts)}. Add a provincial outlet here when one appears.
STATE_AGENCIES = OrderedDict([
    ("Xinhua", ("China", ("Xinhua",), ("news.cn", "xinhuanet.com"))),
    ("CGTN", ("China", ("CGTN",), ("cgtn.com",))),
    ("China Daily", ("China", ("China Daily",), ("chinadaily.com.cn",))),
    ("Global Times", ("China", ("Global Times",), ("globaltimes.cn",))),
    ("People's Daily", ("China", ("People's Daily", "People’s Daily"), ("people.cn", "people.com.cn"))),
    ("China News Service", ("China", ("China News Service", "ECNS"), ("ecns.cn", "chinanews.com.cn"))),
    ("CCTV", ("China", ("CCTV",), ("cctv.com",))),
    ("TASS", ("Russia", ("TASS",), ("tass.com", "tass.ru"))),
    ("RIA Novosti", ("Russia", ("RIA Novosti",), ("ria.ru",))),
    ("Roscosmos statements", ("Russia", ("Roscosmos",), ("roscosmos.ru",))),
])

# Stories on the News page: items that say the same thing are shown once, with every source that said it
# (evidence/news_stories.py). Two headlines tell one story when they share a mission or satellite ID (NVS-03,
# GSLV-F18, SV10), or share at least STORY_SHARED_WORDS words that are not common in that constellation's news,
# making up at least STORY_SHARE of the shorter headline. Items in a story share an impact, and each is
# published within STORY_DAYS of one already in it.
STORY_DAYS = 10
STORY_SHARE = 0.5
STORY_SHARED_WORDS = 2
# A word in more than this share of the shown items (and in more than 3) says nothing about which story it is.
STORY_COMMON_SHARE = 0.15
# Headlines sharing at least this share of all their words are the same story, even when those words are common.
STORY_NEAR_SAME = 0.8
# A story's own words, marked on the page: in at least this share of its reports (and in at least 2).
STORY_TOLD_SHARE = 0.25
# A headline longer than this (a social post, a whole first paragraph) heads a story only when every report's is.
STORY_HEADLINE_CHARACTERS = 120
STORY_STOP_WORDS = frozenset(
    "a an the and or of to in on for with by from at as is are be its it this that new into over after says say "
    "will has have how why what who more than up out about via amid".split())

# X accounts (kind "X account" in source_candidates.csv), read through twitterapi.io (key: TWITTERAPI_IO_KEY).
# twitterapi.io shut down for good on 19 Dec 2026 (every address answers 410 service_discontinued), so X is no longer
# scheduled. The reader and every archived post stay; a replacement is the founder's decision.
X_SERVICE_CLOSED = "2026-12-19"
X_LAST_READ = "2026-12-19T06:56:41Z"   # the archive's last good X run (runs/archive.csv, 'archive x', result ok)
X_API_URL = "https://api.twitterapi.io/twitter/tweet/advanced_search"
# Only posts that name a navigation system (or an NVS satellite: "NVS-03") are read.
X_POST_WORDS = "(GPS OR BeiDou OR Galileo OR GLONASS OR NavIC OR IRNSS OR NVS OR QZSS OR Michibiki)"
# Each read covers this many days back, so a missed run loses nothing.
X_READ_DAYS = 2
# A post (X or Bluesky) has no headline: its first words, cut here, stand in for one.
POST_TITLE_CHARACTERS = 120
# What Bluesky's own feed writes in place of a quoted post, a picture or a link card. It is not the outlet's words.
BLUESKY_EMBED_NOTE = "[contains quote post or other embedded content]"

# A social post's own platform. A link to one of these is not a link to the post's source.
SOCIAL_PLATFORM_HOSTS = ("reddit.com", "redd.it", "redditmedia.com", "redditstatic.com")
# Links in a post that are not an article to check: countdown clocks, image hosts, videos. Skipped when
# looking for the post's source (an r/ISRO launch thread's first link was a countdown clock, 19 Oct 2026).
NOT_AN_ARTICLE_HOSTS = ("timeanddate.com", "imgur.com", "youtube.com", "youtu.be", "twitch.tv",
                        # another social post is a pointer too, never the source (r/roscosmos, 19 Oct 2026)
                        "x.com", "twitter.com", "facebook.com", "instagram.com", "linkedin.com", "t.me")

# One collected news item (issue 13): a pointer to an article, read from a feed. Not a claim; nothing here decides.
# source_id: who published the article (for a discovery or social feed, the linked page's host, decision 5);
# via: the feed it was read from; fetched_at: when our archive first held it.
NEWS_ITEM_COLUMNS = ["source_id", "address", "title", "published_at", "fetched_at", "via"]

# One row per archived feed, measured from the archive (issue 13): how often a copy changed per run of its group
# (to set cadence), and the share of its items that name a navigation system (a first signal-to-noise measure,
# until the hand-labelled set gives a better one). Measurements only: no grade or cadence changes by itself.
FEED_REPORT_COLUMNS = ["via", "group", "runs", "copies", "copies_per_run", "items", "items_naming_a_system",
                       "share_naming_a_system"]

# The hand-labelled set for choosing a claim-extraction model (issue 15, week 1). Kept here, beside the
# source lists, until the extraction step decides where its test data lives.
LABELLING_SHEET_FILE = Path(__file__).resolve().parent / "labelling_sheet.csv"
# Stories a news search lists under a wrong date, with the date on the publisher's own page (page, read_on). In December 2026
# ESA moved its site to new addresses, and Google News dated its old stories as new; it can date an edited page so too.
NEWS_DATES_FILE = Path(__file__).resolve().parent / "news_dates.csv"
LABELLING_SHEET_COLUMNS = ["system", "title", "source_id", "published_at", "address", "claims_in_this_item", "none"]
LABELLING_SHEET_SIZE = 30
# For a new-satellite finding, a news item in the launch window counts only when its title also names the satellite
# or says it launched (whole words, any case): naming the system alone matched unrelated articles (R809, 26 Oct 2026).
NEWS_LAUNCH_WORDS = ("launch", "launched", "launches", "liftoff", "lifts off", "lifted off")

# Words that put an item under a system, for spreading the sheet across all six. Matched as whole words,
# any case. A cheap pointer, not the relevance filter: an item may name several systems or none.
SYSTEM_WORDS = {
    "GPS": ("GPS", "Navstar"),
    "GLONASS": ("GLONASS",),
    "Galileo": ("Galileo",),
    "BeiDou": ("BeiDou", "Compass navigation"),
    "QZSS": ("QZSS", "Michibiki", "QZS"),
    "NavIC": ("NavIC", "IRNSS", "NVS-01", "NVS-02", "NVS-03"),
}

# Operator notices in archived feed text (Galileo NAGU today). host → the notice kind prefix in notice_fields.
NOTICE_HOSTS = {"gsc-europa.eu": "NAGU"}
NAGU_FIELD_ORDER = (
    "NAGU TYPE", "NAGU NUMBER", "NAGU SUBJECT", "NAGU REFERENCED TO",
    "START DATE EVENT (UTC)", "END DATE EVENT (UTC)", "SATELLITE AFFECTED",
    "SPACE VEHICLE ID", "SIGNAL(S) AFFECTED", "EVENT DESCRIPTION",
)
