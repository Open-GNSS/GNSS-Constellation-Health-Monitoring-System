# The Almanac

One traceable record of what each source said, what we measured, and what we hold to be true. It lives in the
Cloudflare D1 database `almanac`, behind one Worker, `opengnss-almanac` (`cloudflare/almanac/`), at
`https://almanac.opengnss.org`. The schema is [`cloudflare/almanac/migrations/0001_core.sql`](../cloudflare/almanac/migrations/0001_core.sql);
read its comments first. Migration [`0002_risk.sql`](../cloudflare/almanac/migrations/0002_risk.sql) adds risk for satellites, planes and constellations;
[`0003_declared_use.sql`](../cloudflare/almanac/migrations/0003_declared_use.sql) adds what a source declares a satellite is used for;
[`0004_score.sql`](../cloudflare/almanac/migrations/0004_score.sql) adds the score the dashboard shows;
[`0006_news_reading.sql`](../cloudflare/almanac/migrations/0006_news_reading.sql) adds the news engine's own record ([News readings](#news-readings)).

- **Engines write assertions** (what a source said or we measured). **The decider writes decisions** (what we hold,
  the rule that chose it, and every assertion it used, beat, or was confirmed or contradicted by).
- **Nothing is edited.** Create = a new row; update = a newer row; delete = a retraction. The database refuses
  UPDATE, DELETE, and any insert that would take a key already held (so `INSERT OR REPLACE` cannot delete a row).
- **The dashboard reads only the snapshot**, keeps the last good copy on disk, and says how old it is. With no copy
  nothing is scored: without the statuses Galileo would read 100 in place of 84. Only a job then reads the one last
  checked and saved on GitHub (`snapshot.json`, branch `almanac`).
- **No engine posts by itself.** Every write goes through `almanac/client.py`: outbox first, retries, receipt.

## The writers (v1)

| Writer | Runs | Writes | Code |
|---|---|---|---|
| Identity sync (token `registry`) | `.github/workflows/almanac-status.yml`, first in every run (after each RINEX check, and by hand): the only identity writer | constellations, planes, slots, blocks, launches, satellites, their PRN, NORAD and COSPAR identifiers, slot periods (only when a slot changed), and the sources. A NORAD or COSPAR number first learned is held from launch; a corrected one is a new dated row. A satellite's block and launch are fixed once written: changing them is a migration | `almanac/identity.py`, `scripts/almanac_identity.py` |
| Status engine (token `status`) | `.github/workflows/almanac-status.yml`: after every RINEX check that finished, a failed one included (it then reads the last `orbit_gap.json` published), when a change to `registry/` reaches `main`, and when the clock's watchdog starts it | `operating_status` and `lifecycle_phase` assertions for every tracked satellite, from the sources below | `almanac/status.py`, `scripts/almanac_status.py` |
| Risk engine (token `risk`) | the same job, after the status decider receipt | projected `risk` assertions for tracked satellites, every registry plane and constellation, including the evidence behind each finding | `almanac/risk.py`, `scripts/almanac_risk.py` |
| Registry facts (token `registry`) | the same job, last, after risk, and when `registry/` changes on `main` | `declared_use` assertions, one per row of `registry/declared_use.csv`, only when what they say changed. Failing here never stops status or risk, but the job and its report fail | `almanac/facts.py`, `scripts/almanac_facts.py` |
| Scores (token `registry`) | `.github/workflows/almanac-scores.yml`: after each orbit copy, after `almanac-status.yml`, after the coverage map, and when the code a score is made by changes on `main`. Every run counts everything again | `score` assertions: a satellite's when anything its pages show of it changed, a constellation's also when an input did, with what each was made from. Together they hold all that `summary()` returns, and Home's next-manoeuvre line. It stores nothing while a status that was read waits to be decided. Its decisions follow in the same run. **Every page shows them** (see Reads) | `scripts/almanac_scores.py`, counted by `ui/scores.py` |
| Decider (token `decider`) | the same job, after each engine's receipt | a decision per entity and kind when its value or rule changed; risk, registry facts and scores also renew when their evidence changes, and an operating status when the operator's notice behind it (NANU, NAGU number) changes, naming every input's part | `almanac/decider.py` |

All writers but the scores keep their outbox on the branch `almanac` (`outbox/<engine>/`), pushed before and after
sending; never delete that branch. The scores' outbox lasts one run: a score not sent is worked out again by the next run. `almanac-status.yml` reports to the Healthchecks.io check `almanac-write`.

**Sources** (`almanac/settings.py` › `SOURCES`): `registry-left-out` (a person's reviewed exclusion, origin
`person`), `gsc-status` (the European GNSS Service Centre Galileo constellation status page and its NAGU notices,
origin `operator`), `gps-nanu` (the US Coast Guard Navigation Center's GPS operational advisory and its NANUs, origin
`operator`), `broadcast-messages` (the operator's broadcast health flag in the satellite's newest messages, from BKG's
hourly and real-time navigation files, origin `operator`), `broadcast-health` (the same flag in the daily
navigation file, via BKG, IGS's or on a day without one BKG's hourly copy, for a satellite the live files do not give, origin `operator`), `commissioning` (our orbit check: new and still moving to its slot, or parked under 30 days, origin
`opengnss`), `catalogue` (no signal ID today and operations ended, from the IGS metadata and GCAT, origin `gcat`), `isro-satellite-list` (ISRO's
list "Satellites launched so far", origin `operator`: what it says each NavIC satellite is used for, in its own words), `score-engine` (the dashboard's own count, origin `opengnss`).

**Rules, in written order** (`STATUS_RULES`, `LIFECYCLE_RULES`; version 2 moved the operating-status rules down one for the
GSC rule; version 3 reads rule 2 for GPS from NAVCEN too; version 4 reads rule 3 from each satellite's newest message;
the first rule whose source said something decides):

| | operating_status | lifecycle_phase |
|---|---|---|
| 1 | a person's exclusion | a person's exclusion |
| 2 | the operator's own status: Galileo from its status page at GSC (USABLE: in service; NOT USABLE or NOT AVAILABLE: not usable); GPS from the NANUs in force at NAVCEN (below) | our commissioning check (on its way: drifting to slot; parked under 30 days: commissioning) |
| 3 | the operator's broadcast flag (healthy: in service; unhealthy: not usable) | the operator's broadcast flag (operational) |
| 4 | our commissioning check (testing) | no signal and operations ended (retired) |
| 5 | no signal and operations ended (retired) | nothing decides: unknown |
| 6 | nothing decides: **unknown**, never in service | — |

Every other assertion about the same satellite and kind is kept as an input: `confirms` or `contradicts` when it
comes from another origin than the winner's, `beat` when from the same origin (for two operator sources, the beaten
input's `why` names the rule that outranked it).

**When a status began.** `valid_from` is the start of the unbroken run of the same value, never the day a rule, a notice
or a newer message said it again (`scripts/almanac_status.py` › `starts`, over the decider's own sent batches). A run that
reaches 16 Dec 2026, our first record, means "since at least". A source that dates the value earlier (a notice) still wins.

**A fact a person approves** (`almanac/facts.py`) is a row of a `registry/` table. The job writes it here with its
source, and pages read it back with `facts.held`, never from the table. With no snapshot, or one from before the kind was
first written, `held` gives the checkout's own rows. A row taken out of the table is decided unknown.

**The content check** (`almanac/content_check.py`, last in the job) reads the snapshot just written: one current value per
satellite and kind, a status for every satellite followed, no PRN, NORAD or COSPAR number held twice, a source and
evidence behind every value, every satellite in the registry, and every approved fact held as the
registry has it. Any fault fails the job and its Healthchecks.io report, and the saved copy stays the last good one. More
than 15 operating statuses changing in one run (`MAX_STATUS_CHANGES`; the most so far is 4) stops the decider: nothing
changes until a person starts the job with `accept_many_changes`.

**The broadcast flag, and how old a reading may be** (version 4; why, the replay behind it and what is left:
[keeping-facts-current.md](keeping-facts-current.md)). The page and the status engine take each satellite's flag from
one place, `ui/data.py` › `with_broadcast`, over `data/broadcast_live.py` (what is read) and
`analysis/broadcast_orbit.py` › `newest_health` (which message decides). Each satellite has one broadcast assertion a
run. `observed_at` is when its message was sent, never the file's date, and a live reading's evidence names the
file, the signal ID, the message's clock reference time and the health word as written; a daily one names the day of
`orbit_gap.json`. In the live files a message changes a status only when the next one agrees. When they cannot be read, the last broadcast assertion sent
stands, with its own time, until the daily file has something newer; so does one under 24 hours old when they no longer
hear the satellite. A satellite is silent when all four live files were read, the hourly one heard its constellation at
least every 4 hours for a day and none heard it; an older word in the daily file does not bring it back. A broadcast reading older than 72 hours (`settings.MAX_AGE_HOURS`) no longer decides: it
is kept as a `beat` input that says so, and the next rule decides.

**Unreadable inputs**: an unreadable `orbit_gap.json`, GSC constellation page (a changed table, an unknown status
word) or active NAGU notice stops the status build (no batch from partial inputs): yesterday's decisions stay, the job
fails and Healthchecks `almanac-write` reports it. A notice that is read but does not date the satellite (it names
another, or no start time) still gives the table's status, dated from the time the page was read, and says so in the
evidence. Each GSC assertion's evidence names the page, the satellite, its SV ID, the status word, the NAGU number,
type, subject and page, the NAGU start and the time read; `/v1/trace/<svn>/operating_status` shows it won and the
broadcast flag it beat.

**GPS NANUs** (`almanac/nanu.py`, contract in `settings.NANU_TYPES`): NAVCEN's operational advisory
(`opsadvisory/current_opsadvisory.oa1`, issued daily) lists the NANUs in force (2A forecasts, 2B advisories, kept until 7
days after the event); the newest NANU (`nanu/current_nanu.nnu`) is added when issued on or after the advisory's day, since
the advisory lags new NANUs by up to a day. Each NANU text file (`nanu/YYYY/YYYYNNN.nnu`) gives its type, SVN, PRN and
window. A NANU another one in force references is superseded; FCSTCANC drops its reference. Per satellite the
highest-numbered NANU that says something about the time read decides: UNUSUFN and FCSTUUFN, not usable from their
start; a forecast outage (FCSTDV, FCSTMX, FCSTRESCD, FCSTEXTD), not usable inside its window and nothing before or after
(a forecast ahead is not data about today); a report (UNUSABLE, UNUNOREF, FCSTSUMM), not usable inside its window and in
service from its stop; USABINIT, in service from its start; DECOM, not usable, then retired; LAUNCH, GENERAL and LEAPSEC,
nothing. **No NANU in force is no assertion**: the broadcast flag decides. The satellite is the NANU's own SVN, never a PRN
looked up in our registry (PRNs are reused). An advisory dated more than 2 days before the read states nothing (stderr says
so). An advisory that cannot be read, an unknown NANU type, or a NANU file that is not that NANU (or whose PRN or type
differs from the advisory's line) stops the status build like GSC. Evidence names the advisory, SVN, PRN, NANU number,
type, subject, start, stop and file; evidence_sha256 hashes the NANU file. The satellite card quotes the NANU from that
evidence: "Its operator marks it not usable: NANU 2026105, from 3 Dec.", the number a dotted link to the file.

**The Geometry page's In service filter** reads the same snapshot (`ui/almanac_status.in_service_names`): only
satellites whose operating status decision is in service are counted; with no snapshot it leaves out only the
satellites set aside and says "Operating status not read". The hand-typed list it used is gone from the dashboard
(`config.INACTIVE_SATELLITES` stays for the team's earlier app, `app.py`).

**The scores on every page** are the stored ones (`ui/scores.py` `summary()`, read by `ui/stored_scores.py`): each
constellation's score, its parts and counts, and each satellite's, whole from one row and its satellites' rows. Beside the
time of the status, the page says "Scores as of 08:19 UTC", the oldest of those shown. Orbits, slots and the next
manoeuvre are still drawn from the newest records, on every page alike, so a satellite's own figures can be newer than
its score by one run of the job. When the rows cannot be used:
- *Stored by another rule, or without something this version reads.* Not shown. The last row this process could read
  stays, with its time. A new version has none yet, so it says "The score of NavIC is not worked out yet", and visitors
  stay on the version before it until the job has stored its rows, some minutes after the merge.
- *None stored, or for other satellites than the ones followed.* The same. A constellation is shown whole or not at all:
  BeiDou-3's two parts come from one run of the job.
- *The Almanac does not answer.* The last copy read stays, with its time; with no copy at all, no score.
A page never works a score out beside a stored one. Two readers get theirs worked out for them alone, all of it: one who
moved a limit in the settings, and one signed in to Space-Track with a login of their own. To look at a new rule before it
is merged, start the dashboard with `WORK_OUT_SCORES=1`: every score is then worked out as the job does.

**The dashboard** reads only the snapshot (`ui/almanac_status.py`): a satellite counts as healthy only when its
operating status is in service, its health today is 80 or more and it is in place (that it may leave service within
12 months lowers its score, never this count); "x of y" has one denominator everywhere (Home's cards and bar, Overview's header and
funnel): every satellite in service, not usable or with no data, how many are silent and how many have no data said
beside it (testing, spare and retired are outside it); the count
says how old the status is ("Operating status as of 06:41 UTC", or "Operating status not refreshed; as of …"); each
satellite's card shows its status, why, and the source. Each constellation's health is scaled by its share in service
and not silent, out of those in service, not usable and silent (`ui/almanac_status.py` `counts_in_service`), said as
"4 of 7 satellites". Outside that share: no data, set aside in a graveyard orbit, still moving to its slot, and flown as a
test (`evidence/registry_settings.py` `REGISTRY_TEST_BLOCKS`). **Silent** (`ui/data.py` `with_broadcast`) is a satellite a
source says is in use (operating status in service or not usable, or `declared_use` in use) with no
navigation message in BKG's live copies, when they cover its constellation for the whole day; when they do not, nor in the
newest IGS daily broadcast file, which held its constellation. That file says so alone for 3 days, and for as long as the
live copies hold others of the constellation: a silence already known stands until the satellite is heard. A
file that is late, unreadable or a few hours long makes no satellite silent. A satellite its operator marks not usable or
retired has a dependability of 0, so it scores 0. Silent never changes a satellite's own score
(`ui/satellite_score.py`: health × dependability): it is said beside it, and the satellite counts as neither healthy nor in
use. One with no
navigation message that no source says is in use is no data: no score, and outside the share. The daily
check says since when, from the archived daily checks (`last_heard`, `watched_from`). Home says the count
once, in one line and a bar of five parts (in service and healthy, in service and not, silent, not usable, no data); each
constellation's card has the same five parts with the same marks, the amber one's reasons named after it. With no
snapshot at all it says why and scores nothing.

## Watching and keeping it (v1)

- **The watchdog** is the clock Worker (`cloudflare/clock/`), on its existing 5-minute tick. For each engine in
  `evidence/schedule.json` › `watch` it reads the engine's last write: the snapshot pointer's `as_of` (through a service
  binding to the Almanac), or, for a row with a `branch`, that branch's newest commit from GitHub's branch API (coverage
  `coverage-data`, UERE `uere-data`, news `news-data`, orbit checks `orbit-checks`), or, for a row with a `file`, when that
  published file was last sent ([Files](#files); broadcast health `broadcast_live`). On any tick in the hour after the
  engine's cadence plus grace (status: 24 h + 6 h; news: 3 h + 4 h, when the News page says news is late) it starts
  that engine's workflow, with its group, unless GitHub already holds a run of it (of that group: archive.yml's run
  title ends ": <group>") since that moment, or this tick has just started it on its schedule (so once, with no state
  of its own, and a missed tick never loses it), and says so in the tick's report to the Healthchecks.io check
  `clock`. After that hour, a still-silent engine gets one line a day at 00:00 UTC in that report; each engine's own
  check (`almanac-write`, `coverage-map`, `uere-map`, `archive-news`, `rinex-check`) emails. A file has no check of its own, nor
  have the scores (`registry` in the pointer, 2 h + 3 h; the row says `"own_check": false`): their silence fails the check
  `clock` itself, on three ticks after that hour and then each day. No new cron trigger.
- **The nightly export** (`.github/workflows/almanac-export.yml`, started by the clock at 04:35 UTC) reads the
  snapshot pointer's version as its one cutoff and pages every table up to it with the export token. It keeps one new
  part a night in the private archive: `almanac/parts/<number>-<date>/`, with only the rows added since the part before
  it, one CSV per table that has any (`\N` for NULL; text that reads like it gets one more backslash), and `part.json`
  (the cutoff and, per table, how many rows came before, how many are here, and their SHA-256). A part is never
  rewritten; a night with no new rows keeps a part that says so. Every table is append-only and read in rowid order, so
  the number gives the order and the date only names the night. A table whose new rows pass 95 MB continues in the next
  number, the same night.
- **Every night all parts are joined**, checked against their own `part.json`, compared with the live record (row count
  and SHA-256 of every table) and restored into a fresh SQLite file built from every migration, where
  `PRAGMA foreign_key_check` must be empty and `integrity_check` ok. A missing, repeated or changed part is named, and
  then nothing in the archive changes and the job fails. So does a cutoff or a table smaller than in the copy kept.
  `almanac/parts.json` records the last verified night: its newest part, the cutoff, counts and hashes. The job reports
  to the Healthchecks.io check `almanac-export` and writes one line to the archive's `runs/almanac-export.csv`.
- **The single copy** (`almanac/<table>.csv` and `almanac/export.json`, the whole record in one file per table) is
  written beside the parts on the first ten verified nights (`EXPORT_SINGLE_COPY_NIGHTS` in `almanac/settings.py`), or
  until one of its files passes 95 MB, whichever is first. The job's own line says which. The last one stays where it
  is; its `export.json` says which night it is from.

### Joining the parts by hand

Needs a checkout of the archive, and of this repository as it was on the night of the newest part (a later migration can
add rows or columns those parts do not have); no token and no network.

1. `python scripts/almanac_export.py --archive <archive checkout> --join <new folder>`. It checks every part, writes one
   CSV per table to the new folder and restores them into a temporary SQLite file as the nightly job does. If a check
   fails, the folder is not made.
2. It ends with `Joined N part(s), <first> to <newest>: Verified M rows in 17 tables`. Check that the newest is last
   night's: with a copy of the parts alone, without `almanac/parts.json`, nothing else can tell that the end is missing.
3. Load the CSVs in the order of `RESTORE_TABLES` in the script, after applying the migrations. The rows the migrations
   seed (run 1 and the kinds) are in the CSVs too: skip those. A cell that is exactly `\N` is NULL; one with more
   backslashes before the N is text, and loses one of them. `_csv_rows` in the script reads them this way.

If a part is named as missing or changed, take that folder back from the archive's git history
(`git log -- almanac/parts/<part>`, then `git checkout --no-overlay <commit> -- almanac/parts/<part>`). If a part is named as
coming after the last verified one, no verified night wrote it: remove that folder. If the live record itself was
taken back to an earlier moment, the parts no longer match it: move `almanac/parts`, `parts.json` and `export.json`
to a folder outside `almanac/`, and the next night starts again at part 1 with the whole record.

## Tokens and roles

Each writer has its own token, a Worker secret and a GitHub secret of the same value (steps in
[infrastructure.md](infrastructure.md) › The Almanac Worker). A token can only append rows as its role, and every
row says which one wrote it.

| Worker secret | GitHub secret | Role | May write |
|---|---|---|---|
| `TOKEN_STATUS` | `ALMANAC_TOKEN_STATUS` | engine `status` | `assertions` (kinds `operating_status`, `lifecycle_phase`) |
| `TOKEN_RISK` | `ALMANAC_TOKEN_RISK` | engine `risk` | `assertions` (kind `risk` only) |
| `TOKEN_REGISTRY` | `ALMANAC_TOKEN_REGISTRY` | `registry` (identity sync, and the jobs that publish files) | `identity`, `assertions`, `retractions`, and the published files ([Files](#files)) |
| `TOKEN_DECIDER` | `ALMANAC_TOKEN_DECIDER` | `decider` | `decisions` |
| `TOKEN_NEWS` | `ALMANAC_TOKEN_NEWS` | engine `news` | `news_readings`; reads that table back, `GET /v1/export/news_reading` |
| `TOKEN_EXPORT` | `ALMANAC_TOKEN_EXPORT` | `export` | nothing; reads `GET /v1/export/...` |

An unset or empty secret matches no token. Tokens are compared in constant time.

## POST /v1/write

`Authorization: Bearer <token>`, `Content-Type: application/json`, at most 1,900,000 bytes (below D1's 2,000,000-byte row limit). One request is one D1 batch: it all
lands or nothing does. Every section is optional except `idempotency_key` and `run`.

```json
{
  "idempotency_key": "status:9f86d081884c7d65…",
  "run": {"job": "almanac-status", "code_version": "23209ef", "started_at": "2026-12-17T06:41:00Z",
          "finished_at": "2026-12-17T06:41:20Z", "result": "ok"},
  "identity": {
    "constellations": [{"id": "E", "name": "Galileo"}],
    "planes":   [{"id": "E/2", "constellation": "E", "name": "2", "orbit_class": "MEO"}],
    "slots":    [{"id": "E/2/B05", "plane": "E/2", "name": "B05"}],
    "blocks":   [{"id": "GAL-2", "constellation": "E"}],
    "launches": [{"id": "2016-030"}],
    "satellites":  [{"svn": "E210", "constellation": "E", "block": "GAL-2", "launch": "2016-030"}],
    "identifiers": [{"svn": "E210", "scheme": "PRN", "value": "E01", "valid_from": "2016-05-24T00:00:00Z"},
                    {"svn": "E210", "scheme": "NORAD", "value": "41550", "valid_from": null}],
    "slot_periods": [{"svn": "E210", "slot": "E/2/B05", "valid_from": "2026-12-17T06:00:00Z"}],
    "sources":  [{"id": "broadcast-health", "name": "Broadcast health flag (BKG daily navigation file)", "origin": "operator"}]
  },
  "assertions": [{"ref": "E210/operating_status/broadcast-health", "entity": "E210", "kind": "operating_status",
                  "value": "not usable", "valid_from": "2026-12-16T00:00:00Z", "valid_to": null,
                  "observed_at": "2026-12-16T06:00:00Z", "basis": "reported", "method": null,
                  "source": "broadcast-health",
                  "evidence": "orbit-checks:orbit_gap.json day=2026-12-16 satellite=GSAT0210 health=unhealthy",
                  "evidence_sha256": "41c0…(64 hex)"}],
  "decisions": [{"ref": "E210/operating_status", "entity": "E210", "kind": "operating_status", "value": "not usable",
                 "valid_from": "2026-12-16T00:00:00Z", "rule": "rule_3_broadcast_health", "rule_version": "2",
                 "supersedes": 1234,
                 "inputs": [{"assertion": 5678, "role": "won", "why": "the operator's own broadcast flag"}]}],
  "retractions": [{"assertion": 5678, "reason": "wrong satellite in the file", "by": "github:login",
                   "pr_url": "https://github.com/…/pull/360"}]
}
```

Identity rows that already exist **with the same content** are skipped (so the identity sync can send the whole
registry every time). One that exists with **different** content is refused: identity is append-only, and a change
to an existing row is a new migration or, for slots and identifiers, a new period.

### Checks (any failure refuses the whole request; nothing is written)

Every answer, and what the client does with the batch. The machine copy is `cloudflare/almanac/answers.json`: the
client reads its retry set from it, the Worker turns every failure into one of these rows in one function
(`write.js: classify`), and a test checks this table matches it.

| Answer | When | Client |
|---|---|---|
| 200 | Written, or an identical request (same key, same bytes) already was, even one that committed while this one was being checked: the receipt | receipt |
| 400 | Not JSON; over 1,900,000 bytes; a missing or unknown field; a value of the wrong type; `idempotency_key` not 1–200 printable characters | refuse |
| 401 | No token, or a token that matches no role | hold |
| 404 | No such route: the client's `ALMANAC_URL` is wrong | hold |
| 403 | The role may not write a section it sent | refuse |
| 409 | The same `idempotency_key` was written with different content, or by another writer; or a decision's `supersedes` is not the current decision (another decider got there first) | refuse |
| 413 | More than 5,000 rows, or more than 200 news readings, in one request | refuse |
| 422 | A check below fails, or the database itself refuses the rows (its triggers name the rule). The body lists every problem: `{"error": "refused", "problems": ["assertions[3].entity: no entity 'E299'", …]}` | refuse |
| 408 | The request timed out on the way | retry |
| 429 | Too many requests (`Retry-After`) | retry |
| 500 | Anything unexpected in the Worker; the job fails if it lasts past the run's tries | retry |
| 503 | D1, R2 or the network failed for now (a dropped connection included), the snapshot could not be published, or identity another request added between the checks and the write: send the same bytes after `Retry-After` | retry |

"refuse": the batch moves to `refused/` with its reason, never retried. "hold": the client's own setting is wrong for
every batch (the token, the URL, a redirect, a request that cannot be made), so the queue stays as it is and the job
fails until the setting is fixed. "retry": the same bytes again, with backoff,
honouring `Retry-After`. `Retry-After` is honoured within a run and not kept between runs: the Worker asks for at most
60 seconds, which a run always waits out, and runs are hours apart. Any other 5xx (Cloudflare's edge answers 502 or 504 itself) is retried too.

422 checks: every time is UTC `YYYY-MM-DDTHH:MM:SSZ` and not more than 5 minutes in the future; `valid_to` after
`valid_from`; the entity, source and kind exist (in the database or earlier in the same request); the kind applies
to the entity's type; the value fits the kind (type and allowed values); `basis` is one of reported, measured,
projected, person, and a projection carries its `method`; `evidence` is not empty and `evidence_sha256` is 64
lowercase hex when given; refs are unique within the request; no two satellites hold the same PRN at the same time
(periods end where the satellite's next period for that scheme starts); a slot period's slot is in the satellite's
constellation.

Decisions also: each input assertion exists, is not retracted, and is about the decision's entity and kind; exactly
one input is `won` and its value is the decision's value, except a decision of `unknown`, which has no winner; every
input has a `why`; `supersedes` is the current decision's id for that entity and kind (`null` only when there is
none); at most one decision per entity and kind in one request. Retractions: the assertion exists and is not already
retracted.

### Receipt

The answer is 200 only after D1 has committed the whole batch **and** a snapshot covering it is published:

```json
{"run_id": 42, "rows_written": 318, "replayed": false,
 "assertions": {"E210/operating_status/broadcast-health": 5678},
 "decisions": {"E210/operating_status": 9012},
 "snapshot": {"version": 42, "sha256": "…"}}
```

**Idempotency.** The same key with the same bytes answers the original receipt (`"replayed": true`: the same
run id, rows and ids; `snapshot` is the newest one, which covers that run) and writes nothing. The same key with different bytes is 409. If the batch committed but the snapshot could not be published,
the answer is 503 with `Retry-After`; the client's retry (same key, same bytes) publishes it and gets the receipt.

## The client (`almanac/client.py`)

1. **Outbox first.** The batch is serialised once and written, flushed to disk, to `<root>/outbox/` (a spool folder
   on the server, `outbox/<engine>/` on the engine's data branch in a GitHub job) before it is sent. Those exact
   bytes are what is sent, hashed by the API, and kept. A key already queued or sent with the same bytes is not
   queued twice; with other bytes it is refused, so a rerun asks `receipt_for(root, key)` before it builds.
2. **Replay, oldest first,** on every run, before anything new; a lock on the root keeps two callers apart.
3. **Retries:** connection errors, timeouts, 408, 429, 5xx, and a 2xx without a valid receipt (safe: the retry
   carries the same key): 6 tries over about 10 minutes, exponential backoff with jitter, and never sooner than the
   server's `Retry-After`; one longer than 10 minutes leaves the batch for the next run. Redirects are never followed
   and any other 4xx is never retried.
4. **A receipt is the end.** A receipt counts only with a positive run id, the rows, the id maps and a snapshot that
   covers the run; then the batch moves to `sent/` with `<name>.receipt.json` beside it.
5. **One bad file never blocks the rest.** A file that cannot be read, or that the API refuses, moves untouched to
   `refused/` with `<name>.reason.json` (status, the answer, when); the files behind it still send; then the job
   fails, so Healthchecks emails. An unreachable API stops the replay and leaves the queue for the next run.

## Reads

| Path | Who | Cached | Answer |
|---|---|---|---|
| `GET /v1/snapshot/latest` | anyone | 60 s | The pointer: `{"schema": "almanac-snapshot/1", "version", "sha256", "key", "published_at", "as_of"}` |
| `GET /v1/snapshot/<key>` | anyone | a year (immutable) | The snapshot file the pointer names |
| `GET /v1/trace/<entity>/<kind>` | anyone, 60 a minute per address | 5 min | The current decision, its rule and run, and each input: role, why, value, source (name, origin), evidence, observed time, retracted or not |
| `GET /v1/history/<entity>/<kind>` | anyone, 60 a minute per address | 5 min | Every decision over time, oldest first |
| `GET /v1/export/<table>?after=<rowid>&until=<run id>` | export token; the news token for `news_reading` alone | no | Up to 5,000 rows after that rowid, oldest first, with `next`; only rows written by runs up to `until` (required, and no newer than the newest run), so one cutoff gives a consistent dump without a lock |
| `GET /v1/news-readings?after=<id>` | anyone, 60 a minute per address | 60 s | The answers that passed the checks, oldest first, 500 at a time, with `next` ([News readings](#news-readings)) |
| `GET /v1/files` | anyone, 300 a minute per address with the next | 60 s | The list of current published files ([Files](#files)) |
| `GET /v1/files/<name>/<day or current>/<sha256>.json.gz` | anyone | a year (immutable) | One published file, gzipped |
| `GET /v1/health` | anyone | no | `{"ok": true}` when D1 answers |

Public reads carry public fields only: never a token, a request hash or an idempotency key.

**The snapshot** is every current decision plus identity, published to R2 (`almanac-snapshots`) after each write
as an immutable file `snapshots/<version>-<sha256>.json`, then the pointer `latest.json` is moved to it (only ever
forward: a slower write never moves it back). Its version is the newest run it covers. `published_at` is the newest recorded time among the runs it
covers (it never goes back as versions go up), and the PRN, NORAD, COSPAR and slot shown are the ones in effect then: a snapshot is a function of the database alone, so the
same version always gives the same bytes. R2 holds it gzipped, about 0.09 MB in place of 1.5 MB, and the Worker opens it for the reader: the
bytes, the key and the hash are those of the JSON itself. The older ones stay as they were stored, uncompressed.

```json
{"schema": "almanac-snapshot/1", "version": 42, "published_at": "2026-12-17T06:41:21Z",
 "as_of": {"status": "2026-12-17T06:41:20Z", "registry": "2026-12-14T09:02:10Z", "decider": "2026-12-17T06:41:40Z"},
 "constellations": [{"id": "E", "name": "Galileo"}],
 "satellites": [{"svn": "E210", "constellation": "E", "block": "GAL-2", "launch": "2016-030", "name": "GSAT0210",
                 "prn": "E01", "norad": "41550", "cospar": "2016-030B", "slot": "E/2/B05"}],
 "decisions": [{"id": 9012, "entity": "E210", "kind": "operating_status", "value": "not usable",
                "valid_from": "2026-12-16T00:00:00Z", "decided_at": "2026-12-17T06:41:40Z",
                "rule": "rule_3_broadcast_health", "rule_version": "2",
                "why": "the operator's own broadcast flag", "source": "Broadcast health flag (BKG daily navigation file)",
                "evidence": "orbit_gap.json: health=unhealthy",
                "inputs": [{"assertion": 5678, "role": "won", "why": "the operator's own broadcast flag",
                            "value": "not usable", "source": {"id": "broadcast-health", "name": "Broadcast health flag", "origin": "operator"}}]}]}
```

`as_of` is the latest finish time among each engine's `ok` runs, so the page can say "Status as of 06:41" instead of
passing old data off as current. `sha256` is of the file's bytes; a reader checks it before keeping the file.

## Files

The files the jobs publish for the pages. The dashboard fetches them here and nowhere else; most are also on their GitHub branches,
which jobs still read.

| Name | Day | Job |
|---|---|---|
| `latest_gnss` | none | `archive.yml` (orbital) |
| `latest_news` | none | `archive.yml` (news) |
| `orbit_gap`, `fitted_orbits`, `signals_heard`, `fit_accuracy` | none | `rinex-check.yml` |
| `coverage-<constellation>`, `coverage-<constellation>-fine` | yes | `coverage-map.yml` |
| `uere-<constellation>` | yes | `uere-map.yml` |
| `broadcast_live` | none | `live-files.yml`, every 15 minutes; on no branch |
| `newer_orbits` | none | `live-files.yml`, at most once an hour; on no branch |

Each is gzipped JSON in the snapshots' R2 bucket, under its own SHA-256: `files/<name>/<day or current>/<sha256>.json.gz`.
One list, `files/catalogue.json`, says which are current:

```json
{"schema": "almanac-files/1", "updated_at": "2026-12-27T14:02:31Z",
 "files": [{"name": "orbit_gap", "day": null, "key": "files/orbit_gap/current/1ae2….json.gz", "sha256": "1ae2…",
            "size": 9045, "made_at": "2026-12-27T14:02:28Z", "run": "50912345678"}]}
```

`size` and `sha256` are of the gzipped bytes; `made_at` is when the job sent it, `run` its GitHub run. A reader takes
the list, fetches the file its entry names, and keeps it only if the SHA-256 is the entry's (`almanac/files.py`
`catalogue`, `fetch`).

**A job sends in two steps** (`python -m almanac.files FILE_OR_FOLDER ... [--prefix coverage-] [--if-different]`), with the registry token:

1. `PUT` each file to its address. The Worker checks that it starts as gzip does, is at most 8 MB, and that its SHA-256 is the one in the
   address. No reader sees it yet.
2. `POST /v1/files` with `{"run", "made_at", "files": [{"name", "day", "sha256"}]}`: all of a run's files become current
   together, or none does. An older `made_at` never replaces a newer one, so runs that arrive out of order leave what
   they would have left in order. The same send again changes nothing. A day may be at most two days ahead.

Each request is tried four times, with waits of about 90 seconds in all; a refusal is not tried again. A send comes after
the job's own publishing, so one that fails takes nothing away: the job ends red and its Healthchecks.io check emails (not
for a run of all groups, started by hand). The Almanac then keeps the files it had, or, when only the last answer was lost,
has the new ones. `scripts/orbit_publish_due.py` sends the published `latest_gnss` again at the next orbital run when the
Almanac lacks it. A RINEX check that finds no new day sends the files last published on `orbit-checks`, as they are, if the
Almanac lacks them or holds others (`--if-different`), and still ends red. Every other job sends the files it made at each
run. A day's map is made by two runs; if both sends fail, start the job by hand that day.

**The live files** (`scripts/live_files.py`) come from sources that change through the day:

- `broadcast_live`: every satellite's newest broadcast health in BKG's hourly and real-time copies, by the same rule
  the dashboard and the status engine use (`data/broadcast_live.py` `read`). When BKG gives no file of today, the last one
  stands, with the time it was `read`. Its `messages` are, for each satellite, the one that decided its health and the
  clear ones since: the next run needs them when a file cannot be read, or two separate "unhealthy" ones would look like
  two in a row.
- `newer_orbits`: Space-Track's record of each tracked satellite whose CelesTrak record is two days old.
  Space-Track allows one download of current records an hour, so this job alone asks for them, and every other reads this file.
  Only a visitor who gives a login of their own asks with it, for themselves. The hour is kept by the file itself:
  it holds when Space-Track was last tried, that time is sent before the try is made, and a run that cannot read it does not
  ask. No other job asks for current records; the two that log in for other ones (`archive.yml` launches,
  `orbit-history.yml`) are left about an hour either side of the time the clock starts them. A refused login is not
  tried again for 24 hours, nor is one that was not plainly accepted or whose answer was never put on record. Records older than 14 days are dropped, except a
  satellite's newest: the weekly orbit history holds them. Every version of the file, also one with no records, says "Source: Space-Track.org".

**What the list holds:** of a dated file its newest three days, as on the branches; of any other the current one. A replaced file
stays until a later send of its name, at least two minutes after the list last changed, for a reader that still holds the
list naming it. The files are derived again by their jobs, so the nightly export does not hold them.

**What is kept for good** (decided 28 Dec 2026 by Sumanth): every file a job sends, privately. The Worker stores it a second time in the same
bucket, as it came, at `kept/files/<name>/<day or current>/<sha256>.json.gz`, and writes one line for each send,
`kept/sends/<made_at>-<first 12 characters of the line's SHA-256>.json`: `{"run", "made_at", "files": [{"name", "day", "sha256"}]}`, also of a send that came too late to become
current. No route reads `kept/` and nothing deletes from it. A copy or line that fails never holds back the files the pages need: the answer says `"kept": false`,
the job tries again once the files are current (`PUT /v1/kept/...`), and if that fails too it ends red, so its check emails. The live files
go to the same store as the maps, orbit checks and news, whose jobs report it. The lines are there because
a kept file cannot say by itself when it was current: it may never have been named, or its bytes may have come back after others. An administrator of the Cloudflare account can read one from `cloudflare/almanac/`:
`npx wrangler r2 object get almanac-snapshots/kept/files/<name>/<day>/<sha256>.json.gz --remote --file <file>`.

A job can also keep a file that is never published: `python -m almanac.files FILE_OR_FOLDER --keep`, which is `PUT /v1/kept/<name>/<day or current>/<sha256>.json.gz`
with the registry token, by the same checks. No list names it, no send line, and it cannot be made current. `uere-map.yml` keeps
`uere-inputs` so, at each run: what the day's position-error maps were made from (`scripts/uere_map.py` `made_from`). It holds the ionosphere map's
whole text (the rapid maps are deleted at their source after about four days), the broadcast ionosphere coefficients, and for each satellite
counted, by catalogue number: its element set, broadcast accuracy and dual-frequency factor; with the Almanac snapshot's version and the code's commit. The day
can be worked out again from it alone, for any place: on 28 Dec 2026 every value of that day's maps came out the same. It is private also because Space-Track's element sets are not ours to hand out.

## News readings

The news engine's own record, table `news_reading`: one row for each time a model was asked to read a news item, failed
attempts included. It answers which model gave an answer, how often its answers pass, what they cost and how long they
take, for each model and prompt version. No other engine writes it, and its token writes nothing else. The news job writes it, and
the console: a person's own reading of an item is a row too, with `person:` and the name in place of the model, and it decides over the model's.

A row holds:

- **The item:** its address and the SHA-256 of the text that was read.
- **The answer:** constellation, kind, group, use (`page`, `context` or `ignored`), rocket and satellites, and the words
  copied from the item that support it. Empty when the attempt failed.
- **How it went:** `passed`, `turned down` (our checks refused the answer), `held` (the text gives orders, so it waits for
  a person) or `failed` (no answer came back), with the reason for the last three.
- **What it took:** model, prompt version, tokens in, cached and out, cost in US dollars at the price of that day, and
  milliseconds. An answer always has its tokens and cost.
- **What the keyword rules said** of the same text, as JSON.

One text gets one answer from each model and prompt version; a failed attempt may be tried again. A request carries at
most 200 readings, and an address may send 10 requests a minute with this token.

`GET /v1/news-readings` gives `id`, `item_address`, `text_sha256`, `constellation`, `constellation_words`, `kind`,
`kind_words`, `news_group`, `item_use`, `rocket`, `satellites` and `read_at` of the readings that passed. The model, prompt
version, tokens, cost, time, outcome, reason and the keyword rules' answer are in no public answer: only the export
token and the news token read them, through `GET /v1/export/news_reading`. The Worker names the public fields one by one (`readings.js`: `PUBLIC_FIELDS`), so a new column stays private
until it is added there.

Going live needs, in this order: migration 0006 applied, the Worker deployed, then this change merged (the nightly export
asks for every table by name), then the `TOKEN_NEWS` / `ALMANAC_TOKEN_NEWS` pair.

## Risk v1 (operational phase)

`almanac/risk.py` is pure: the snapshot and source rows go in, one assertion per entity comes out. It reads
no files and no clock. The dashboard card is a separate change; `card(snapshot, entity)` already returns plain
word, findings (each with its word, sentence, rule, inputs used and How we decide), and named inputs. With no
snapshot it returns “Risk not read” and no word. A missing risk decision or the decider's `unknown` displays
“No data”. Existing scores are unchanged.

The five stored words, from most to least severe: `out of service`, `high`, `moderate`, `no data`, `low`.
Every rule is checked; every yes remains a finding, even when a more severe finding supplies the entity's word.
The rule IDs and one-sentence explanations live in `almanac/settings.py` (`RISK_FINDING_RULES`).

- Satellites: not usable or retired is out of service (confirmed only when another source origin confirms it);
  unknown status or missing design life is no data; at least 100% used is high; at least 80% and under 100% is moderate.
  Missing, future or disputed launch dates mean no age data; no age thresholds are evaluated from those dates.
- Planes: only in-service members count in the design-life denominator and windows; the design-life finding says
  “in-service”. Under half with design life, or no members, is no data. Half or more reaching design life in the
  same two years is high when the window starts at most three years from the snapshot date, otherwise moderate.
  Any assigned satellite that is high risk or out of service, whatever its operating status (including unknown),
  raises the plane to at least moderate; half or more of its assigned satellites out of service is high (founder,
  17 Dec). Outages are excluded from the in-service denominator.
- Constellations take the worst plane word and report “x of y planes are high risk”. The card's headline also counts
  the satellites of its planes that are high risk or out of service (“No plane is high risk · 18 of 32 satellites
  are high risk or out of service.”), so a calm plane count never sits above rows of high-risk satellites. Every
  level uses the same words (founder, 21 Dec). A satellite row says how much of its design life it has used (“Low
  risk. GSAT0219 has used 70% of its 12-year design life.”), and a high or moderate one adds what that does to its
  tile's score, in the tile's words (“High risk. … Without it a position is 3% less accurate on average, so its
  dependability is 99.1% and its score 99.1.”). Only planes holding a tracked
  satellite are assessed. A page showing part of a constellation (BeiDou-3's MEO, and IGSO & GEO) takes its word
  from its own planes, and its panel says the whole constellation's word. A satellite with no plane
  counts only at its own level. Every registry plane is assessed, including GEO, IGSO and empty planes.

All ages and windows use the input snapshot's `published_at`, never the wall clock. Whole years end on the launch
anniversary (29 February becomes 28 February); fractional design years use 365.25 days. Used life is elapsed
calendar years divided by design years. Two-year windows include both endpoints and may include already-past
milestones. When several qualify, the evidence reports the most severe, then most populous, then earliest window,
with the actual first and last milestone dates. This choice is deterministic.

Inputs are named in the JSON evidence:

- The exact status snapshot version and SHA-256, operating-status decisions and their input roles/origins,
  satellite identities and slots. The snapshot now includes each decision's winning assertion evidence text,
  or null without a winner, and its input roles and source origins.
- Launch dates parsed from `Launched YYYY-MM-DD` in `registry/satellites.csv` (IGS satellite metadata), with
  `sightings.csv` for satellites awaiting IGS identity. CelesTrak SATCAT `LAUNCH_DATE` checks them independently. The
  SATCAT rows the last risk decisions hold are used again; CelesTrak is asked only for a tracked satellite with none
  (`GROUP=gnss`, then `CATNR`; `evidence/sources.py`). A satellite with no row or date, or that CelesTrak did not answer
  for, says “not checked”; differing dates produce a no-data finding. With no row held at all, an unreadable response
  stops the whole build.
- Reviewed `registry/design_life.csv`: block, years, source, url, other_years, other_source. The table already
  holds the shorter conflicting figure; both sources remain in evidence. A `design_life_years` override in
  `registry/bus_budgets.csv`, keyed by dashboard satellite name (or SVN), wins. No default lifetime is invented.
  The Library's NVS figure reads the same IRS-2G row.
- The newest elements in `latest_gnss.json` from `orbit-data`, read just as the dashboard's copy is read.
  Slot membership uses the snapshot's slot plane. Slotless MEO satellites count in their registry plane only
  when `analysis/meo_geometry.py` reports `plane_agrees`; without orbit data or agreement they are omitted and
  named in plane evidence. The plane names use the dashboard's mapping in `config/meo_nominal.py`.

Each assertion has basis `projected`, method `risk rules v1 (almanac/risk.py)`, source `risk-engine` (origin
`opengnss`), and evidence JSON `{snapshot, findings: [{word, says, rule, used}], inputs}`. `evidence_sha256` hashes
exactly the UTF-8 JSON bytes of `inputs`, with sorted keys, compact separators and unescaped Unicode. Source
hashes retain the exact read copies. Plane and constellation inputs link their children's evidence hashes.
The decider uses `risk_1_engine` / `risk_2_unknown` for every entity named by risk, and only risk renews a decision
when the winning evidence changes without a new word. Status retains its existing skip behavior.

The workflow, after the status decision receipt: read orbit-data → build risk → push outbox → send risk → push
receipt → decide risk → push decisions → send decisions → push receipt. Risk shares the durable branch and decider
outbox; receipt tracking is separated by engine. No partial inputs produce a batch. The same input snapshot and
source copies produce the same bytes and idempotency key; a held batch is reused. SATCAT and orbit tests are offline.

Going live needs migration 0002 applied and the Worker deployed (both from `cloudflare/almanac/`, below in
docs/infrastructure.md), then one run of the status job; the `TOKEN_RISK` / `ALMANAC_TOKEN_RISK` pair is set. The risk
card sits under each constellation's score on its Overview. Not in v1: risk on the satellite lists, the launch and
slotting phases, mid-slot and DOP checks, measured trends as inputs, risk history and Ask.
