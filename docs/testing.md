# How the tests work

Run them all, about two minutes:

```bash
python -m pytest -q -n 4 --dist loadfile
```

One file while you work: `python -m pytest -q tests/test_ui_measures.py`. The three Workers: `npm test` in
`cloudflare/almanac`, `cloudflare/clock` or `cloudflare/newsletters`.

## The layers

| Layer | The question it answers | Where | Data |
|---|---|---|---|
| Rules | Does one rule give the right answer, also with nothing to go on? | most of `tests/test_*.py` | a few rows, made in the test |
| Stored scores | Is each page the same from the stored scores as from scores worked out on the same day's files, and what does it show when a row cannot be used? | `test_stored_scores.py` | the same saved day |
| One real day | Do one day's files, read by the app's own download code, give the right six scores, and does every page draw? | `test_real_day.py`, `test_every_page.py` | the files published on 25 Dec 2026, saved in `tests/fixtures/real_day` (the slot history is made up) |
| Jobs | What does a job do when a source times out, refuses, or is a day late? | the job's own file, `test_scheduled_runs.py` | answers given by the test |
| Almanac | Does each update say what the sources say, and is a batch lost, doubled or half sent? | `test_almanac_*.py` | saved source pages, rows made in the test, a stand-in for the Worker |
| Workers | Does each Cloudflare Worker keep its rules? | `cloudflare/*/worker.test.mjs` | a local database or stand-ins, never the live ones |

Two checks run after the tests, on the real thing. Every status update of the Almanac has its record checked
([almanac/content_check.py](../almanac/content_check.py)), and one that changes more words than `MAX_STATUS_CHANGES`
([almanac/settings.py](../almanac/settings.py)) waits for a person. After a merge the server draws every page of the new
release before it goes live ([server/update.sh](../server/update.sh)).

## Where a new test goes

1. A rule or a sentence: the file named after the module (`ui/measures.py` is in `tests/test_ui_measures.py`).
2. A wrong number seen on a page: `test_real_day.py`, on the saved day, if that day shows it. Otherwise the rule's file,
   with the date and the satellite in the test.
3. A new page, or a new constellation: nothing to write. `test_every_page.py` opens every page in `ui/shell.py`, and
   a constellation's own pages once for each part in `ui/data.py`.
4. A new published file: save it in `tests/real_day.py` (`SOURCES`), and give it a row in
   `test_a_file_refused_after_it_was_read_moves_no_score`. `test_score_inputs.py` then also refuses it from a cold start.
   If a score is made from it, it needs a row in `INPUTS` (`ui/scores.py`) too: no score, never a different one.
   A new figure in a summary goes in `PART`, `SAT` or `READING` (`ui/stored_scores.py`); `test_stored_scores.py` says so.
5. A new source for a job: one test in which it does not answer.

## Rules for a test

- **See it fail first.** Break the code the way the fault would, run the test, put the code back. A test that passes on
  broken code guards nothing.
- **Leave something out.** Most faults that reached the site were about data that was missing, late or refused, while the
  tests gave every function all it wanted. No data must read as no data, never as a good answer.
- **Test what a person gets**, not the text of the code: the number, the word, the release that is live.
- **No test reaches the internet.** `tests/conftest.py` refuses it and names the address.
- **Never fix an answer to a file a weekly job rewrites** (`registry/`, `evidence/source_*.csv`): use a saved copy, or
  the job's own proposal cannot be merged.
- **A saved answer is rewritten only on purpose.** `WRITE_FIXTURES=1 python -m pytest -q tests/test_almanac_risk_card.py`
  writes the risk card's file again; read what changed before you commit it.
- A fault known and not yet mended is marked `xfail(strict=True)` with its date. The test that starts to pass then
  says so, and the mark comes off with the fix.

## When the saved day no longer fits

If a published file changes shape, or the way of scoring changes on purpose, `test_real_day.py` fails. For a changed
rule, work out why each score moved and write the new ones in `SCORES`. For a changed file, save a new day:
`python tests/real_day.py`, then follow the note at the top of that file.

## Before a merge

Four checks must pass on GitHub: `pytest`, the whole suite on Python 3.11, the version the site runs, and the tests of each
Cloudflare Worker, `workers (almanac)`, `workers (clock)` and `workers (newsletters)`. The console's Approve waits for
all four too. Run the suite on 3.12 as well before you push.
