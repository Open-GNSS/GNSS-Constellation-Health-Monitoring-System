"""How the project is hosted, for the administration console: names, providers and deploy paths in one picture.

The page is ui/components/hosting.html (plain JavaScript, no network); the words are here. They follow
docs/infrastructure.md and server/ as of 29 Nov 2026. Text reaches the page as JSON escaped by embed() and is put in
with textContent, so it is never read as markup.
"""
from pathlib import Path

from ui.components.frame import fill

PAGE_FILE = Path(__file__).with_name("hosting.html")

# Each part: (name, built | planned | key, in simple terms, key technical details, limits and risks, where it lives).
PARTS = {
    "brw": ("A visitor's browser", "built",
            "Someone opens dashboard.opengnss.org or console.opengnss.org in a normal web browser.",
            ["HTTPS to the hostname; DNS resolves through the project's Cloudflare account",
             "The browser talks only to Cloudflare, which passes the app through the tunnel; it never sees GitHub or the archive"],
            ["If the server or its tunnel is down, Cloudflare shows its own error page instead of the app"],
            "any web browser"),
    "dns": ("Cloudflare DNS: opengnss.org", "built",
            "The project's own Cloudflare account answers for every name under opengnss.org. The two Streamlit apps' names are proxied (orange cloud) to the Cloudflare Tunnel opengnss.",
            ["Registered 27 Oct 2026; renew by hand before 27 Oct 2027",
             "dashboard.opengnss.org and console.opengnss.org are proxied CNAMEs to <tunnel-id>.cfargotunnel.com, made by cloudflared tunnel route dns",
             "feeds.opengnss.org points at the newsletters Worker"],
            ["One Cloudflare Super Administrator so far; a second is still to be invited",
             "Auto-renew is off for the domain"],
            "Cloudflare OpenGNSS account · docs/infrastructure.md"),
    "dhost": ("dashboard.opengnss.org", "built",
              "The public name for the team's satellite dashboard.",
              ["Proxied CNAME to the Cloudflare Tunnel opengnss, which sends it to 127.0.0.1:8501 on the server",
               "HTTPS certificate issued by Cloudflare"],
              ["Works only while cloudflared on the server is connected to Cloudflare"],
              "Cloudflare DNS record · server/cloudflared.yml"),
    "sdash": ("Server: opengnss-dashboard", "built",
              "The dashboard on the server opengnss, a Google Compute Engine e2-micro on Google Cloud's always-free tier: Streamlit running dashboard.py as the systemd service opengnss-dashboard.",
              ["Runs all the time: no sleep, no wake-up delay, no monthly hour limit",
               "Restarts itself if it stops and is protected from the out-of-memory killer; the console is stopped first",
               "opengnss-update.timer pulls main every 5 minutes and restarts it only when a path it reads changed; if it is not healthy (/_stcore/health) within a minute it goes back to the previous commit",
               "Orbits come bundled with the code; the News page fetches latest_news.json from the news-data branch over HTTPS when it opens",
               "CelesTrak refuses this server, so its newest orbits come from latest_gnss.json on the orbit-data branch"],
              ["1 GB of memory plus 1 GB of swap and 2 shared vCPUs, shared with the console",
               "Each restart (each deploy) loses what it kept in memory; the first visit after one is slower",
               "A Google Cloud Monitoring uptime check on /_stcore/health emails when it fails"],
              "server/ · dashboard.py"),
    "chost": ("console.opengnss.org", "built",
              "The public name for this administration console.",
              ["Proxied CNAME to the same tunnel, which sends it to 127.0.0.1:8502 on the server"],
              ["Same tunnel as the dashboard: if the tunnel is down, both names are"],
              "Cloudflare DNS record · server/cloudflared.yml"),
    "scon": ("Server: opengnss-console", "key",
             "This console on the same server: Streamlit running admin.py as the systemd service opengnss-console, Google sign-in with an allow-list, settings in a secrets file on the server never stored in the repository.",
             ["Started only if its secrets file exists: /etc/opengnss/console-secrets.toml, copied to the console's own home so the dashboard cannot read it",
              "Reads GitHub with its token: pull requests, issues, workflow runs, archive run logs",
              "opengnss-update.timer restarts it on every change to main except test-only and Worker-only ones"],
             ["Capped at 450 MB and stopped first if memory runs short, so it can never take the dashboard down",
              "The on-page assistant needs Ollama locally, so it is off on the shared copy"],
             "server/ · admin.py · console/"),
    "sub": ("A Substack newsletter email", "built",
            "Substack sends each post as email because its site refuses GitHub's servers (403).",
            ["A person subscribed newsletters@feeds.opengnss.org on Substack's site",
             "Only post mail is wanted; welcome and sign-in mail is discarded later"],
            ["If the subscription lapses, that publication stops arriving"],
            "Substack · issue 152"),
    "mail": ("Cloudflare Email Routing: newsletters@feeds.opengnss.org", "built",
             "Accepts only that one address on feeds.opengnss.org and forwards valid mail to the Worker.",
             ["All other addresses on the domain bounce",
              "Configured in the OpenGNSS Cloudflare account"],
             ["Misconfigured routing would drop newsletters silently until someone notices"],
             "Cloudflare Email Routing · docs/infrastructure.md"),
    "wrk": ("Cloudflare Worker: opengnss-newsletters", "built",
            "Receives routed mail, keeps only what Substack signed (DKIM), stores the raw message privately in KV, and publishes a public feed per publication.",
            ["Deploy from cloudflare/newsletters/ with wrangler",
             "Sign-in and welcome mail never published"],
            ["KV growth is unbounded until a retention policy is added",
             "Worker code changes need a Cloudflare login with access to OpenGNSS"],
            "cloudflare/newsletters/ · wrangler.toml"),
    "feed": ("feeds.opengnss.org/substack/<publication>/feed", "built",
             "Public Atom feeds the archive job reads like any other news source (Substack rows in source_candidates.csv).",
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
    "jobs": ("GitHub Actions: scheduled jobs", "built",
             "Timed workflows: archive (documents, catalogues, orbits, news, social, X), registry update, source record, orbit refresh and news-data jobs.",
             ["Archive runs on six schedules; registry rebuilds weekly",
              "The archive job also reads feeds.opengnss.org for Substack",
              "Writes to the -archive repository, the news-data branch (latest_news.json) and the orbit-data branch (latest_gnss.json)"],
             ["Scheduled runs can start late or be skipped on GitHub's side"],
             ".github/workflows/ · evidence/archive.py"),
    "arc": ("GitHub: the -archive repository", "built",
            "Private memory of every fetched copy and run logs the console can show.",
            ["Separate repository from main",
             "Archive workflow commits new copies and run summaries"],
            ["Grows without bound; object storage is parked until size matters"],
            "the …-archive repository · evidence/archive.py"),
    "news": ("the news-data branch: latest_news.json", "built",
             "Branch holding the latest bundled news snapshot the dashboard reads.",
             ["Updated by the news-data job on a schedule",
              "Not merged to main; the dashboard fetches latest_news.json from it over HTTPS"],
             ["If the job fails, the dashboard keeps the last snapshot it loaded"],
             "news-data branch · evidence/news.py"),
}


def payload():
    return {"parts": {key: {"name": p[0], "kind": p[1], "simple": p[2], "tech": p[3], "limits": p[4], "where": p[5]}
                      for key, p in PARTS.items()}}


def hosting_html(tokens_css, font):
    return fill(PAGE_FILE.read_text(encoding="utf-8"), payload(), __TOKENS__=tokens_css, __FONT__=font)
