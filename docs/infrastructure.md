# Infrastructure

What the project runs outside this repository, who holds it, and how to get it back. No secrets live here: only where
they are kept. Keep this page current whenever any of it changes.

## Domain: opengnss.org

| What | Value |
|---|---|
| Registrar | Cloudflare Registrar, in the Cloudflare account **OpenGNSS** (`16a8736db713b936302230f75fad84b2`) |
| Registered | 27 Oct 2026, for 1 year: **expires 27 Oct 2027** |
| Auto-renew | **Off**: someone must renew it by hand before it expires (it renews at about $11.20 a year) |
| Name servers | `grace.ns.cloudflare.com`, `vin.ns.cloudflare.com` |
| Public owner details | Redacted by Cloudflare; the registrant organisation is the OpenGNSS project |

The OpenGNSS account is the project's own, kept apart from anyone's personal Cloudflare account. Its admins:

- Sumanth Varma (Super Administrator)
- *A second Super Administrator is still to be invited, so the project never depends on one person.*

Every admin uses two-factor sign-in and keeps their recovery codes. To recover access, a remaining Super
Administrator re-invites the person; if none is left, Cloudflare support recovers the account from the billing owner.

## Names in use

| Name | What it is |
|---|---|
| `feeds.opengnss.org` (web) | The newsletters Worker: `https://feeds.opengnss.org/substack/<publication>/feed` |
| `feeds.opengnss.org` (mail) | Cloudflare Email Routing. Only `newsletters@feeds.opengnss.org` is accepted; all other addresses bounce |
| `dashboard.opengnss.org` | The dashboard (`dashboard.py`) on the server `opengnss`: a proxied CNAME to the Cloudflare Tunnel `opengnss` (`<tunnel-id>.cfargotunnel.com`) |
| `console.opengnss.org` | The administration console (`admin.py`) on the server `opengnss`: a proxied CNAME to the same tunnel |
| `opengnss.org` (mail) | Cloudflare Email Routing. Only `contact@opengnss.org` is accepted, handed to the Worker `opengnss-newsletters` for the console's Contact inbox; all other addresses bounce |
| `opengnss.org` (web) | Unused for now; kept free for the project's site |

## The dashboard and the console on the server

Both apps run on one Google Compute Engine **e2-micro** virtual machine, `opengnss`, in the Google Cloud project
`gnss-health-monitor`, zone `us-central1-a` (Iowa), on
Google Cloud's always-free tier: Debian 12, 1 GB of memory plus 1 GB of swap, a 30 GB standard persistent disk, 2
shared vCPUs that can burst. It runs all the time: no sleep, no wake-up delay, no monthly hour limit. It costs $0
within the free tier; a $1 budget alert emails if anything is ever billed. Everything it runs is in [server/](../server/).

| Part | What it does |
|---|---|
| Cloudflare Tunnel `opengnss` | `cloudflared` on the server dials out to Cloudflare, so no port is open. `dashboard.opengnss.org` goes to 127.0.0.1:8501, `console.opengnss.org` to 127.0.0.1:8502 ([server/cloudflared.yml](../server/cloudflared.yml)). Both DNS records are proxied (orange cloud) CNAMEs to the tunnel, made by `cloudflared tunnel route dns`; Cloudflare issues the HTTPS certificates |
| `opengnss-dashboard` (systemd) | The dashboard. It comes first: it restarts itself if it stops and is protected from the out-of-memory killer |
| `opengnss-console` (systemd) | The console. Optional: started only if its secrets file exists. Capped at 450 MB and stopped first if memory runs short, so it can never take the dashboard down |
| `opengnss-update.timer` | Every 5 minutes runs [server/update.sh](../server/update.sh) as `opengnss-deploy`: it pulls `main`, reinstalls the requirements only when `requirements.txt` changed, and restarts the dashboard only when a path it reads changed (not `docs/`, `tests/`, `console/`, `admin.py`, `cloudflare/`, `server/` or `*.md`). If the dashboard is not healthy (`/_stcore/health`) within a minute, it goes back to the previous commit and skips the bad one until `main` moves on. The console restarts on every change except test-only and Worker-only ones. This updater can only restart `opengnss-dashboard` and `opengnss-console`; changes under `server/` are applied by a person with `sudo bash /opt/opengnss/server/setup.sh <tunnel-id>`. A push reaches the live sites within about 5 minutes |
| `opengnss-history.timer` | Every hour runs [server/history-pull.sh](../server/history-pull.sh) as `opengnss-deploy`: it keeps a sparse, shallow copy of `orbits/space-track-history` from the private archive under `/var/lib/opengnss-history/archive`, with a read-only deploy key (`/etc/opengnss/archive-read-key`) loaded through systemd credentials |
| Uptime check | Google Cloud Monitoring checks <https://dashboard.opengnss.org/_stcore/health> and emails when it fails |

Secrets are never in git. The dashboard's settings (`CONTACT_FORM_URL`, `CONTACT_FORM_TOKEN`, `SPACETRACK_USERNAME` /
`SPACETRACK_PASSWORD`) are in `/etc/opengnss/dashboard.env`. The history pull key is `/etc/opengnss/archive-read-key`
(read-only deploy key on the private archive repository). The console's `secrets.toml`, laid out as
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
cloudflared tunnel route dns --overwrite-dns opengnss console.opengnss.org
gcloud compute scp ~/.cloudflared/<id>.json server/setup.sh dashboard.env console-secrets.toml opengnss:/tmp/ --zone us-central1-a
gcloud compute ssh opengnss --zone us-central1-a   # then:
sudo install -d /etc/cloudflared /etc/opengnss
sudo mv /tmp/<id>.json /etc/cloudflared/ && sudo mv /tmp/dashboard.env /tmp/console-secrets.toml /etc/opengnss/
sudo bash /tmp/setup.sh <id>
```

Day to day, on the server: `sudo journalctl -u opengnss-dashboard -n 50` (the dashboard's log),
`sudo journalctl -u opengnss-update -n 20` (the last deploys), `sudo journalctl -u opengnss-history -n 20` (the last
history pulls), `systemctl status opengnss-dashboard cloudflared`.
After changing `dashboard.env`: `sudo systemctl restart opengnss-dashboard`. After changing `console-secrets.toml`:
`sudo install -o opengnss -m 600 /etc/opengnss/console-secrets.toml /var/lib/opengnss-console/.streamlit/secrets.toml`,
then `sudo systemctl restart opengnss-console`.

Until 29 Nov 2026 both apps ran on Render's free plan. Render suspended both on 19 Nov 2026 at 21:46 UTC ("Free Tier
Usage Exceeded"): its 750 free instance hours a month are shared across a workspace, and two services awake most of the
time used them up. They stayed down until the move. Render's $7 paid plan needed its $25 a month Pro workspace plan,
because the workspace has more than one member.

## The newsletters Worker

Substack refuses GitHub's servers (403), so Substack posts reach the archive by email (issue 152):

1. A person subscribes `newsletters@feeds.opengnss.org` to each publication on Substack's own site.
2. Email Routing hands each message to the Worker `opengnss-newsletters` (`cloudflare/newsletters/`).
3. The Worker keeps only mail that Substack signed (DKIM), stores the raw message privately in the KV namespace
   `opengnss-newsletters`, and lists the post (title, public link, date, a 300-character excerpt) in that
   publication's feed. Sign-in and welcome mail is never published.
4. The archive job reads those feeds like any other (they are the Substack rows of `evidence/source_candidates.csv`).

The same Worker keeps the contact inbox: mail to `contact@opengnss.org` and the dashboard's Contact us form (`POST
/contact`, token `CONTACT_WRITE_TOKEN`) land privately in KV, at most 30 a day. The console reads it with
`CONTACT_READ_TOKEN` (`[admin] contact_read_token` in the console's secrets.toml on the server); attachments wait
for a ClamAV scan that the console starts when the inbox is opened (`.github/workflows/contact-scan.yml`, token
`CONTACT_SCAN_TOKEN`). The three tokens must all differ, or the contact routes refuse to work. Replies go from your
own mail until Email Sending is set up.

Deploy a change from `cloudflare/newsletters/`: `npm ci`, `npm test`, then `npx wrangler deploy`. This needs a
Cloudflare sign-in (`npx wrangler login`) with access to the OpenGNSS account. Settings live in its `wrangler.toml`.

## How to check each part is working

Scheduled jobs run on GitHub Actions and report to Healthchecks.io, which emails when a run fails or none arrives within
its grace time (8 hours). The run logs and copies live in the private archive repository (`-archive`).

| Part | Where to look | Working means |
|---|---|---|
| Any scheduled job | Console › Jobs; Console › Alerts | Its last scheduled run ended well, and its Healthchecks.io check is up |
| Archive job, each group | Archive `runs/archive.csv` (one line per run: job, start, end, result, what changed); check `archive-<group>` | A line for each scheduled run; Console › Sources shows each source's last read time, from the archive's `versions.csv` |
| Orbit records for the dashboard | Branch `orbit-data`, `latest_gnss.json` | A new commit after each orbital run (every 2 hours, at :15 past each even UTC hour) that finds CelesTrak's copy changed, which it does 2 to 3 times a day; the dashboard's chip says which copy it read and when the next is due |
| News for the dashboard | Branch `news-data`, `latest_news.json` | A new commit after each news or X run |
| Orbit history in the private archive | Archive `orbits/space-track-history/*.json`; check `update-tle-data` | A new archive commit on Sundays (and on tracked-satellite list changes), from `orbit-history.yml` |
| Orbit ages | Archive `runs/orbit-ages.csv`; checks `orbit-ages` (the run) and `orbit-fresh` (every satellite's record under 2 days) | Both up after 03:30 UTC each day |
| RINEX check and fitted records | Archive `runs/rinex-check.csv`; branch `orbit-checks`, `orbit_gap.json` and `fitted_orbits.json`; check `rinex-check` | A new commit each day, by about 12:45 UTC (scheduled 06:00 UTC; GitHub starts it about 6 hours late, 11:35–12:40 UTC) |
| Registry and source record | Archive `runs/registry-update.csv`; checks `registry-update` and `source-record`; Console › Approvals | Each Sunday's run ends well; a change arrives as a pull request to decide |
| Dashboard and console | `dashboard.opengnss.org`, `console.opengnss.org`; the uptime check; `sudo journalctl -u opengnss-update -n 20` on the server | Each opens; the uptime check is passing; the last deploy did not roll back |

## Other accounts the project uses

| Service | Where | Secret kept in |
|---|---|---|
| GitHub | `Open-GNSS/GNSS-Constellation-Health-Monitoring-System` (the organisation's repository, public since 5 Dec 2026) and the private `Open-GNSS/GNSS-Constellation-Health-Monitoring-System-archive` (moved 5 Dec 2026) | repository secrets |
| twitterapi.io (X posts) | key named `TWITTERAPI_IO_KEY` | repository secret, given only to the archive job's `x` and `all` runs |
| Healthchecks.io | ping key `HEALTHCHECKS_PING_KEY` | repository secret |
| Google Cloud (Compute Engine, always-free tier) | the server `opengnss` (e2-micro, `us-central1-a`): the dashboard and the console; the $1 budget alert; the uptime check | on the server: `/etc/opengnss/dashboard.env` (contact form, Space-Track), `/etc/opengnss/archive-read-key` (read-only archive key), and `/etc/opengnss/console-secrets.toml` (sign-in, GitHub token, Space-Track, Healthchecks.io; see `.streamlit/secrets.example.toml`) |
| Cloudflare (OpenGNSS account) | the tunnel `opengnss` | its credentials, `/etc/cloudflared/<tunnel-id>.json` on the server |
