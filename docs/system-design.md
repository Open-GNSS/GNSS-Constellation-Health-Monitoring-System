# GNSS evidence pipeline: system design

**As of 28 Dec 2026.** The one page that says what the plan is, what is built, what remains,
and what is assumed. A pull request that changes any of this changes this page too.

GNSS is Global Navigation Satellite System. IGS is the International GNSS Service.
A *pull request* is a proposed change that a person reviews and approves.

> **Standing of this page.** Everything here was decided by Sumanth Varma alone, in what began as his
> working copy and is now the Open-GNSS organisation's repository (moved 5 Dec 2026). The team has agreed
> to none of it yet. Items marked "to confirm with the team"
> are open.

## 1. What it is for

Orbit data shows where a satellite is. It does not show what its operator has said, what the
press reports, or whether those match what we observe. This pipeline collects that evidence,
keeps a dated record of it, judges how far to trust it, and proposes changes for a person to
approve. It never changes reference data by itself.

## 2. What exists today

```mermaid
flowchart TB
  igs["IGS satellite file"]:::built --> fetch["Collector"]:::built
  gcat["Catalogue of space objects"]:::built --> fetch
  orbits["CelesTrak orbit records"]:::built --> fetch
  news["News feeds, pages and linked posts"]:::built --> fetch
  more["Notices and signal data"]:::planned -.-> fetch
  galmon["Galmon"]:::hold -.-> fetch
  fetch --> archive[("Archive")]:::built
  archive --> regjob["Registry job"]:::built
  regjob --> pr["Pull request: a person approves"]:::built
  pr --> registry[("Registry")]:::built
  archive --> store[("Query store: built by hand, not in use")]:::hold
  registry --> store
  fetch --> branches[("Data branches")]:::built
  live["Broadcast files and operators' notices"]:::built --> checks["Orbit checks and history"]:::built
  live --> maps["Coverage and position-error maps"]:::built
  live --> engines["Status, risk and scores"]:::built
  checks --> branches
  checks --> archive
  maps --> branches
  branches --> engines
  grades[("Source grades")]:::built --> store
  store -.-> bar["Bar and labels: rules built, not in use"]:::hold
  archive -.-> extract["Filter and claim extraction"]:::planned
  extract -.-> bar
  bar -.-> trigger["Trigger rule"]:::planned
  trigger -.-> pr
  store -.-> pages["History and scoreboard pages"]:::planned
  registry --> releases["Releases: every page opened, then live"]:::built
  releases --> orbit["Orbit health dashboard"]:::built
  registry --> engines
  engines --> almanac[("Almanac: decisions and the pages' files")]:::built
  fetch --> almanac
  checks --> almanac
  maps --> almanac
  live --> almanac
  almanac --> kept[("Kept files: every send, private")]:::built
  almanac --> orbit
  admin["Administration console"]:::built --> pr
  orbit -- "Contact us form" --> inbox["Contact inbox"]:::built
  inbox --> admin

  classDef built fill:#d4edda,stroke:#2e7d32,color:#1b1b1b
  classDef planned fill:#dbeafe,stroke:#1d4ed8,color:#1b1b1b
  classDef later fill:#ede9fe,stroke:#7c3aed,color:#1b1b1b,stroke-dasharray:5 4
  classDef hold fill:#fef3c7,stroke:#b45309,color:#1b1b1b,stroke-dasharray:5 4
```

| Colour | Meaning |
|---|---|
| Green | Built and running |
| Blue | Decided, not built |
| Violet, dashed | Later |
| Amber, dashed | Not in use. Galmon is on hold: not to be read until Adithya has been consulted and its maintainer emailed |

Solid arrows carry data today. Dotted arrows are not wired yet.

| Box | What it does |
|---|---|
| Collector | Fetches each source, trying a failed download again within the source's limits, and keeps a raw copy only when it has changed |
| RINEX check | Job that compares each tracked satellite's orbit record with its own broadcast orbit over the day, and fits a fresh SGP4 record to those broadcast positions when regular records are stale; it publishes `orbit_gap.json` and `fitted_orbits.json` on the `orbit-checks` branch. Started three times a day, at 06:00, 14:00 and 22:00 UTC, by the clock Worker (the IGS daily file for a day usually lands by 01:30 UTC the next day, some days much later or never; a day without it is read from BKG's hourly copy, and a later run the same day takes the IGS file if it has come) (until 16 Dec 2026 GitHub's schedule started it about 6 hours late: between 11:35 and 12:40 UTC from 27 Oct to 1 Nov 2026). |
| Registry job | Rebuilds the table of satellites from the archived copy, and proposes any change to a person |
| Archive | A private repository of raw copies, each named by its hash and never overwritten, and the run log: one line per run of each scheduled job (job, start, end, result, what changed). In the documents, catalogues and orbital groups, copies over 5 MB leave the checkout after 14 days unless they are the newest copy of an address (today only the GCAT tables); they stay in the archive's git history. News, social and X copies are all kept, because the news reader re-reads every one. `almanac/parts/` holds the Almanac's backup, one part a night, each written once; a whole copy of every table is kept beside the parts for their first ten nights, fewer if a file nears GitHub's 100 MB limit. |
| Registry | Plain-text tables saying which satellite is which, and what a second source (the catalogue) says about its owner and status. The master map page shows it: every identifier of a spacecraft resolved to one master ID, and who held each signal ID when. Planned launches, and how each of their rockets has done, are tables here too. The dashboard reads each table once and keeps it; a new version brings new ones. |
| Query store | A small database made from the archive and the registry. A person builds it by hand (`scripts/build_store.py`); no job builds it and no page reads it |
| Orbit history | Job, on Sundays and when a satellite is added: 365 days of orbit records from Space-Track, kept in the archive. The server copies it every hour, checks it and swaps it in whole |
| Map jobs | The position-error map (branch `uere-data`, the Geometry page) and the coverage map (branch `coverage-data`, Overview and dependability), each made twice a day: tomorrow's file in the evening, today's again in the morning with a newer ionosphere map. The position-error map corrects Galileo's satellites with Galileo's own ionosphere correction, NeQuick-G, and the rest with GPS's. Three days of files are kept. If the morning run fails, the evening's file is used. The dashboard reads a day's position-error file once, holds its numbers, and reads it again when the Almanac has a newer one. Both jobs, the orbit check, and the collector for its orbit and news files also send what they publish to the Almanac, where the dashboard reads it |
| Live files | Job (`live-files.yml`), every 15 minutes: reads every satellite's newest broadcast health from BKG's hourly and real-time copies and, at most once an hour, Space-Track's record of each tracked satellite whose CelesTrak record is two days old. It sends both to the Almanac. The dashboard asks neither source |
| Scores | Job (`almanac-scores.yml`) after each orbit run, status run and coverage map, and when a release changes the code of a score: works out every score with the pages' own code and stores it in the Almanac when it changes. Every page shows the stored scores with their time and works none out itself, except for a reader who moved a limit or uses a Space-Track login of their own. A failed run leaves the last ones standing. A release that changes the rule waits, unseen, until its scores are stored |
| Almanac | The one traceable record of what each source said, what we measured, and what we hold to be true: the Cloudflare D1 database `almanac` behind the Worker `opengnss-almanac` at `almanac.opengnss.org` ([almanac.md](almanac.md)). Engines write assertions through one API (`POST /v1/write`, one transaction per request, one token per engine); a separate decider writes decisions, each naming every assertion it used, beat, or was confirmed or contradicted by, and the decision it supersedes. Nothing is edited: the database refuses UPDATE and DELETE. After each write it publishes an immutable, hashed snapshot to R2. It also hands out the files the jobs publish for the pages, with one list of which are current ([almanac.md › Files](almanac.md#files)); the dashboard gets all its files there. It keeps a private copy of every file sent, for good. Built 17 Dec 2026: storage and API, then the identity sync, the status engine with its decider (operating status and lifecycle phase, in written rules: the operator's own notices first, Galileo's status page and NAGU and the GPS NANU, then the broadcast health flag), run after every RINEX check that finished, a failed one included, the dashboard reading the snapshot, the clock's watchdog (restarts a silent engine once; the scores job is watched too) and the nightly export to the private archive, restored and checked before it counts. Each night adds one part with only the new rows; all parts, joined, must hold the same rows as the live record and restore into SQLite before anything is kept. Reads are open, except how an engine did its work. The news engine's own record is there too: one row for each time a model reads an item, with the model, cost, time and whether our checks passed the answer, and a person's own reading where there is one; only the answer is public ([almanac.md › News readings](almanac.md#news-readings)). Risk v1 (18 Dec 2026) is a sibling of status: the snapshot's status, a reviewed design-life table (`registry/design_life.csv`), IGS launch dates checked against SATCAT and, for a MEO satellite with a plane but no slot, the measured plane, give findings for each satellite, plane and constellation. Every rule is checked and the worst finding sets the word (low, moderate, high, out of service, no data); one risk claim per entity carries all its findings, its decision renews when its evidence changes, and the snapshot carries each winning evidence. A risk card under each constellation's score shows the word, its planes, and why. |
| Bar and labels | The rules that decide whether an item is confirmed, probable or unconfirmed (section 6). Built and tested; nothing is labelled until claims are extracted |
| Releases | How a merged change reaches visitors. GitHub merges nothing into `main` until its tests pass, whoever asks. Every 5 minutes the server takes the newest commit of `main` whose four checks have passed (while GitHub does not answer, visitors keep the version they have), builds it in a folder of its own, starts it as a second copy, opens every page there, and only then moves visitors to it. The version before keeps running for about 15 minutes; if the new one fails twice and that one does not, visitors go back to it by themselves (for the first 10 releases it only reports that). Anything older is done by hand. A person puts the Workers live with one command |
| Contact inbox | Messages from the dashboard's Contact us form and from `contact@opengnss.org`, kept privately by the newsletters Worker and read in the console. Attachments wait for a virus scan (`contact-scan.yml`) |
| Hosting | The project's domain, `opengnss.org`, is held in its own Cloudflare account; every address uses `https`, with TLS 1.2 or newer. The dashboard runs on one Google Compute Engine e2-micro on Google Cloud's always-free tier and the console on an Apple M1 computer, each reached through a Cloudflare Tunnel of its own, at `dashboard.opengnss.org` and `console.opengnss.org`; Substack newsletters arrive by email and a Cloudflare Worker serves them as feeds at `feeds.opengnss.org`; the Almanac is a third Worker, `almanac.opengnss.org`, with its D1 database and R2 snapshots; the jobs run on GitHub Actions, started on time by a second Cloudflare Worker, the clock, from the one schedule table `evidence/schedule.json`. Accounts and how to recreate each part: [infrastructure.md](infrastructure.md) |
| Orbit health dashboard | Public at `dashboard.opengnss.org`. An open page counts down to the next orbit check in the browser and asks the server about every five minutes. The first page to ask after the check is due makes it; the others follow within five minutes. Memory used in a rush is given back (`MALLOC_ARENA_MAX=2`). The dashboard reads which satellites to track, and their catalogue numbers, from the registry, and shows a notice for any tracked satellite it has to leave out. It draws each satellite against its own slot: flat, in 3D, and as a bar of score parts. It also shows each satellite's broadcast health and accuracy from the satellite's newest message in BKG's hourly and real-time copies, read by a job every 15 minutes (the daily broadcast file for a satellite they do not give), with that message's time (not yet in the score); for QZSS, the six health bits are one signal each and a set bit means that signal must not be used (IS-QZSS-PNT-005 §4.1.2.3(4)). Which are in service is decided by the Almanac's status engine from written rules (docs/almanac.md); a satellite no source reports on has no data and is not counted as in service. Home's headline is one count line and a four-part bar built from operating status, and each card has the same four parts and marks, out of one denominator (every satellite in service, not usable or with no data); the constellation score scales by the in-service share, not broadcast flags. A World map page shows every tracked satellite's position and next-day ground track, coloured by broadcast health (work in progress). When regular orbit records are stale, the dashboard uses the RINEX check's fitted records (`fitted_orbits` in the Almanac). CelesTrak refuses the hosted server, so the dashboard reads the collector's newest copy of CelesTrak's GNSS group (`latest_gnss` in the Almanac) and never contacts CelesTrak itself; it looks for a newer copy every 20 minutes (the copy is made every 2 hours), and the top bar counts down to the next look; it says "CelesTrak via the collector". |

## 3. How far along

```mermaid
pie showData title Estimated hours, all guesses
  "Built" : 83
  "Remaining" : 197
```

| Issue | What | Hours (guess) | State |
|---|---|---|---|
| 1 | Repository setup, test job | 2 | Built |
| 3 | Identity check against the IGS file | 1 | Built |
| 4 | Registry tables, weekly change proposal | 7 | Built |
| 5 | Archive: fetch, hash, keep what changed | 10 | Built |
| 30 | A schedule per group of sources | 3 | Built |
| 11 | Evidence model and query store | 4 | Built |
| 12 | Source table, the bar, the labels | 6 | Built |
| 35 | This page | 2 | Built |
| 18 | Dashboard reads identity from the registry | 8 | Built |
| 39 | Parts out of step: keep working, and say so visibly | 6 | Parts 1 and 2 built (about 4 hours): notices for every satellite left out, set aside or partly scored. Part 3, dates and a staleness check, is open. |
| 42 | Decide where scheduled jobs run and where raw copies are kept | not sized | Decided 16 Dec 2026: the jobs stay on GitHub Actions and a Cloudflare Worker, the clock (`cloudflare/clock/`), starts them from `evidence/schedule.json`, because GitHub's timer dropped or delayed many runs. Raw copies stay in the private archive. |
| 44 | Scheduled jobs in one container image, run by Kubernetes CronJob locally | 8 | Parked: the clock Worker starts the jobs on time (issue 42) |
| 79 | Production-grade running: retries, run log, alerts, late-source notices | 10 | Built: retries within each source's limits, a run log in the archive, the dashboard says since when CelesTrak has been failing, and Healthchecks.io emails when a run fails or does not arrive (the alert email was confirmed to reach a person in the failure drills, 26 Oct 2026, issue 130). |
| 45 | Archive writes through one interface: a folder today, an object store later | 5 | Parked until the archive's size starts to matter |
| 47 | Demo for the team call, Sat 17 Oct 2026 | tracker | Items 48 to 51, and 23 |
| 48 | Demo A. The look: one theme and reusable parts | 6 | Built |
| 49 | Demo B. Master map page: many identifiers to one master ID | 8 | Built |
| 50 | Demo C. Orbit pictures: slot belt, 3D view, score parts | 9 | Built |
| 51 | Demo D. Menu, How it works page, new look on the existing tabs | 6 | Open; needs 48, 49 and 50 |
| 10 | Notices ledger: GPS advisories | 10 | Open. The GPS notices (NANU) are archived through CelesTrak's copy (pull request 172); the ledger itself is not built |
| 13 | News, official pages, linked social posts | 14 | Candidates in `evidence/source_candidates.csv`, waiting on the team's grades. The 45 whose check worked are archived on a schedule, provisional, deciding nothing; feed items are read into news records (`evidence/news.py`) |
| 14 | Owner and status per satellite, from a second source | 3 | Built; joining the weekly proposal is a follow-up |
| 15 | Claim extraction | 20 | Waiting on a model and a spending ceiling |
| 16 | Change proposals from claims | 12 | Open |
| 6 | Internet Archive capture | 3 | Later |
| 31 | Orbital data into the archive | 6 | Built: CelesTrak's GNSS group, every 2 hours |
| 7 | Galmon snapshots | 8 | On hold |
| 8, 9 | Phone database trend; NavIC signal status | 18 | Open |
| 19, 20 | Service column; announced versus observed | 25 | Open |
| 21, 22 | Per-satellite history; scoreboard | 40 | Open |
| 17 | Administration console | 15 | Built in steps (pull requests 102 to 173): Google sign-in, Summary, Jobs, Approvals (decided finding by finding), Alerts, Sources, open work, System design, and Ask, where anyone signed in asks about the system and gets answers from the project's own material. Shared copy at <https://console.opengnss.org> |
| 23 | Team call, Sat 17 Oct 2026: run-through, handout, fallback pictures | 5 | Open |
| Milestones 1–6 | Demo outcomes for the team call on Thu 29 Oct 2026 (O1–O6) | not sized | O1 orbits stay fresh (pull requests 133, 134, 140–142; the dashboard falls back to the collector's CelesTrak copy when CelesTrak refuses it, 174), O2 news per constellation (144), O3 new satellites reach approval (135, 143, 145) and O6 approvals as findings (136, 148) are built. O4 alerts is built (131, 132, 138, 139), with 4 of 6 failure drills done (issue 130). O5, the demo pack: readiness check and script, 28 Oct |

## 4. How one item travels

```mermaid
flowchart TD
  a["A page or file changes"]:::built --> b["Raw copy kept, named by its hash"]:::built
  b --> c{"Names a satellite we know?"}:::planned
  c -- "No" --> c0["Kept, not read further"]:::planned
  c -- "Yes" --> d["Statements extracted"]:::planned
  d --> e["Judged: the bar and a label"]:::planned
  e --> f{"Clears the bar and changes the registry?"}:::planned
  f -- "No" --> f0["History only"]:::planned
  f -- "Yes" --> g["Proposed to a person"]:::planned
  g --> h["Approved, changed or rejected"]:::built

  classDef built fill:#d4edda,stroke:#2e7d32,color:#1b1b1b
  classDef planned fill:#dbeafe,stroke:#1d4ed8,color:#1b1b1b
```

The weekly registry rebuild already runs this whole loop for one source: the IGS file is
archived, the tables are rebuilt from the archived copy, and any difference is proposed to a
person in plain words, naming the exact copy it came from.

## 5. The evidence model

```mermaid
flowchart LR
  source["Source: who published it"] --> document["Document: one dated copy"]
  document --> claim["Claim: one statement"]
  claim -- "supports or contests" --> event["Event: what happened to a satellite"]
  observation["Observation: what we measured"] --> event
  satellite["Satellite: one physical spacecraft"] --- event
```

Full description: [evidence-model.md](evidence-model.md). Table definitions:
[`evidence/store_schema.sql`](../evidence/store_schema.sql).

## 6. How sure we are

There is no score. Each item gets one of three labels.

```mermaid
flowchart TD
  q1{"Did the operator itself say it?"}
  q1 -- "Yes" --> q2{"Does a second source, or our own data, agree?"}
  q2 -- "Yes" --> confirmed(["confirmed"]):::yes
  q2 -- "No" --> probable(["probable"]):::maybe
  q1 -- "No" --> q3{"Did a usually-reliable source say it?"}
  q3 -- "No" --> unconfirmed(["unconfirmed"]):::no
  q3 -- "Yes" --> q4{"Does a second independent source, or our own data, agree?"}
  q4 -- "Yes" --> confirmed
  q4 -- "No" --> unconfirmed

  classDef yes fill:#d4edda,stroke:#2e7d32,color:#1b1b1b
  classDef maybe fill:#fef3c7,stroke:#b45309,color:#1b1b1b
  classDef no fill:#e5e7eb,stroke:#6b7280,color:#1b1b1b
```

"Confirmed" and "probable" reach the dashboard. "Unconfirmed" is kept and shown apart.

| Grade | Who | Graded so far |
|---|---|---|
| A | The operator: advisories and official documents | none |
| B | Intergovernmental and scientific bodies | International GNSS Service |
| C | Specialist press and expert catalogues | General Catalog of Artificial Space Objects (proposed) |
| D | General news | none |
| E, F | Social media; unattributed posts | none |

| What we have | Label |
|---|---|
| Operator notice alone | probable |
| Operator notice, and the satellite then behaves as announced | confirmed |
| IGS file alone | unconfirmed |
| IGS file and a newspaper | confirmed |
| IGS file and an anonymous post | unconfirmed |
| A newspaper, and our own data agrees | unconfirmed |
| Something we measured that nobody announced | unconfirmed |

The last two rows are known consequences of the bar as it stands, to raise with the team.

## 7. Constants

Produced from the code. A test fails if this table and the code disagree.

<!-- constants: produced by scripts/update_design_doc.py, do not edit by hand -->
| Constant | Value today | Set in |
|---|---|---|
| Documents are fetched | `30 0 * * *` (documents: once a day, 00:30 UTC = 06:00 India time) | `evidence/schedule.json` |
| Catalogues are fetched | `45 0 * * *` (catalogues: once a day, 00:45 UTC = 06:15 India time, after the catalogue's own daily rebuild) | `evidence/schedule.json` |
| Orbit records are fetched | `15 */2 * * *` (orbital: every 2 hours from 00:15 UTC = 05:45 India time; CelesTrak allows one download per 2 hours and updates its GP data only that often. This is the only job that downloads from CelesTrak (orbit-ages and rinex-check read this run's copy on orbit-data). A run that finds the run log showing CelesTrak was asked less than 2 hours ago waits up to 3 minutes for the 2 hours to pass, and otherwise skips the download) | `evidence/schedule.json` |
| News feeds and pages are fetched | `50 */3 * * *` (news: every 3 hours from 00:50 UTC = 06:20 India time; first, to measure how often feeds change (issue 13)) | `evidence/schedule.json` |
| The registry is rebuilt | `0 1 * * 0` (Sundays 01:00 UTC = 06:30 India time: half an hour after that day's documents fetch, so the registry builds from a fresh copy) | `evidence/schedule.json` |
| Sources archived, by group | documents: 1, catalogues: 5, orbital: 1, news: 57, social: 0, x: 18, launches: 1 | `evidence/sources.py` |
| Grades that clear the bar alone | A | `evidence/settings.py` |
| Grades lifted by a second source | B | `evidence/settings.py` |
| Grades lifted by our own data | B | `evidence/settings.py` |
| Grades that count as a second source | A, B, C, D | `evidence/settings.py` |
| The three labels | confirmed, probable, unconfirmed | `evidence/settings.py` |
| Longest wait for an outside server | 60 seconds | `evidence/settings.py` |
| A failed download is tried | 3 times, 60 seconds apart; once a run where that is sooner than the source's gap | `evidence/settings.py` |
| Shortest gap between two requests to one site | celestrak.org: 2 hours, space-track.org: 1 hour, reddit.com: 2 minutes, news.google.com: 10 seconds, any other site: 5 seconds | `evidence/settings.py` |
| A site that refuses us waits | 1 hour, doubling with each refusal in a row, at most 7 days; refusals are 403, 429 or no answer | `evidence/settings.py` |
| Largest copy the archive keeps | 50 MB | `evidence/settings.py` |
| Statuses that mean a page is gone | 404, 410 | `evidence/settings.py` |
| How our requests name themselves | `gnss-evidence-archive/0.1 (scheduled research fetch)` | `evidence/settings.py` |
<!-- constants: end -->

## 8. Decisions so far

| # | Decision | Choice |
|---|---|---|
| 1 | Where the work lives | A private copy of the team's repository; the team's is read-only from here |
| 2 | Where raw copies live | A second private repository; Internet Archive capture later |
| 3 | Evidence model | Source, document, claim, event; observation kept apart from claims |
| 4 | Confidence | Two grades stored, three labels shown; the bar in section 6. **To confirm with the team.** |
| - | How a news item is read | After each news run an AI model reads every item our keyword rules would put on the News page and it has not read yet, once (an item its service refuses, or answers in the wrong form, at most three times): the constellation it is mainly about (and any other its quoted words name), the kind of news, its group on the News page and, for a launch, the rocket and satellites. The form's values are fixed, and our own code checks each answer (`evidence/news_reader.py`): the words it quotes must be in the item, a constellation the item does not name needs such words, and a launch it says happened must be in our list of launches. An item it calls not about satellite navigation comes off the News page, whichever constellation it names (decided 29 Dec 2026), except a headline on Galileo with no summary, as that is also an astronomer and a space probe; the console's News engine page lists each one with what our keyword rules said. An answer that fails is turned down and our keyword rules decide; an item whose text gives orders to a reader is held off the page until a person reads it. A coming launch goes under plans and policy (decided 28 Dec 2026). A run stops at 100 items, 4 minutes or $0.25 a day, and at once when the Almanac does not take its readings, which it sends 20 at a time; the news file is made before the reading starts, with the answers it already has, so the news goes out however the reading ends. Source grades are still counted by the keyword rules. Every answer, with its model, prompt, tokens, cost and time, is a row in the news engine's own record ([almanac.md](almanac.md#news-readings)); the console's News engine page compares models from it, and a person's reading there outranks every model's. The public dashboard says only that AI reads the news (decided 28 Dec 2026) |
| - | How a wrong news date is corrected | Google News can list an old story as new: in December 2026 ESA moved its site to new addresses, and five of its Galileo stories, from 2011 to July 2026, came back dated December 2026; a page its outlet has edited can come back the same way. `evidence/news_dates.csv` holds one line for each such story: the date on the publisher's own page, that page, the date Google News gave, and the day we read it. It applies to Google News listings only, by outlet and headline, as each listing has a new address; an outlet's own feed keeps its own dates. A person adds each line |
| - | How a news source's grade changes | Each Sunday `source-record.yml` rebuilds the record of what every source reported in the last five years (`evidence/source_record.csv`): one row for each launch or status event, however many articles, checked against GCAT and our registry. GCAT (J. McDowell, planet4589.org/space/gcat, CC BY 4.0) keeps satellites numbered from 100000 in files of their own (`satcat100k.tsv`, `psatcat100k.tsv`; launches since 11 July 2026). The archive collects them once a day with the other catalogues, about 0.75 MB, and the job reads both parts. The list counts as no newer than the newest launch it holds, whatever its date line says. The rule in `evidence/source_record.py` then moves grades. By itself: up to D (7 different launches right, none wrong), or down by one (three events a person confirmed wrong, and the record no longer clears the grade's bar), at most three a week, each its own pull request merged once all required checks pass; Revert undoes it, and that source then waits for a person; where a later change to a line beside it stops Revert, a grade set on the console's Sources page does the same. A person decides C and above, every grade the team set, whether a report was wrong (at most ten such questions a week), and any change once put to a person. Every answer is kept from week to week, and counts when its writer may write to the repository. Once something in a proposal is approved, the job asks nothing new until that is merged, because a proposal with one rejected question cannot merge. A rise that a person decides is asked about after any open question about the same source. Too little evidence never lowers a grade. The first four runs of January 2027 only report. The numbers are in `evidence/news_settings.py` and are our own choice. Articles are read by one function, `read_claims` in `evidence/article_claims.py`: word rules on the headline today |
| 5 | Sources for version one | Official pages, press feeds, and social posts only when they contain a link |
| 6 | Claim extraction | A language model in the scheduled job; model and spending ceiling chosen after a test |
| 7 | When to propose a change | A claim clears the bar and implies a registry change |
| 8 | How a person reviews | A pull request with a plain-language summary, decided in the administration console |
| 9 | Scoreboard | Satellites within a constellation by default; weights set by hand later |
| 10 | Team call, 17 Oct | Show findings and two questions; say the private copy exists |
| - | Archive layout | Each copy named by its hash, never overwritten |
| - | What the archive records | Only changes, plus one line per run of each scheduled job in its run log (`runs/<job file>.csv`). "Last checked" is the last run logged as ok. |
| - | When a failed source fails the job | A failed graded source fails the whole job. A failed news or social candidate is recorded in the run log but does not fail the job; the job fails only if the run breaks, nothing could be fetched at all, or a graded source fails. |
| - | Run log | A file in the archive, not a hosted logging service: the free ones found (Grafana Cloud, Axiom, Better Stack) keep logs 3 to 30 days and need an account, for about four lines a day. Decided 19 Oct 2026 at Sumanth's request. |
| - | Alerts | Healthchecks.io (open source, free hosted tier of 20 checks). Each run reports how it went, with its run log line, to one check per job: `archive-documents`, `archive-catalogues`, `archive-orbital`, `archive-news`, `archive-launches` (`archive-x` until twitterapi.io shut down on 19 Dec 2026; `archive-social` until Reddit's feeds, answering 404 since 18 Nov, left the schedule on 25 Dec), `registry-update`, `source-record`, `update-tle-data` (the `orbit-history.yml` workflow keeps this slug, and has no run log line, so it sends a short line of its own), `orbit-ages`, `orbit-fresh`, `rinex-check`, `coverage-map`, `uere-map`, `almanac-write` (status and risk), `almanac-export`; the dashboard's server reports `server-update` and `server-history`, and the console's machine `server-update-lima-opengnss` (the updater after each release and on every run with nothing to do, so an updater that has stopped is noticed); and the clock Worker reports each tick that started a job, or failed to, to `clock`. It emails when a run fails, or when none arrives within 8 hours of its written time, which also catches a run that never starts. |
| - | Limits per source | One place, `MIN_GAP_BETWEEN_DOWNLOADS` in `evidence/settings.py`, read by the collector and the dashboard. A retry that would come sooner than a source's gap is not made. |
| - | Storage rule | The database keeps a reference to a document, never the document |
| - | Cadence | Set in one table, `evidence/schedule.json`. Documents daily at 6 AM India time; catalogues daily at 6:15 AM; orbit records every 2 hours from 5:45 AM; news every 3 hours, to measure how often each feed changes (issue 13); Space-Track's list of recent launches daily at 7:50 AM; registry on Sundays at 6:30 AM. Short cadences first, accepting the storage; lengthen them as the product matures. |
| - | Changes on the dashboard | Always shown visually, with colour. If there is too much to show, add filters. A satellite is added or removed only with approval and a traceable record. |
| - | GitHub-only is temporary | Starting the jobs moved off GitHub on 16 Dec 2026 (issue 42): the clock Worker. The jobs, raw copies, code, registry tables and approvals stay on GitHub. |
| - | Scheduler | One Cloudflare Worker cron trigger, every 5 minutes, starts each job due that minute from `evidence/schedule.json` through GitHub's workflow_dispatch API (decided 16 Dec 2026). GitHub's own timer dropped or delayed many runs: 2 to 15 Dec 2026, 25 of 168 orbital, 25 of 112 news and 20 of 56 X runs never ran, and daily jobs ran 9 to 20 hours late. The clock uses one cron trigger, on the account's Workers Paid plan. The jobs have no GitHub schedule, so none runs twice. Kubernetes CronJob stays parked; Argo Workflows when a job first needs steps that wait on each other or on a person. |
| - | The dashboard's look | Neumorphic, after CRED's Synth: dark, one accent, pictures before text. Every colour is named once in `ui/palette.py`; pages compose reusable parts and carry no styling of their own. A status is always said in words as well as colour. |
| - | A satellite and its slot | Each satellite is judged against its own slot, never the nearest one, so one that drifts onto another's slot still shows as drifted. |
| - | How the work is run | One lead session talks to Sumanth, tracks progress, briefs helper sessions, reviews their work and is the only one that pushes. Sumanth approves every pull request. |
| - | Where the console runs | An Apple M1 computer, in a Debian 12 virtual machine, at `console.opengnss.org`, through the Cloudflare Tunnel `opengnss-m1`, behind the console's own Google sign-in and list. Its standby is the e2-micro ([how to move it](infrastructure.md#the-consoles-machine-and-its-standby)). It updates from `main` within about 5 minutes (`server/update.sh`). It is optional on the server: capped at 450 MB and stopped first if memory runs short, so it can never take the dashboard down. Its settings and token live on the server in `/etc/opengnss/console-secrets.toml`, never in the repository. First on Streamlit Community Cloud (decided 21 Oct 2026, issue 17); on Render's free plan from 28 Oct 2026 at Sumanth's request; moved to the server 29 Nov 2026, for the reasons under the dashboard; to the M1 on 28 Dec 2026 at Sumanth's request, which leaves the e2-micro's 1 GB of memory to the dashboard. |
| - | Where the dashboard runs | The server `opengnss` (a Google Compute Engine e2-micro on Google Cloud's always-free tier, $0, with a $1 budget alert) at `dashboard.opengnss.org`, through the Cloudflare Tunnel `opengnss`, because Streamlit Community Cloud cannot use the project's own domain. It runs all the time, with no sleep and no monthly hour limit, and looks for a new version on `main` every 5 minutes (`server/update.sh`). Since 26 Dec 2026 a new version starts as a second copy, `scripts/open_pages.py` opens every page there, and only then do visitors move to it; a copy that fails is stopped and no visitor sees it. The copy before runs on for about 15 minutes, and visitors go back to it if the new one fails; anything older is done by hand. Moved 29 Nov 2026: Render's free plan, where it ran from 27 Oct 2026 at Sumanth's request, suspended both apps on 19 Nov 2026 when the workspace's 750 shared free instance hours ran out, and Render's $7 plan needed the $25 a month Pro workspace plan because the workspace has more than one member. |
| - | Where the Almanac lives | Cloudflare D1 behind one API Worker, with snapshots in R2, on Workers Paid ($5 a month). Decided 17 Dec 2026 by Sumanth, replacing the draft that kept CSV logs on a git branch (PR #347): no transactions, no foreign keys, whole files on every read, and two writers race. SQLite on the e2-micro would tie the record to the machine that serves the dashboard; hosted Postgres free tiers pause or start cold. Design: the Almanac design page of 16 Dec 2026, built in slices (v1: storage, API, status engine, dashboard snapshot, watchdog and nightly export). |
| - | The project's domain | `opengnss.org`, registered 27 Oct 2026 for one year in a Cloudflare account of the project's own, not anyone's personal one, so it can be handed on. Substack is read by email through it because Substack refuses GitHub's servers. Decided 27 Oct 2026 at Sumanth's request (issue 152). |
| - | Who decides an item | One approval, from anyone on the console's list, including the person who raised it (decided 22 Oct 2026; the earlier rule that the raiser could not decide is gone). Two or more approvals, with an optional standing second approver such as a senior, are planned (issue 120). |
| - | The assistant on the shared console | The Ask page (`console/ask.py`) asks DeepSeek's hosted model, `deepseek-flash` with its thinking off, so the team can ask at any time, even when Sumanth's Mac is off. Each question goes to DeepSeek with the project's material: the documents in `docs/`, the settings files, each job's opening comment, the schedule table `evidence/schedule.json`, the tracked satellites, the code's descriptions, the source lists, and, read from GitHub when asked, the latest merged pull requests and the open issues (about 34,500 tokens in all on 31 Oct 2026, of a context of 1,000,000). Answers name a source for each fact, and the page flags any source the material does not have. In a long conversation the rules and material always go first, the newest whole turns that fit in 16,000 tokens (at most 10) follow, and a short reminder of the rules comes just before each question. `python scripts/ask_eval.py` asks the questions in `tests/assistant_eval.py` live and counts the right answers; a test checks offline that the material holds each one's facts. To turn it on, add these two lines under `[assistant]` in the console's secrets.toml on the server (`/etc/opengnss/console-secrets.toml`): `provider = "deepseek"` and `key = "<a DeepSeek API key>"`. Without a provider it asks an Ollama instead: the one on the same computer, or the one on Sumanth's Mac through Tailscale Funnel and the gate `scripts/ollama_gate.py` (one model, a key, one question at a time; Ollama itself is never exposed). Ollama decided 22 Oct 2026; DeepSeek added 31 Oct 2026 at Sumanth's request. |
| - | Parts out of step | Anything a person approves arrives late. Every part must keep working, and say so visibly, while another part is behind. Tests are strict at the point of approval; the running system is tolerant. |

## 9. Assumptions

| Assumption | Standing |
|---|---|
| The IGS file is right about which satellite is which | Checked once against live signals for BeiDou, 8 Oct 2026. The catalogue agrees on the launch designator of 292 of 294 satellites, 9 Oct 2026; the other two are not in it yet. |
| GitHub runs scheduled jobs close to on time | **No.** From 10 to 12 Oct 2026 runs were about 5¾ hours late; from 2 to 15 Dec 2026, 25 of 168 orbital, 25 of 112 news and 20 of 56 X runs never ran and daily jobs ran 9 to 20 hours late (checked). GitHub's own documentation says scheduled runs may be delayed or dropped. Since 16 Dec 2026 the clock Worker starts the jobs instead. Nothing may depend on two jobs running in a set order. |
| Cloudflare runs a Worker's cron trigger on time, every time | Read in Cloudflare's documentation, not yet seen over weeks. The `clock` check emails if no tick that starts a job reports within 3 hours. |
| GitHub keeps a job's run history for about 90 days | Read, not verified. The run log in the archive keeps every run since 19 Oct 2026. |
| GitHub emails a failed scheduled run to the person who last changed its schedule line | Source summary (community answers, not GitHub's documentation). Not relied on: alerts go through Healthchecks.io. |
| A run starts within 8 hours of its written time | Runs were 4 to 6½ hours late from 10 to 16 Oct 2026 (checked). Healthchecks.io's grace time is set to 8 hours on that basis; a run later than that is reported as missing. |
| The archive's change log is only ever added to | True by construction today. Document numbers depend on it. |
| A source can be told apart by its website's host name | True for the three sources so far. |
| Volumes stay small enough for a git repository | A guess: a few hundred changed pages a month. The catalogue adds about 24 MB before compression each time it changes. It changed on 2 of the first 3 days (checked), so perhaps 0.8 GB a year after compression (guess). GitHub advises keeping a repository under about 1 GB (source summary), so this cadence has roughly a year before it must change or the copies must move. |
| Hours in section 3 | All guesses. |

## 10. Open questions

These are for the team to settle together.

| Topic | Question | Holds up |
|---|---|---|
| Confidence | Is the bar in section 6 right? In particular, should our own measurement lift a news report? | - |
| Confidence | Are the source grades in section 6 right? | - |
| Confidence | Should something we measured that nobody announced get its own marking, not "unconfirmed"? | - |
| Registry | Should the catalogue's disagreements with the IGS file join the weekly proposal? | Follow-up to issue 14 |
| Confidence | Is grade C right for the catalogue of space objects? | - |
| Dashboard | Should the size of a constellation be the number of satellites tracked, or the number with data? Today it is the number tracked, so tracking three more NavIC satellites moves IRNSS-1G from healthy to fair. | - |
| Dashboard | Which source decides that a satellite is "inactive"? Since 18 Dec it is each satellite's operating status decision (for Galileo, the European GNSS Service Centre's status page first, then the broadcast flag), and the Geometry page reads it; is that order right? | - |
| Sources | Which publications, subreddits and pages are on the first news list? | Issue 13 |
| Sources | May we read galmon's public feed, and who emails its maintainer? | Issue 7 |
| Extraction | Which language model, and what monthly spending ceiling? | Issue 15 |
| Repository | Do all four contributors agree to Apache-2.0 for the code and CC BY 4.0 for the project's own data, as `LICENSE`, `LICENSE-DATA` and `NOTICE` in Open-GNSS/GNSS-Constellation-Health-Monitoring-System propose? Each says so on the team repository's pull request. | - |
| Backend | Which database does the team's planned backend use? | - |
| Orbits | Is 2 days the right freshness target? For some satellites, mostly Galileo, neither CelesTrak nor Space-Track has anything newer for 3 to 8 days. | O1's "every satellite under 2 days" |
| Orbits | May a daily copy of CelesTrak's GNSS group be kept on a public branch (`orbit-data`) for the dashboard, which CelesTrak refuses? | - |

## 11. Keeping this page true

- Section 7 is produced by `python scripts/update_design_doc.py`. Run it after changing a
  schedule, a limit or the bar.
- Sections 2 and 3 are kept by hand. The pull request that closes an issue recolours its box
  and moves its row.
