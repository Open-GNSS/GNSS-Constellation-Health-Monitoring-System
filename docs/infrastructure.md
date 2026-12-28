# Infrastructure

What the project runs outside this repository, who holds it, and how to get it back. No secrets live here: only where
they are kept. Keep this page current whenever any of it changes.
Each outside service's free limits, our use and the next paid step are in [services.md](services.md).

## Domain: opengnss.org

| What | Value |
|---|---|
| Registrar | Cloudflare Registrar, in the Cloudflare account **OpenGNSS** (`16a8736db713b936302230f75fad84b2`) |
| Registered | 27 Oct 2026, for 1 year: **expires 27 Oct 2027** |
| Name servers | `grace.ns.cloudflare.com`, `vin.ns.cloudflare.com` |
| HTTPS | Always Use HTTPS is on for every name: plain `http` answers 301 to `https`. Minimum TLS version 1.2 (27 Dec 2026) |
| Public owner details | Redacted by Cloudflare; the registrant organisation is the OpenGNSS project |

The OpenGNSS account is the project's own, kept apart from anyone's personal Cloudflare account.
Who administers it, and how to recover it, is not written here.

## Names in use

| Name | What it is |
|---|---|
| `feeds.opengnss.org` (web) | The newsletters Worker: `https://feeds.opengnss.org/substack/<publication>/feed` |
| `almanac.opengnss.org` | The Almanac Worker `opengnss-almanac` (`cloudflare/almanac/`), a Worker custom domain: the write API, the snapshot, trace and history ([almanac.md](almanac.md)) |
| `feeds.opengnss.org` (mail) | Cloudflare Email Routing. Only `newsletters@feeds.opengnss.org` is accepted; all other addresses bounce |
| `dashboard.opengnss.org` | The dashboard (`dashboard.py`) on the server `opengnss`: a proxied CNAME to the Cloudflare Tunnel `opengnss` (`<tunnel-id>.cfargotunnel.com`) |
| `console.opengnss.org` | The administration console (`admin.py`) on the [console's own machine](#the-consoles-machine-and-its-standby): a proxied CNAME to the Cloudflare Tunnel `opengnss-m1` |
| `opengnss.org` (mail) | Cloudflare Email Routing. Only `contact@opengnss.org` is accepted, handed to the Worker `opengnss-newsletters` for the console's Contact inbox; all other addresses bounce |
| `opengnss.org` (web) | Unused for now; kept free for the project's site |

## The dashboard and the console on the server

The dashboard runs on one Google Compute Engine **e2-micro** virtual machine, `opengnss`, in the Google Cloud project
`<project>`, zone `us-central1-a` (Iowa), on
Google Cloud's always-free tier: Debian 12, 1 GB of memory plus 1 GB of swap, a 30 GB standard persistent disk, 2
shared vCPUs that can burst. It runs all the time: no sleep, no wake-up delay, no monthly hour limit. It costs $0
within the free tier; a $1 budget alert emails if anything is ever billed. Everything it runs is in [server/](../server/).

| Part | What it does |
|---|---|
| Cloudflare Tunnel `opengnss` | `cloudflared` on the server dials out to Cloudflare, so the apps need no open port: they listen only on the server itself. `dashboard.opengnss.org` goes to 127.0.0.1:8500; `console.opengnss.org` to 127.0.0.1:8502 ([server/cloudflared.yml](../server/cloudflared.yml)). The DNS records are proxied (orange cloud) CNAMEs, `dashboard` to this tunnel and `console` to `opengnss-m1`, made by `cloudflared tunnel route dns`; Cloudflare issues the HTTPS certificates |
| `opengnss-live` (systemd) | Listens on 127.0.0.1:8500 and passes each new connection to `/opt/opengnss/live.sock`, a link to the socket of the copy visitors get. It is systemd's own `systemd-socket-proxyd`. The tunnel does not open the link itself, because cloudflared refuses WebSockets to a `unix:` service while it runs over HTTP/2 |
| `opengnss-dashboard@a` and `@b` (systemd) | Two places for a copy of the dashboard. One runs; both only from an update until the new release has been watched for about 15 minutes. A copy restarts itself if it stops. If memory runs out, the kernel stops the console first, then a copy no visitor is on yet, and the one they are on last. `opengnss-dashboard` without a letter is the single service used before 26 Dec 2026, kept for the undo below |
| `opengnss-console` (systemd) | The console. Optional: started only if its secrets file exists, and turned off here since 28 Dec 2026, because it [runs on another machine](#the-consoles-machine-and-its-standby). Setup leaves it off. Capped at 450 MB and stopped first if memory runs short, so it can never take the dashboard down |
| `opengnss-update.timer` | Every 5 minutes runs [server/update.sh](../server/update.sh) as `opengnss-deploy`: it fetches `origin/main` into `/opt/opengnss/repo` and takes the newest commit whose four required checks have passed ([server/tested_commit.py](../server/tested_commit.py) asks GitHub; see [below](#tests-must-pass-before-a-release)). It prepares an immutable release under `/opt/opengnss/releases/<sha>`, and reuses or builds a venv under `/opt/opengnss/venvs/<sha256(requirements.txt)>`. If the commit changes the dashboard, it starts that release as the second copy, opens every page there ([scripts/open_pages.py](../scripts/open_pages.py)), and only then moves `/opt/opengnss/live.sock` to it: no visitor waits or is refused. Pages already open stay on the old copy, which runs on for about 15 minutes while the new one is watched, and can take visitors back ([below](#a-release-is-watched-and-can-be-taken-back)). A copy that does not start, or shows an error on a page, is stopped and visitors stay where they are; each failure alerts, and after 3 failed runs the commit is marked in `/var/lib/opengnss-update/skip-commit` until `main` moves on. Until the switch the new copy may use a tenth of a processor, so that visitors keep the rest; opening every page then takes several minutes, and nobody waits for it. Three things are tried again after 5 minutes without counting as a failure: too little free memory, when no second copy is started (see below); a page not drawn within 30 minutes, which alerts; and, with an alert too, a new copy whose Home has no score for a constellation that visitors see scored. Then it repoints `/opt/opengnss/current`, which the console runs from. The console restarts on every deploy except commits that only touch `tests/` and/or `cloudflare/`. As root this updater can only start, stop and reload `opengnss-dashboard@a` and `@b` (a reload settles which copy goes last if memory runs out, the one visitors are sent to, and takes away the processor limit, which the updater does before the switch) and restart `opengnss-console`; changes under `server/` are still applied by a person with setup |
| `opengnss-history.timer` | Every hour runs [server/history-pull.sh](../server/history-pull.sh) as `opengnss-deploy`: it updates a sparse archive clone at `/var/lib/opengnss-history/archive`, copies `orbits/space-track-history` into a staging snapshot, validates every `*_gp_history.json`, and only then atomically repoints `/var/lib/opengnss-history/current` so the dashboard reads either the previous full snapshot or the new full snapshot |
| `opengnss-ready.timer` | On the hour and every 5 minutes, opens Home on the copy visitors get (`scripts/open_pages.py --home-only`, as `opengnss-deploy`). What is drawn from the orbits is kept per UTC hour and per set of orbits, so without it the first visitor after either changes waits while it is worked out again. It takes about 35 MB while it runs, so it skips its turn while the updater runs, and the updater waits for one that is running: it never makes the updater refuse a version for lack of memory. If it fails, that visitor waits; nothing else depends on it |
| [open-home.yml](../.github/workflows/open-home.yml) (GitHub) | After a merge it keeps a connection to the dashboard and opens Home again when that closes, so the first visitor after a restart finds Home already worked out. If it fails, that visitor waits a little longer; nothing else depends on it |
| Uptime check | Google Cloud Monitoring checks <https://dashboard.opengnss.org/_stcore/health> and emails when it fails |

Secrets are never in git. The dashboard's settings (`CONTACT_FORM_URL`, `CONTACT_FORM_TOKEN`)
are in `/etc/opengnss/dashboard.env`. The history pull key is `/etc/opengnss/archive-read-key`
(read-only deploy key on the private archive repository). Optional updater/history pings use `/etc/opengnss/healthchecks-key`,
loaded with systemd credentials and never written into unit files. The console's `secrets.toml`, laid out as
`.streamlit/secrets.example.toml`, is `/etc/opengnss/console-secrets.toml`; setup copies it to
`/var/lib/opengnss-console/.streamlit/secrets.toml`, the home of the console's own user `opengnss-console`, so the dashboard's user `opengnss` cannot read it. Its
`[auth] redirect_uri` is `https://console.opengnss.org/oauth2callback`, and the Google OAuth client lists that address
as an authorised redirect URI.

To recreate them, from a computer with `gcloud` and `cloudflared` signed in, and the two secrets files at hand:

```
gcloud compute instances create opengnss --zone us-central1-a --machine-type e2-micro \
  --image-family debian-12 --image-project debian-cloud --boot-disk-size 30GB --boot-disk-type pd-standard
cloudflared tunnel login                     # pick opengnss.org
cloudflared tunnel create opengnss           # prints the tunnel id, writes ~/.cloudflared/<id>.json
cloudflared tunnel route dns --overwrite-dns opengnss dashboard.opengnss.org
gcloud compute scp ~/.cloudflared/<id>.json server/setup.sh dashboard.env console-secrets.toml opengnss:/tmp/ --zone us-central1-a --tunnel-through-iap
gcloud compute ssh opengnss --zone us-central1-a --tunnel-through-iap   # Google's own tunnel (IAP); then:
sudo install -d /etc/cloudflared /etc/opengnss
sudo mv /tmp/<id>.json /etc/cloudflared/ && sudo mv /tmp/dashboard.env /tmp/console-secrets.toml /etc/opengnss/
sudo bash /tmp/setup.sh <id> <setup-commit>
sudo systemctl disable --now opengnss-console   # a first setup starts it; here it is the standby
```

On the server, the app layout is:

- `/opt/opengnss/repo` - one git checkout updated by the timer
- `/opt/opengnss/releases/<commit-sha>` - immutable release trees
- `/opt/opengnss/venvs/<sha256(requirements.txt)>` - immutable virtual environments
- `/opt/opengnss/copy-a`, `copy-b` - the release each copy of the dashboard runs; a copy without its link does not start
- `/opt/opengnss/live.sock` - atomic symlink to the socket of the copy visitors get
- `/opt/opengnss/current` - atomic symlink to the release the console runs

### The console's machine and its standby

Since 28 Dec 2026 the console runs on an Apple M1 computer, in a Debian 12 virtual machine (3 GB of memory) set up by
the same [server/setup.sh](../server/setup.sh), with a tunnel of its own, `opengnss-m1`. It leaves the e2-micro's memory
to the dashboard. Its updater reports to Healthchecks.io as `server-update-lima-opengnss`; its history pull writes to its
own log only.

Its standby is the e2-micro, which keeps the settings file with the console turned off. To move the console to it:

```
sudo systemctl enable --now opengnss-console                                 # on the e2-micro
readlink -f /opt/opengnss/current | sudo tee -a /var/lib/opengnss-update/console-release   # so that its release is kept
cloudflared tunnel route dns --overwrite-dns opengnss console.opengnss.org   # from a computer signed in to opengnss.org
```

To move it back, run the `cloudflared` line with `opengnss-m1` in place of `opengnss`, then `sudo systemctl disable --now opengnss-console` on the
e2-micro. Each machine has its own tunnel: with one tunnel on both, Cloudflare would send visitors to either.

### Tests must pass before a release

The updater takes the newest commit of `main` whose checks `pytest`, `workers (almanac)`, `workers (clock)` and
`workers (newsletters)` have all passed on that very commit. Tests take about 7 minutes, so a merge is live about 5 to 15
minutes later. Until then, visitors keep the version they have:

| Case | What the updater does |
|---|---|
| The tests still run, or failed | It takes the newest commit before it that has passed, if that one is not live yet; otherwise nothing changes |
| No tests at all | The same. A commit that changes only files no test reads (`README.md`, `.claude/`, see `tests.yml`) starts none; it goes along with the next tested commit |
| GitHub does not answer | Nothing changes |
| Any of these for over an hour | The same, and it alerts: "waiting for over 60 minutes" |

It looks again every 5 minutes. To see what it waits for: `sudo journalctl -u opengnss-update -n 20`. If tests failed only by
chance, run them again on GitHub: the newest run of a commit counts.

### A release is watched, and can be taken back

The updater looks at a new release three times, about 5 minutes apart. Newer commits wait until the third look. Each look
opens every page of the copy visitors are on, with the page checker of the version before it. These speak against a release:

| Sign | Limit |
|---|---|
| A page | shows an error, or is not drawn within 120 s |
| A slow page | over 10 s, and more than twice as long as in the version before |
| Memory | over 1.5 times what the version before held when visitors left it |
| Restarts | it restarted by itself twice |

1. A sign counts only if the same one is still there a minute later: the same page, or the memory, or the restarts.
2. The version before is then looked at in the same way. Each sign is compared by itself, for both looks: if the same page fails
   there too, if it restarted twice as well, or if it takes as long or as much memory, that sign no longer counts.
   Another page that fails only there is no reason to stay.
3. If no sign is left, visitors stay. The updater alerts, except where the version before was only as slow or as large. It
   also alerts, and visitors stay, if Home of the version before does not open.
4. Otherwise visitors go back to the version before, and so does the console. The alert names both commits and the reason.
5. No release goes live after that until a commit on `main` has this line in its message (it can be typed when merging):
   `Clears-rollback: <the commit visitors went back from>`
   It counts once that commit, or a later one, has passed the tests, so the version visitors went back from never returns without its
   mending, and releases are held until it is live. A commit that changes only `README.md` and the like starts no tests,
   and lets nothing through by itself.

It goes back one release, never further. **For the first 10 releases it only reports** "I would have gone back", so that the
limits can be set from what it says (`REPORT_ONLY` in [server/update.sh](../server/update.sh); the count is in
`/var/lib/opengnss-update/watched`).

**Before visitors get a release**, Home's scores in it are compared with those they see. If a score differs by 5 points or
more, or the number of healthy satellites by more than 15, it does not go live. If that is meant, give the score rule
a new name (`RULE` in [ui/satellite_score.py](../ui/satellite_score.py)), or use the line above with the refused commit.
This too only reports for the first 10 releases.

**The console** must answer within 60 s after its restart; otherwise it goes back to the commit it ran before, and the new
one is skipped.

**Little memory**: if memory runs short while both copies run, the old copy stops early. The new one is still watched, and the old one
starts again if visitors have to go back.

While releases are held, the updater alerts again after an hour, until a person has decided. To let releases go on without a commit: `sudo rm /var/lib/opengnss-update/hold`. The held version then goes live again if
nothing newer is tested.

Run setup only from a commit you have reviewed, for example (without the fetch, a commit the server does not have yet
gives an empty script that seems to succeed):

```
sudo -u opengnss-deploy git -C /opt/opengnss/repo fetch -q origin main && sudo -u opengnss-deploy git -C /opt/opengnss/repo show <sha>:server/setup.sh | sudo bash -s <tunnel-id> <sha>
```

Undo the two copies: one command goes back to the single `opengnss-dashboard` on port 8501, without refusing a visitor.
Updates stay off until setup is run again.

```
sudo opengnss-copies one
```

Go back to an earlier release by hand: revert the commit on `main`, or run the undo on that release:

```
sudo ln -sfn /opt/opengnss/releases/<previous-sha> /opt/opengnss/.current.next
sudo mv -Tf /opt/opengnss/.current.next /opt/opengnss/current
sudo opengnss-copies one
sudo systemctl restart opengnss-console   # if enabled
```

A release that changed the rule of the score (`RULE` in [ui/satellite_score.py](../ui/satellite_score.py)): the stored
scores are by the new rule, and the earlier release shows only those by its own. Revert on `main`, so that the scores are
stored by the old rule again. To go back by hand first, put `WORK_OUT_SCORES=1` in `/etc/opengnss/dashboard.env` before
these commands: every score is then worked out on the server. Take it out and restart once the revert is live.

Day to day, on the server: `sudo journalctl -u 'opengnss-dashboard@*' -n 50` (the dashboard's log),
`sudo journalctl -u opengnss-update -n 20` (the last deploys), `sudo journalctl -u opengnss-history -n 20` (the last
history pulls), `systemctl status 'opengnss-dashboard@*' cloudflared`.
If memory is short, the update waits and is tried again. The alert "no room for a second copy" means the updater could
not make room by itself: see what uses the memory with `free -m` and `systemctl status`. The console may be stopped (`sudo systemctl stop opengnss-console`).

After changing `dashboard.env`: `sudo systemctl restart 'opengnss-dashboard@*'`. After changing `console-secrets.toml`,
on the console's machine and on its standby:
`sudo install -o opengnss-console -g opengnss-console -m 600 /etc/opengnss/console-secrets.toml /var/lib/opengnss-console/.streamlit/secrets.toml`,
then `sudo systemctl try-restart opengnss-console`, which leaves a console that is off as it is.

Until 29 Nov 2026 both apps ran on Render's free plan. Render suspended both on 19 Nov 2026 at 21:46 UTC ("Free Tier
Usage Exceeded"): its 750 free instance hours a month are shared across a workspace, and two services awake most of the
time used them up. They stayed down until the move. Render's $7 paid plan needed its $25 a month Pro workspace plan,
because the workspace has more than one member.

## The newsletters Worker

Substack refuses GitHub's servers (403), so Substack posts reach the archive by email (issue 152):

1. A person subscribes `newsletters@feeds.opengnss.org` to each publication on Substack's own site.
2. Email Routing hands each message to the Worker `opengnss-newsletters` (`cloudflare/newsletters/`).
3. The Worker stores the message privately in the KV namespace `opengnss-newsletters`. It publishes only posts that
   Substack signed (DKIM), listing each (title, public link, date, a 300-character excerpt) in that publication's
   feed. Sign-in and welcome mail is never published.
4. The collector reads those feeds like any other (they are the Substack rows of `evidence/source_candidates.csv`).

The same Worker keeps the contact inbox: mail to `contact@opengnss.org` and the dashboard's Contact us form (`POST
/contact`, token `CONTACT_WRITE_TOKEN`) land privately in KV, up to a daily limit. The console reads it with
`CONTACT_READ_TOKEN` (`[admin] contact_read_token` in the console's secrets.toml on the server); attachments wait
for a ClamAV scan that the console starts when the inbox is opened (`.github/workflows/contact-scan.yml`, token
`CONTACT_SCAN_TOKEN`). The three tokens must all differ, or the contact routes refuse to work. Replies go from your
own mail until Email Sending is set up.

Deploy a change from `cloudflare/newsletters/`: `npm ci`, `npm test`, then `npx wrangler deploy`. This needs a
Cloudflare sign-in (`npx wrangler login`) with access to the OpenGNSS account. Settings live in its `wrangler.toml`.

## The clock Worker

GitHub's own schedules drop or delay runs (2 to 15 Dec 2026: 25 of 168 orbital, 25 of 112 news and 20 of 56 X runs never
ran; daily jobs ran 9 to 20 hours late), so the jobs have no GitHub schedule (issue 42). The Worker `opengnss-clock`
(`cloudflare/clock/`) starts them instead:

1. Cloudflare runs it every 5 minutes: its one cron trigger. The account is on Workers Paid (services.md).
2. Each time, it reads the one schedule table, [evidence/schedule.json](../evidence/schedule.json), from `main`, and
   starts every job whose line names that minute (UTC) through GitHub's workflow_dispatch API, on `main`. An
   `archive.yml` job also gets its group. A change to the table takes effect at the first tick after it is merged;
   every minute in it must be a multiple of 5.
3. Each start, and each failure with GitHub's answer, is logged: `npx wrangler tail opengnss-clock` from
   `cloudflare/clock/`, or Workers & Pages › `opengnss-clock` › Logs in the Cloudflare dashboard.
4. Each tick that started a job, or failed to, pings the Healthchecks.io check `clock` (`/0` when all went well, `/1`
   when anything failed). Healthchecks.io emails on a failure, or when no tick reports for 2 hours plus 1 hour's grace
   (a job is due at least every 2 hours).

Its secrets, set with `npx wrangler secret put <NAME>` from `cloudflare/clock/`, never in git:

| Secret | What | Unset |
|---|---|---|
| `GITHUB_TOKEN` | A fine-grained GitHub token that can only start this repository's workflows and read its branches (steps below) | Every due job fails to start, every branch the watchdog reads fails, and the log says so |
| `HEALTHCHECKS_PING_KEY` | The project's Healthchecks.io ping key, the same value as the repository secret | No pings; failures are only in the log |

To make or renew the token (it expires; when it does, every start fails with GitHub's 401 and the `clock` check emails):

1. On GitHub, signed in as an owner of the Open-GNSS organisation: your picture › Settings › Developer settings ›
   Personal access tokens › Fine-grained tokens › Generate new token.
2. Token name `opengnss-clock`; description "Starts the jobs for the clock Worker".
3. Resource owner: **Open-GNSS**.
4. Expiration: Custom, one year from today (the longest GitHub allows). Set yourself a reminder to renew it.
5. Repository access: Only select repositories › `GNSS-Constellation-Health-Monitoring-System`. Nothing else.
6. Permissions › Repository permissions › **Actions: Read and write** (start and list runs) and **Contents: Read-only**
   (the watchdog reads each data branch's newest commit). Leave every other permission at No access (GitHub adds
   Metadata: Read-only by itself). A token without Contents shows as `FAILED to watch coverage: GitHub answered 403 …`
   on every tick, and the `clock` check emails.
7. Generate token and copy it. If the organisation asks for approval, approve it under the organisation's Settings ›
   Personal access tokens › Pending requests.
8. In a terminal, from `cloudflare/clock/` in a checkout of this repository: `npx wrangler secret put GITHUB_TOKEN`,
   and paste the token when asked. It takes effect on the next tick; no deploy is needed.
9. Check: at the next even UTC hour's :15, `npx wrangler tail opengnss-clock` shows `started archive.yml orbital`, and
   the run appears under the repository's Actions › Archive sources.

Healthchecks.io: the check `clock` must exist (Add Check › slug `clock`, name "Clock: starts the jobs on time",
period 2 hours, grace 1 hour) before its pings are kept; until then they answer 404 and the log says so.

Deploy a change from `cloudflare/clock/`: `npm ci`, `npm test`, then `npx wrangler deploy`, with a Cloudflare sign-in
(`npx wrangler login`) that has access to the OpenGNSS account. A change to the table needs no deploy. Cloudflare sets a
cron trigger only on an account that has a workers.dev subdomain (otherwise the deploy uploads the code and stops with
error 10063); opening Workers & Pages in the OpenGNSS dashboard once makes one. The clock still has no web address
(`workers_dev = false`).

## The Almanac Worker

The Almanac ([almanac.md](almanac.md)) is the Cloudflare D1 database `almanac` (id `9a3ffa79-d1d8-49d6-807d-394ec1d2039b`,
created 17 Dec 2026, Western Europe) behind the Worker `opengnss-almanac` (`cloudflare/almanac/`) at
`https://almanac.opengnss.org`, with its snapshots, the jobs' published files and the private copies kept of them ([almanac.md › Files](almanac.md#files)) in the R2 bucket `almanac-snapshots`. It needs Workers Paid ($5 a
month) and R2 turned on in the OpenGNSS account: an administrator of the account buys both.

Its secrets, one token per writer, each also a GitHub repository secret of the same value. Make or replace them from
`cloudflare/almanac/`, signed in with `npx wrangler login` and `gh auth login` (the token is never shown or copied):

```bash
for role in STATUS RISK REGISTRY DECIDER NEWS EXPORT; do t=$(openssl rand -hex 32); printf %s "$t" | npx wrangler secret put TOKEN_$role && printf %s "$t" | gh secret set ALMANAC_TOKEN_$role -R Open-GNSS/GNSS-Constellation-Health-Monitoring-System; done
```

The console's News engine page needs the news token too: `news_token` under `[almanac]` in
`/etc/opengnss/console-secrets.toml` on the console's machine. To replace one leaked token, run the same line with only that role. Unset, that role's writes answer 401.

The clock Worker watches it: a service binding `ALMANAC` (in `cloudflare/clock/wrangler.toml`) reads the snapshot
pointer each tick and restarts a silent engine once (`evidence/schedule.json` › `watch`); deploy the Almanac before the
clock, or the binding has nothing to point at. The nightly export (`almanac-export.yml`, 04:35 UTC) needs
`ALMANAC_TOKEN_EXPORT` and `ARCHIVE_DEPLOY_KEY`; Healthchecks.io check `almanac-export` is created on its first ping.

Its writer runs on GitHub Actions: `almanac-status.yml` (after each RINEX check, and by hand) writes identity first,
then status and decisions; it is the only identity writer, so two runs never overlap. It reads the secrets above and `ARCHIVE_DEPLOY_KEY` (the status engine reads orbit history
from the private archive), then builds risk from that status decision receipt, the reviewed design-life table, SATCAT launch dates and the orbit-data copy, keeps its outbox on the branch `almanac` (never delete it), and pings the
Healthchecks.io check `almanac-write` (created on its first ping). The first run is by hand after
the tokens are set (risk needs migration 0002 and the new RISK token pair; Actions › Almanac status › Run workflow).

Deploy a change from `cloudflare/almanac/`: `npm ci`, `npm test`, then `npx wrangler d1 migrations apply almanac
--remote` (only when `migrations/` gained a file) and `npx wrangler deploy`. When a job starts to use something new in the
Worker, deploy the Worker before the job's change is merged; to undo, revert the job's change first. Snapshots are stored
compressed since the end of 2026: never go back to a Worker whose `reads.js` cannot open them, or every reader refuses them. Migrations only ever add: a new file, never
an edit to an applied one. D1 keeps every minute of the last 30 days (Time Travel): `npx wrangler d1 time-travel info
almanac` shows the bookmark to restore to, and `npx wrangler d1 time-travel restore almanac --timestamp=<UTC time>`
restores the whole database to it (writes after that moment are lost, so export first).

## How to check each part is working

The jobs run on GitHub Actions, started by the clock Worker at the times in `evidence/schedule.json`. Each run reports
to Healthchecks.io, which emails when a run fails or none arrives within its grace time (8 hours). The run logs and
copies live in the private archive repository (`-archive`).

| Part | Where to look | Working means |
|---|---|---|
| The clock | Check `clock`; `npx wrangler tail opengnss-clock` | Up; each tick that started a job says `started ...` |
| Any job | Console › Jobs; Console › Alerts | Its last run ended well, and its Healthchecks.io check is up |
| Collector, each group | Archive `runs/archive.csv` (one line per run: job, start, end, result, what changed); check `archive-<group>` | A line for each run; Console › Sources shows each source's last read time, from the archive's `versions.csv` |
| Orbit records for the dashboard | Branch `orbit-data`, `latest_gnss.json`, sent to the Almanac as well | A new commit after each orbital run (every 2 hours, at :15 past each even UTC hour) that finds CelesTrak's copy changed, which it does 2 to 3 times a day; the dashboard's chip says which copy it read and when the next is due |
| News for the dashboard | Branch `news-data`, `latest_news.json`, sent to the Almanac as well | A new commit after each news run that changed it |
| Orbit history in the private archive | Archive `orbits/space-track-history/*.json`; check `update-tle-data` | A new archive commit on Sundays (and on tracked-satellite list changes), from `orbit-history.yml` |
| Orbit ages | Archive `runs/orbit-ages.csv`; checks `orbit-ages` (the run) and `orbit-fresh` (every satellite's record under 2 days) | Both up after 03:30 UTC each day |
| RINEX check and fitted records | Archive `runs/rinex-check.csv`; branch `orbit-checks`, `orbit_gap.json` and `fitted_orbits.json`; check `rinex-check` | A new commit after each of its 06:00, 14:00 and 22:00 UTC starts |
| Registry and source record | Archive `runs/registry-update.csv`; checks `registry-update` and `source-record`; Console › Approvals | Each Sunday's run ends well; a change arrives as a pull request to decide. The rule for source grades also opens and merges its own, from 31 January 2027: titles ending `(automatic)`, at most three a week, undone with Revert or by setting the grade on Console › Sources |
| The jobs' files in the Almanac | `curl https://almanac.opengnss.org/v1/files` | Each file's `made_at` is as recent as its job's last good run; `latest_gnss` only as its last run that found new orbits |
| Live files | Actions › Live files; `broadcast_live` in the list above | A run every 15 minutes; its `made_at` is under half an hour old. The check `clock` fails for three ticks when it has stopped for 3 hours 15 minutes, then once a day at 00:00 UTC |
| The Almanac | `curl https://almanac.opengnss.org/v1/health` and `/v1/snapshot/latest`; Workers & Pages › `opengnss-almanac` › Logs | `{"ok": true}`; the pointer's `as_of` for each engine is within its cadence |
| Dashboard and console | `dashboard.opengnss.org`, `console.opengnss.org`; the uptime check; `sudo journalctl -u opengnss-update -n 20` on the server | Each opens; the uptime check is passing; the last deploy ended well |

## Other accounts the project uses

| Service | Where | Secret kept in |
|---|---|---|
| GitHub | `Open-GNSS/GNSS-Constellation-Health-Monitoring-System` (the organisation's repository, public since 5 Dec 2026) and the private `Open-GNSS/GNSS-Constellation-Health-Monitoring-System-archive` (moved 5 Dec 2026) | repository secrets |
| twitterapi.io (X posts; shut down for good 19 Dec 2026, X no longer scheduled) | key named `TWITTERAPI_IO_KEY` | repository secret, given only to the collector's `x` and `all` runs (by hand) |
| The news reader's AI model (its service and prices: `evidence/news_reader_settings.py`) | API key `DEEPSEEK_API_KEY`; unset, no new item is read: the answers already recorded stay, and our keyword rules decide the rest | repository secret, given only to the publish-news step |
| Healthchecks.io | ping key `HEALTHCHECKS_PING_KEY` | repository secret, and the clock Worker's secret of the same name |
| GitHub token for the clock | fine-grained token `opengnss-clock` (Open-GNSS, this repository only, Actions: read and write, Contents: read) | the clock Worker's secret `GITHUB_TOKEN` |
| Google Cloud (Compute Engine, always-free tier) | the server `opengnss` (e2-micro, `us-central1-a`): the dashboard, and the console's standby; the $1 budget alert; the uptime check | on the server: `/etc/opengnss/dashboard.env` (contact form), `/etc/opengnss/archive-read-key` (read-only archive key), and `/etc/opengnss/console-secrets.toml` (sign-in, GitHub token, Space-Track, Healthchecks.io; see `.streamlit/secrets.example.toml`) |
| Cloudflare (OpenGNSS account) | the tunnels `opengnss` and `opengnss-m1`; the Workers `opengnss-newsletters` and `opengnss-clock` | each tunnel's credentials, `/etc/cloudflared/<tunnel-id>.json` on its own machine |
