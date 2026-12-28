# Services, limits and costs

Every outside service OpenGNSS uses, what it gives free, what we use today, what happens at the limit, and what the next
step costs. Bundles (one payment covering several products) come first where they exist. Prices were read from each
provider's own page on 16 Dec 2026 unless marked; re-read them before quoting them to anyone.

**Today we pay: about $0.90 a month**: Cloudflare $0.78 (opengnss.org registration, $9.37 a year, invoice) and Google Cloud about $0.12 (outbound traffic over 1 GB, price list). Planned: Cloudflare Workers Paid, $5.00 a month (price list), from when it is turned on. Not monthly: twitterapi.io $20.00, one-off (27 Oct 2026). Every figure is in [the costs ledger](../evidence/costs_ledger.csv).

## At a glance

| Service | What we use it for | Plan | Our use now | Free limit we would hit first | Next step and cost |
|---|---|---|---|---|---|
| Google Cloud | The server `opengnss` (e2-micro) running the dashboard, and standing by for the console; uptime check | Always Free | 1 e2-micro in us-central1 (an e2-medium from 26 to 27 Dec 2026, [a one-day trial](#a-bigger-server)); 30 GB disk (4.4 GB used); **about 2 GB a month of outbound traffic** (1.17 GB from 29 Nov to 16 Dec) | **1 GB a month of outbound traffic**: every page served through the tunnel counts | $0.12 per GiB over 1 GB (Premium tier). A bigger machine: $12 to $49 a month, [below](#a-bigger-server) |
| Cloudflare | DNS, proxy, the tunnel, the domain, Email Routing, the newsletters Worker (with KV and email sending), the clock Worker, the Almanac Worker (`almanac.opengnss.org`) | **Workers Paid, $5 a month** (turned on 17 Dec 2026; in the costs ledger once its first invoice arrives) | 3 Workers (newsletters, clock, almanac), 1 KV namespace, **1 cron trigger** (the clock, every 5 minutes) | Paid plan: 10 million Worker requests a month included, then $0.30 per million; 30 s CPU per request | Nothing needed at our size; the next step is usage over the included amounts |
| Cloudflare D1 | The Almanac's database `almanac`: identity, assertions, decisions, runs (`cloudflare/almanac/`) | Included in Workers Paid | 1 database; about 1,500 rows written a day in v1 (status engine and decisions); point-in-time restore for 30 days | Included a month: 25 billion rows read, 50 million rows written, 5 GB stored; 10 GB per database | $0.001 per million rows read, $1.00 per million rows written, $0.75 per GB-month over 5 GB |
| Cloudflare R2 | The Almanac's snapshots (`almanac-snapshots`): one immutable file per write and the `latest.json` pointer; the files the jobs publish for the pages (`files/`); and a private copy of each, kept for good (`kept/`) | Free tier (billed apart from Workers Paid; needs a payment method on file) | 1 bucket, **0.46 GB on 28 Dec 2026** (Cloudflare's own figure). One snapshot of 0.09 MB per write (1.5 MB before they were compressed): 12 a day on a quiet day, 50 to 100 on the last days. The published files, about 50 MB. The kept copies add about 29 MB a day, 10.5 GB a year. Under 40,000 writes a month, lists included (an estimate from the schedule) | A month: 10 GB stored, 1 million writes, 10 million reads; egress free | $0.015 per GB-month, $4.50 per million writes, $0.36 per million reads |
| GitHub | The public repository and its jobs (Actions), the private archive, data branches (`orbit-data`, `orbit-checks`, `news-data`, `almanac`: the Almanac writers' outboxes) | Free organization | Public repository: Actions free without limit; archive about 77 MB, repository about 86 MB | Scheduled jobs **run late or are dropped** (no guarantee; 25 of 168 orbital runs happened 2-15 Dec), so the Cloudflare clock starts them now; files over 100 MB are refused; anonymous raw-file reads may get 429 | Team, $4 per user a month (3,000 minutes for private repositories) |
| Healthchecks.io | Emails when a scheduled job fails or does not arrive | Hobbyist (free) | 15 checks; 20 with `server-update`, `server-history`, `almanac-write`, `almanac-export` and the console's machine's `server-update-lima-opengnss` | **20 checks** | **Business free for open-source projects, on request** (100 checks); else $20 a month |
| Space-Track | Orbit history (GP history) | Free account | 1 weekly job, new days only | Under 30 queries a minute and 300 an hour; GP data at most once an hour; **one account per person, no sharing** | None: free. Breaking the rules suspends the account |
| CelesTrak | Newest orbits for the dashboard (copied to `orbit-data`) | Free | Every 2 hours, from GitHub | Each group once per 2-hour cycle; **more than 50 errors in 2 hours blocks the IP** (lifted only by hand) | None: free |
| BKG / IGS | Broadcast messages (RINEX) for the daily health and clock check | Free, HTTPS | Daily | No published limit | None |
| twitterapi.io | X posts for the News page, until it shut down for good on 19 Dec 2026 (every address answers 410); X has not been read since 19 Dec 06:56 UTC | Pay as you go (closed); a refund of the unused credit is being calculated (its refund page, 23 Dec 2026) | Key in a repository secret | Closed | $0.15 per 1,000 posts |
| DeepSeek API | The console's Ask page; the news reader, after each news run | Pay as you go | A few questions a day; at most 100 news items a run and $0.25 a day (`evidence/news_reader_settings.py`) | Credit runs out: Ask stops, and the keyword rules sort the news | deepseek-flash: $0.30 per million input tokens ($0.006 when cached), $1.20 per million output; half price off-peak |
| Tailscale | Funnel, when the console's Ask page uses the local model on a Mac | Personal (free) | Occasional | Funnel is in beta; bandwidth limits not published | Standard, $8 per user a month |
| Google sign-in | Who may open the console | Free | A few people | None | None |

## A bigger server

**One-day trial:** on 26 Dec 2026 the server moved to an e2-medium for a team call, and it goes back to the free e2-micro
on 27 Dec. We expect it to cost about **$0.92**: $0.80 for 24 hours of the machine and $0.12 for its internet address. The
real amount goes in the costs ledger once Google bills it. No bigger server is paid for beyond that day.

Google's prices for `us-central1`, read from its price list on 25 Dec 2026, before tax, for a month of 730 hours:

| Machine | Memory | Steady processor share | Pay as you go | 1-year commitment | 3-year commitment |
|---|---|---|---|---|---|
| e2-micro (our usual size) | 1 GB | 0.25 of one | Free | - | - |
| e2-small | 2 GB | 0.5 of one | $12.23 a month | $7.70 | $5.50 |
| **e2-medium (the comfortable size)** | 4 GB | 1 | **$24.46 a month** | $15.41 | $11.01 |
| e2-standard-2 | 8 GB | 2 | $48.92 a month | $30.82 | $22.01 |

- **Allow up to $3.65 a month more** for the public internet address ($0.005 an hour), which Google lists for standard
  machines. Outbound traffic stays as today.
- **What we would get:** e2-small has twice today's memory. e2-medium also has
  four times today's processor share, which is what the slow moments wait for. (An update
  no longer makes a visitor wait: since 26 Dec a new version opens every page beside the old one first.)
- **When we would need it:** pages stay slow after the faster-loading work, memory runs short, or visitors grow.
- **It can be tried first.** Google bills by time used, so e2-medium costs about $1 a day. Changing size
  took the site down for about a minute and a half on 26 Dec 2026. A
  commitment is billed for its whole term, so it comes only after a trial.
- **Credits could cover it:** Google for Startups Cloud's first step, $2,000 (below).

## Things to fix before they cost us

1. **The World map loads Google's map tiles directly (`mt1.google.com`).** That is not licensed by Google's terms and can
   be blocked at any time. Options: Google's Map Tiles API (100,000 tiles a month free, then $0.60 per 1,000), Esri
   (2 million tiles a month free), or OpenStreetMap's own tiles (free, best effort, attribution required).
2. **Outbound traffic from Google Cloud grows with every visitor.** Cloudflare already caches the static files; the
   live parts (the page's websocket and its charts) cannot be cached. Watch the Google Cloud billing report monthly.
   The $1 budget alert only warns; it does not stop billing.
3. **Healthchecks.io's 20 checks** are all taken with the console's machine's: ask for the free Business plan for open-source projects.
4. **The Almanac's snapshot store, R2, is billed apart from Workers Paid.** It holds 10 GB free and nothing in it is
   deleted but old published files. With the kept copies it passes 10 GB **between late August and early November 2027**, at 30 to 39 MB a day: 29 MB of kept maps, the rest snapshots.
   Before the snapshots were compressed, it would have been between mid-March and early July. Check its size in the Cloudflare dashboard monthly. Of the published files it keeps the newest three days of each map and the current copy of the rest, about 50 MB in all. Of the private copies
   (`kept/`), nearly all is the two map jobs' files, 13.6 MB a run and two runs a day; the two live files, every 15 and 60 minutes, are 0.15 GB a year together. Each 10 GB over the free ones costs $0.15 a month.
5. **The server is one machine.** If Google's zone or the machine is down, the dashboard is down. A static copy of Home
   on Cloudflare (free) is the planned answer.

## Startup and open-source programs we could apply to

| Program | What it gives | Who qualifies |
|---|---|---|
| Cloudflare Project Alexandria | Yearly credits: plan upgrades, higher Workers limits, more R2 | Open-source projects, non-profit or mission-aligned |
| Healthchecks.io Business | 100 checks, free | Open-source projects and non-profits, on request |
| Cloudflare for Startups | $10,000 to $350,000 of credits for one year | Under 10 years old, funded in the last 12 months (up to Series B) |
| Google for Startups Cloud | $2,000 (Start) up to $200,000 over 2 years (Scale) | Start: founded in the last 2 years with a working product. Scale: pre-seed to Series A funding |
| GitHub for Startups | $10,000 toward GitHub Enterprise for 12 months | Through a partner investor or accelerator, up to Series B |

## Where the numbers come from

Cloudflare: developers.cloudflare.com/workers/platform/limits/ and /pricing/, /d1/platform/pricing/ and /limits/ (17 Dec 2026), /r2/pricing/ (17 Dec 2026), /email-routing/limits/,
cloudflare.com/plans/. Google Cloud: docs.cloud.google.com/free/docs/free-cloud-features, cloud.google.com/vpc/network-pricing,
cloud.google.com/stackdriver/pricing, cloud.google.com/products/compute/pricing/general-purpose and
docs.cloud.google.com/compute/docs/general-purpose-machines (25 Dec 2026). GitHub: docs.github.com (Actions billing, large files, REST rate limits, events
that trigger workflows), github.com/pricing. Healthchecks.io/pricing. twitterapi.io/pricing.
api-docs.deepseek.com/quick_start/pricing. space-track.org/documentation#/api. celestrak.org/NORAD/documentation/gp-data-formats.php.
igs.bkg.bund.de/access. tailscale.com/pricing and /kb/1223/funnel. cloud.google.com/maps-platform/terms,
developers.google.com/maps/billing-and-pricing/pricing, location.arcgis.com/pricing,
operations.osmfoundation.org/policies/tiles. Startup programs: cloudflare.com/forstartups, the Project Alexandria post on
blog.cloudflare.com, cloud.google.com/startup, github.com/enterprise/startups.

Our own use: the server's network counters (16 Dec 2026), the repositories' sizes on GitHub, and the Healthchecks slugs
in `.github/workflows/`. Update this page and `evidence/costs_ledger.csv` in the same pull request that adds or changes a service.
