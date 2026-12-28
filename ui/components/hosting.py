"""How the project is hosted, for the administration console: names, providers and deploy paths in one picture.

The page is ui/components/hosting.html (plain JavaScript, no network); the words are here. They follow
docs/infrastructure.md and server/ as of 28 Dec 2026. Text reaches the page as JSON escaped by embed() and is put in
with textContent, so it is never read as markup.
"""
from pathlib import Path

from ui.components import system_design
from ui.components.frame import fill

PAGE_FILE = Path(__file__).with_name("hosting.html")

# Each part: (name, built | planned | key, in simple terms, key technical details, limits and risks, where it lives).
PARTS = {
    "brw": ("A visitor's browser", "built",
            "Someone opens dashboard.opengnss.org or console.opengnss.org in a normal web browser.",
            ["The names resolve through the project's Cloudflare account",
             "Both apps reach the browser through Cloudflare and its tunnel; the World map also loads its tiles from Google (mt1.google.com)"],
            ["If the server or its tunnel is down, Cloudflare shows its own error page instead of the app"],
            "any web browser"),
    "dns": ("Cloudflare DNS: opengnss.org", "built",
            "The project's own Cloudflare account answers for every name under opengnss.org. The two Streamlit apps' names are proxied (orange cloud), each to its own Cloudflare Tunnel.",
            ["Registered 27 Oct 2026 with Cloudflare Registrar",
             "dashboard.opengnss.org and console.opengnss.org are proxied CNAMEs to <tunnel-id>.cfargotunnel.com, made by cloudflared tunnel route dns",
             "feeds.opengnss.org points at the newsletters Worker, almanac.opengnss.org at the Almanac's Worker",
             "Always Use HTTPS is on for every name, and the oldest TLS version accepted is 1.2 (27 Dec 2026)"],
            ["If Cloudflare's DNS is down, no name under opengnss.org answers"],
            "Cloudflare OpenGNSS account · docs/infrastructure.md"),
    "dhost": ("dashboard.opengnss.org", "built",
              "The public name for the team's satellite dashboard.",
              ["Proxied CNAME to the Cloudflare Tunnel opengnss, which sends it to the running copy of the dashboard on the server",
               "HTTPS certificate issued by Cloudflare"],
              ["Works only while cloudflared on the server is connected to Cloudflare"],
              "Cloudflare DNS record · server/cloudflared.yml"),
    "sdash": ("Server: opengnss-dashboard", "built",
              "The dashboard on the server opengnss, a Google Compute Engine e2-micro on Google Cloud's always-free tier: Streamlit running dashboard.py, with room for two copies so that an update starts beside the version visitors are on.",
              ["Runs all the time: no sleep, no wake-up delay, no monthly hour limit",
               "Restarts itself if it stops and is protected from the out-of-memory killer; the console is stopped first",
               "Memory used in a rush is given back (MALLOC_ARENA_MAX=2)",
               "opengnss-update.timer takes the newest commit of main whose tests have passed every 5 minutes, builds it into its own folder under /opt/opengnss/releases, starts it as a second copy and opens every page there before new visitors are sent to it; a copy that fails is stopped while visitors stay on the version they had, and a commit that fails three times is skipped. The copy before runs on for about 15 minutes, and visitors go back to it if the new one fails",
               "The Space-Track orbit history is pulled every hour from the private archive with a read-only key (opengnss-history.timer), checked, then swapped in whole; the previous copy is kept. Every other file it shows comes from almanac.opengnss.org over HTTPS and is kept on the server's disk",
               "CelesTrak refuses this server, so its newest orbits are the copy the collector sends to almanac.opengnss.org"],
              ["1 GB of memory plus 1 GB of swap and 2 shared vCPUs",
               "It goes back one version, never further; anything older is done by hand",
               "A Google Cloud Monitoring uptime check on /_stcore/health emails when it fails",
               "About 2 GB a month leaves the server; Google's free tier covers 1 GB, then $0.12 per GiB (docs/services.md)"],
              "server/ · dashboard.py"),
    "chost": ("console.opengnss.org", "built",
              "The public name for this administration console.",
              ["Proxied CNAME to the Cloudflare Tunnel opengnss-m1, which sends it to 127.0.0.1:8502 on the console's machine"],
              ["Works only while its own tunnel is connected to Cloudflare"],
              "Cloudflare DNS record · server/cloudflared.yml"),
    "scon": ("The console's machine: opengnss-console", "key",
             "This console, on an Apple M1 computer (a Debian 12 virtual machine set up like the dashboard's server): Streamlit running admin.py as the systemd service opengnss-console, Google sign-in with an allow-list, settings in a secrets file on that machine, never stored in the repository.",
             ["Started only if its secrets file exists: /etc/opengnss/console-secrets.toml, copied to the console's own home so the dashboard cannot read it",
              "Reads GitHub with its token: pull requests, issues, workflow runs, archive run logs",
              "opengnss-update.timer restarts it on every change to main except test-only and Worker-only ones"],
             ["Its standby is the e2-micro",
              "Capped at 450 MB",
              "The Ask page needs a DeepSeek key in the secrets file, or an Ollama on the same computer"],
             "server/ · admin.py · console/"),
    "sub": ("A Substack newsletter email", "built",
            "Substack sends each post as email because its site refuses GitHub's servers (403).",
            ["A person subscribed newsletters@feeds.opengnss.org on Substack's site",
             "Only posts are published; welcome and sign-in mail never is"],
            ["If the subscription lapses, that publication stops arriving"],
            "Substack · issue 152"),
    "mail": ("Cloudflare Email Routing: newsletters@feeds.opengnss.org", "built",
             "Accepts only that one address on feeds.opengnss.org and hands its mail to the Worker.",
             ["All other addresses on feeds.opengnss.org bounce",
              "Configured in the OpenGNSS Cloudflare account"],
             ["Newsletters arrive only while its routing rule points at the Worker"],
             "Cloudflare Email Routing · docs/infrastructure.md"),
    "wrk": ("Cloudflare Worker: opengnss-newsletters", "built",
            "Receives routed mail, stores it privately in KV, and publishes the posts Substack signed (DKIM) as one public feed per publication.",
            ["Deploy from cloudflare/newsletters/ with wrangler",
             "Sign-in and welcome mail never published",
             "The same Worker keeps the contact inbox, privately; this console reads it"],
            ["Worker code changes need a Cloudflare login with access to OpenGNSS"],
            "cloudflare/newsletters/ · wrangler.toml"),
    "feed": ("feeds.opengnss.org/substack/<publication>/feed", "built",
             "Public Atom feeds the collector reads like any other news source (Substack rows in source_candidates.csv).",
             ["One feed URL per Substack publication",
              "Lists title, link, date and a short excerpt"],
             ["If the Worker is down, Substack sources fail until it returns"],
             "cloudflare/newsletters/ · evidence/source_candidates.csv"),
    "repo": ("GitHub: this repository (main)", "built",
             "Open-GNSS/GNSS-Constellation-Health-Monitoring-System, the organisation's public repository: code, registry tables, workflows and decisions.",
             ["The server pulls main every 5 minutes (server/update.sh), so a push reaches both apps within about 5 minutes",
              "The dashboard skips commits that only touch docs, tests, Markdown, admin.py, the console, the Worker or server/; the console skips only test-only and Worker-only commits"],
             ["GitHub outage blocks deploys and what the console reads live"],
             "GitHub · main branch"),
    "clk": ("Cloudflare Worker: opengnss-clock", "built",
            "Starts each job on time. GitHub's own schedules dropped or delayed many runs, so the jobs have none: every 5 minutes this Worker reads evidence/schedule.json from main and starts the jobs due that minute.",
            ["One cron trigger, every 5 minutes",
             "Starts a job through GitHub's workflow_dispatch API on main; a collector run also gets its group",
             "Logs each start and each failure, and pings the Healthchecks.io check clock after each tick that started a job"],
            ["Needs a fine-grained GitHub token (this repository only, Actions: read and write, Contents: read) as its secret GITHUB_TOKEN",
             "A start that fails is not tried again until the job's next time in the table, except the jobs under watch there: one silent for too long is started again once"],
            "cloudflare/clock/ · evidence/schedule.json"),
    "jobs": ("GitHub Actions: the jobs", "built",
             "Workflows the clock Worker starts: archive (documents, catalogues, orbits, news, launches; X no longer, since twitterapi.io shut down on 19 Dec 2026, nor Reddit, whose feeds answer 404 since 18 Nov), registry update, source record, orbit ages, orbit record check, orbit history, the coverage and position-error maps, the live files every 15 minutes, and the nightly backup of the Almanac. The status, risk and scores jobs start after the jobs they read.",
             ["The collector (archive.yml) fetches five groups, each at its own times in evidence/schedule.json; registry rebuilds weekly",
              "It also reads feeds.opengnss.org for Substack",
              "Write to the Almanac, the private archive and the data branches, and read there what another job has finished"],
             ["A start waits while the same workflow is running; GitHub keeps only one waiting, so a third start cancels the waiting one"],
             ".github/workflows/ · evidence/archive.py"),
    # The same three stores as in the System design picture above it on the page, so the same words.
    **{key: system_design.PARTS[key] for key in ("alm", "arc", "data")},
}


def payload():
    return {"parts": {key: {"name": p[0], "kind": p[1], "simple": p[2], "tech": p[3], "limits": p[4], "where": p[5]}
                      for key, p in PARTS.items()}}


def hosting_html(tokens_css, font):
    return fill(PAGE_FILE.read_text(encoding="utf-8"), payload(), __TOKENS__=tokens_css, __FONT__=font)
