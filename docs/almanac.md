# The Almanac

One traceable record of what each source said, what we measured, and what we hold to be true. It lives in the
Cloudflare D1 database `almanac`, behind one Worker, `opengnss-almanac` (`cloudflare/almanac/`), at
`https://almanac.opengnss.org`. The schema is [`cloudflare/almanac/migrations/0001_core.sql`](../cloudflare/almanac/migrations/0001_core.sql);
read its comments first.

- **Engines write assertions** (what a source said or we measured). **The decider writes decisions** (what we hold,
  the rule that chose it, and every assertion it used, beat, or was confirmed or contradicted by).
- **Nothing is edited.** Create = a new row; update = a newer row; delete = a retraction. The database refuses
  UPDATE, DELETE, and any insert that would take a key already held (so `INSERT OR REPLACE` cannot delete a row).
- **The dashboard reads only the snapshot**, keeps the last good copy on disk, and says how old it is.
- **No engine posts by itself.** Every write goes through `almanac/client.py`: outbox first, retries, receipt.

## The writers (v1)

| Writer | Runs | Writes | Code |
|---|---|---|---|
| Identity sync (token `registry`) | `.github/workflows/almanac-status.yml`, first in every run (after each RINEX check, and by hand): the only identity writer | constellations, planes, slots, blocks, launches, satellites, their PRN, NORAD and COSPAR identifiers, slot periods (only when a slot changed), and the sources. A NORAD or COSPAR number first learned is held from launch; a corrected one is a new dated row. A satellite's block and launch are fixed once written: changing them is a migration | `almanac/identity.py`, `scripts/almanac_identity.py` |
| Status engine (token `status`) | `.github/workflows/almanac-status.yml`: after each successful RINEX check, and when the clock's watchdog starts it | `operating_status` and `lifecycle_phase` assertions for every tracked satellite, from four sources (below) | `almanac/status.py`, `scripts/almanac_status.py` |
| Decider (token `decider`) | the same job, after the status engine's receipt | a decision per satellite and kind only when its value or rule changed, naming every input's part | `almanac/decider.py` |

Both jobs keep their outbox on the branch `almanac` (`outbox/<engine>/`), pushed before and after sending; never
delete that branch. `almanac-status.yml` reports to the Healthchecks.io check `almanac-write`.

**Sources** (`almanac/settings.py` › `SOURCES`): `registry-left-out` (a person's reviewed exclusion, origin
`person`), `broadcast-health` (the operator's broadcast health flag in the IGS daily navigation file, via BKG, origin
`operator`), `commissioning` (our orbit check: new and still moving to its slot, or parked under 30 days, origin
`opengnss`), `catalogue` (no signal ID today and operations ended, from the IGS metadata and GCAT, origin `gcat`).

**Rules, in written order** (`STATUS_RULES`, `LIFECYCLE_RULES`; version 1; the first rule whose source said something
decides):

| | operating_status | lifecycle_phase |
|---|---|---|
| 1 | a person's exclusion | a person's exclusion |
| 2 | the operator's broadcast flag (healthy: in service; unhealthy: not usable) | our commissioning check (on its way: drifting to slot; parked under 30 days: commissioning) |
| 3 | our commissioning check (testing) | the operator's broadcast flag (operational) |
| 4 | no signal and operations ended (retired) | no signal and operations ended (retired) |
| 5 | nothing decides: **unknown**, never in service | nothing decides: unknown |

Every other assertion about the same satellite and kind is kept as an input: `confirms` or `contradicts` when it
comes from another origin than the winner's, `beat` when from the same origin.

**The dashboard** reads only the snapshot (`ui/almanac_status.py`): a satellite counts as healthy only when its
operating status is in service; "x of y" has one denominator everywhere (Home's cards and bar, Overview's header and
funnel): every satellite in service, not usable or with no data, how many have no data said beside it (testing, spare
and retired are outside it); the count
says how old the status is ("Operating status as of 06:41 UTC", or "Operating status not refreshed; as of …"); each
satellite's card shows its status, why, and the source. Each constellation's score is scaled by its share in service:
in service over in service and not usable (no data is in neither), said as "4 of 4 with a status". Home says the count
once, in one line and a bar of four parts (in service and healthy, in service and not, not usable, no data); each
constellation's card has the same four parts with the same marks, the amber one's reasons named after it. With no
snapshot at all it says
"Operating status not read" and applies no status.

## Watching and keeping it (v1)

- **The watchdog** is the clock Worker (`cloudflare/clock/`), on its existing 5-minute tick, through a service binding
  to the Almanac. For each engine in `evidence/schedule.json` › `watch` it reads the snapshot pointer's `as_of`; on
  any tick in the hour after the engine's cadence plus grace (status: 24 h + 6 h) it starts that engine's workflow,
  unless GitHub already holds a run of it since that moment (so once, with no state of its own, and a missed tick
  never loses it), and says so in the tick's report to the Healthchecks.io check `clock`. If the engine stays silent, the check
  `almanac-write` (pinged by the status job) emails. No new cron trigger.
- **The nightly export** (`.github/workflows/almanac-export.yml`, started by the clock at 04:35 UTC) reads the
  snapshot pointer's version as its one cutoff, pages every table up to it with the export token, writes
  `almanac/<table>.csv` to the private archive (`\N` for NULL; text that reads like it gets one more backslash),
  restores them into a fresh SQLite file built from every migration, and keeps them only when every table's row count
  and SHA-256 match, `PRAGMA foreign_key_check` is empty, `integrity_check` is ok, and no table holds fewer rows (nor
  the cutoff is earlier) than in the copy already kept; `almanac/export.json` records the cutoff, counts and hashes. It reports to the
  Healthchecks.io check `almanac-export` and writes one line to the archive's `runs/almanac-export.csv`.

## Tokens and roles

Each writer has its own token, a Worker secret and a GitHub secret of the same value (steps in
[infrastructure.md](infrastructure.md) › The Almanac Worker). A token can only append rows as its role, and every
row says which one wrote it.

| Worker secret | GitHub secret | Role | May write |
|---|---|---|---|
| `TOKEN_STATUS` | `ALMANAC_TOKEN_STATUS` | engine `status` | `assertions` (kinds `operating_status`, `lifecycle_phase`) |
| `TOKEN_REGISTRY` | `ALMANAC_TOKEN_REGISTRY` | `registry` (identity sync) | `identity`, `assertions`, `retractions` |
| `TOKEN_DECIDER` | `ALMANAC_TOKEN_DECIDER` | `decider` | `decisions` |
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
                 "valid_from": "2026-12-16T00:00:00Z", "rule": "rule_2_broadcast_health", "rule_version": "1",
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
| 413 | More than 5,000 rows in one request | refuse |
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
| `GET /v1/export/<table>?after=<rowid>&until=<run id>` | export token | no | Up to 5,000 rows after that rowid, oldest first, with `next`; only rows written by runs up to `until` (required, and no newer than the newest run), so one cutoff gives a consistent dump without a lock |
| `GET /v1/health` | anyone | no | `{"ok": true}` when D1 answers |

Public reads carry public fields only: never a token, a request hash or an idempotency key.

**The snapshot** is every current decision plus identity, published to R2 (`almanac-snapshots`) after each write
as an immutable file `snapshots/<version>-<sha256>.json`, then the pointer `latest.json` is moved to it (only ever
forward: a slower write never moves it back). Its version is the newest run it covers. `published_at` is the newest recorded time among the runs it
covers (it never goes back as versions go up), and the PRN, NORAD, COSPAR and slot shown are the ones in effect then: a snapshot is a function of the database alone, so the
same version always gives the same bytes.

```json
{"schema": "almanac-snapshot/1", "version": 42, "published_at": "2026-12-17T06:41:21Z",
 "as_of": {"status": "2026-12-17T06:41:20Z", "registry": "2026-12-14T09:02:10Z", "decider": "2026-12-17T06:41:40Z"},
 "constellations": [{"id": "E", "name": "Galileo"}],
 "satellites": [{"svn": "E210", "constellation": "E", "block": "GAL-2", "launch": "2016-030", "name": "GSAT0210",
                 "prn": "E01", "norad": "41550", "cospar": "2016-030B", "slot": "E/2/B05"}],
 "decisions": [{"id": 9012, "entity": "E210", "kind": "operating_status", "value": "not usable",
                "valid_from": "2026-12-16T00:00:00Z", "decided_at": "2026-12-17T06:41:40Z",
                "rule": "rule_2_broadcast_health", "rule_version": "1",
                "why": "the operator's own broadcast flag", "source": "Broadcast health flag (BKG daily navigation file)"}]}
```

`as_of` is the latest finish time among each engine's `ok` runs, so the page can say "Status as of 06:41" instead of
passing old data off as current. `sha256` is of the file's bytes; a reader checks it before keeping the file.
