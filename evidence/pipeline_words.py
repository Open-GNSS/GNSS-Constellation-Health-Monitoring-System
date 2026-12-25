"""Plain and technical wording for each live-pipeline stage.

Each entry is keyed by the stage key from evidence/pipeline.py.
"""
from evidence.console_settings import ARCHIVE_REPOSITORY, JOBS
from evidence.decision_settings import REPOSITORY
from evidence.sources import ARCHIVED_SOURCES

_JOBS_BY_KEY = {job.key: job for job in JOBS}
PROJECT_REPOSITORY = REPOSITORY
ARCHIVE_REPOSITORY_NAME = ARCHIVE_REPOSITORY
PROJECT_AND_ARCHIVE_REPOSITORIES = [PROJECT_REPOSITORY, ARCHIVE_REPOSITORY_NAME]
PROJECT_REPOSITORY_ONLY = [PROJECT_REPOSITORY]
ARCHIVE_REPOSITORY_ONLY = [ARCHIVE_REPOSITORY_NAME]


def _workflow_file(stage_key):
    job = _JOBS_BY_KEY.get(stage_key)
    return f".github/workflows/{job.workflow}" if job else ""


def _schedule_group(stage_key):
    job = _JOBS_BY_KEY.get(stage_key)
    return job.group if job else ""

PLAIN_STATES = {
    "running now": "working now",
    "done": "finished fine",
    "failed": "had a problem",
    "waiting": "waiting",
    "off": "switched off",
}

SETTING_SENTENCES = {
    "ACTIONS": "What each decision choice does to the pull request after the decision comment is written.",
    "ARCHIVE_OBJECTS_DIR": "Folder name inside the archive repository where raw copies are stored by fingerprint.",
    "ARCHIVE_RUNS_DIR": "Folder name inside the archive repository where run-log CSV files are kept.",
    "ARCHIVE_RUN_COLUMNS": "Exact column order used when writing each run-log line.",
    "ARCHIVE_VERSIONS_FILE": "CSV file name inside the archive repository that records every change (a changed copy or a page becoming gone).",
    "BACKOFF_FIRST": "How long a source is held off after its first refusal before it may be asked again.",
    "BACKOFF_LONGEST": "Maximum refusal back-off wait, even after repeated refusals.",
    "CHOICES": "Decision words shown to reviewers for approve, approve-after-changes, or reject.",
    "DECISION_MARKER": "HTML marker added to decision comments so outcomes can be counted later.",
    "DOWNLOAD_TRIES": "How many times one failed download is attempted in a single run.",
    "GROUPS": "Display groups and order used on the Approvals page.",
    "KINDS": "Maps each decision label kind to the group shown on the Approvals page.",
    "LABEL_PREFIX": "Prefix that marks pull-request labels as decision labels.",
    "MAX_COPY_BYTES": "Largest raw copy size accepted before a fetch is stopped.",
    "MERGE_METHOD": "GitHub merge method used when an approved pull request is merged.",
    "MIN_GAP_BETWEEN_DOWNLOADS": "Per-site minimum wait between two requests to the same site (a named host or any host under it).",
    "NAVIGATION_ORBITS": "Orbit classes (period and inclination) that count as a navigation satellite's when picking new payloads out of Space-Track's list.",
    "NEVER_FETCH": "Host-name fragments the archive fetcher refuses before any request, including redirects to them.",
    "ORBIT_ALERT_DAYS": "Age in days from which an orbit record is marked as alert.",
    "ORBIT_STALE_DAYS": "Age in days from which an orbit record is marked as stale.",
    "ORBIT_FIT_MIN_SAMPLES": "Fewest broadcast positions needed before a fitted orbit record is attempted.",
    "ORBIT_FIT_MAX_KM": "Largest allowed fit error before a fitted orbit record is treated as a burn and left out.",
    "ORBIT_AGE_COLUMNS": "Exact column order used when writing the per-satellite orbit-age table.",
    "RECENT_LAUNCH_DAYS": "How many days back Space-Track's list of newly launched payloads reaches.",
    "REFUSAL_STATUSES": "HTTP statuses treated as refusals that trigger persistent back-off.",
    "REGISTRY_CONSTELLATIONS_FILE": "Registry file name that maps system letters to constellation names.",
    "REGISTRY_DASHBOARD_SATELLITES_FILE": "Registry file name listing satellites shown on the dashboard, in display order.",
    "REGISTRY_SATELLITES_FILE": "Registry table file name for core satellite identity rows.",
    "REGISTRY_SIGNAL_IDS_FILE": "Registry table file name for signal-ID history rows.",
    "REGISTRY_SIGHTINGS_FILE": "Registry table file name for satellites CelesTrak lists before the IGS file does.",
    "REQUEST_TIMEOUT_SECONDS": "Per-request timeout for calls to outside servers.",
    "RUN_LOGS": "Run-log CSV files the console reads from the private archive repository.",
    "REQUIRED_CHECK": "Name of the GitHub check that must pass before merge approval can merge.",
    "TESTS_WORKFLOW": "Workflow file name treated as the tests-on-main source in the console.",
    "WAIT_BETWEEN_TRIES_SECONDS": "Base pause between download tries inside one run.",
    "WAIT_WARN_DAYS": "Days a waiting decision item may wait before it is shown as overdue (warning once it has waited longer than this).",
}

STAGES = {
    "archive_documents": {
        "plain_name": "Collect official documents",
        "what_happens": [
            "Once a day, a program downloads the official satellite metadata file.",
            "It saves a new dated copy only when that file changed.",
            "It writes one run-log line so people can see what happened.",
        ],
        "why_it_matters": "This file is the main reference for which satellite is which.",
        "technical": {
            "workflow_file": _workflow_file("archive_documents"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_documents"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_documents')}"],
            "inputs": [
                "Group 'documents' in evidence/sources.py",
                "Source limits from evidence/settings.py",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "REQUEST_TIMEOUT_SECONDS",
                "DOWNLOAD_TRIES",
                "WAIT_BETWEEN_TRIES_SECONDS",
                "MIN_GAP_BETWEEN_DOWNLOADS",
                "MAX_COPY_BYTES",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/settings.py",
                "evidence/sources.py",
            ],
            "limits": [
                "Scheduled runs can start late on GitHub Actions.",
                "A source can fail all retries and stop this stage with a failure result.",
            ],
        },
    },
    "archive_catalogues": {
        "plain_name": "Collect satellite catalogues",
        "what_happens": [
            f"Once a day, a program downloads {len(ARCHIVED_SOURCES['catalogues'])} public satellite catalogue files.",
            "It saves a new copy only when a downloaded file changed.",
            "It records the run outcome in the archive run log.",
        ],
        "why_it_matters": "These files add owner and status details used in checks.",
        "technical": {
            "workflow_file": _workflow_file("archive_catalogues"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_catalogues"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_catalogues')}"],
            "inputs": [
                "Group 'catalogues' in evidence/sources.py",
                "Source limits from evidence/settings.py",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "DOWNLOAD_TRIES",
                "WAIT_BETWEEN_TRIES_SECONDS",
                "MIN_GAP_BETWEEN_DOWNLOADS",
                "MAX_COPY_BYTES",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/settings.py",
                "evidence/sources.py",
            ],
            "limits": [
                "The catalogue can change layout or availability without notice.",
                "This run can finish late if earlier scheduled jobs are delayed.",
            ],
        },
    },
    "archive_orbital": {
        "plain_name": "Collect orbit data",
        "what_happens": [
            "Four times a day, a program downloads GNSS orbit records from CelesTrak.",
            "It saves a new copy only when the data changed, then logs the run.",
            "For this source, the two-hour site gap means one try per run.",
            "A second step publishes the newest copy for the public dashboard, which CelesTrak refuses.",
        ],
        "why_it_matters": "These records are kept for archive history and later checks.",
        "technical": {
            "workflow_file": _workflow_file("archive_orbital"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_orbital"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_orbital')}",
                         "python scripts/latest_orbits.py --archive archive --out latest_gnss.json --outside-group"],
            "inputs": [
                "Group 'orbital' in evidence/sources.py",
                "Source limits from evidence/settings.py",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
                "latest_gnss.json on branch orbit-data in the project repository",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "REQUEST_TIMEOUT_SECONDS",
                "MIN_GAP_BETWEEN_DOWNLOADS",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "scripts/latest_orbits.py",
                "evidence/settings.py",
                "evidence/sources.py",
            ],
            "limits": [
                "CelesTrak is rate-limited in settings to one request every 2 hours.",
                "If CelesTrak refuses the dashboard, it reads latest_gnss.json from branch orbit-data; if that fails too, its own held rows and orbit history data files.",
            ],
        },
    },
    "archive_news": {
        "plain_name": "Collect news",
        "what_happens": [
            "Every three hours, a program visits news and official feed pages from the news list.",
            "It saves changed copies and records the full run result.",
            "A failed news source is recorded, but this stage fails only if the run breaks or every tried source fails.",
        ],
        "why_it_matters": "This keeps a dated record of reports that can support later human review.",
        "technical": {
            "workflow_file": _workflow_file("archive_news"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_news"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_news')}"],
            "inputs": [
                "Group 'news' in evidence/sources.py",
                "Candidate-source list in evidence/source_candidates.csv",
                "Source limits from evidence/settings.py",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "DOWNLOAD_TRIES",
                "WAIT_BETWEEN_TRIES_SECONDS",
                "REFUSAL_STATUSES",
                "BACKOFF_FIRST",
                "BACKOFF_LONGEST",
                "NEVER_FETCH",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/settings.py",
                "evidence/sources.py",
                "evidence/source_candidates.csv",
            ],
            "limits": [
                "Some sources can repeatedly fail and remain visible as failed in the run result.",
                "Two blocked tracker hosts are never fetched by policy in settings.",
            ],
        },
    },
    "archive_social": {
        "plain_name": "Collect social posts",
        "what_happens": [
            "Once a day, a program reads social feeds and saves changed copies.",
            "It logs the run result even when nothing changed.",
            "These posts are kept mainly so their links can be checked later.",
        ],
        "why_it_matters": "This helps catch new links early while treating social posts as pointers, not final proof.",
        "technical": {
            "workflow_file": _workflow_file("archive_social"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_social"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_social')}"],
            "inputs": [
                "Group 'social' in evidence/sources.py",
                "Source limits and back-off rules from evidence/settings.py",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "REQUEST_TIMEOUT_SECONDS",
                "MIN_GAP_BETWEEN_DOWNLOADS",
                "REFUSAL_STATUSES",
                "BACKOFF_FIRST",
                "BACKOFF_LONGEST",
                "NEVER_FETCH",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/settings.py",
                "evidence/sources.py",
            ],
            "limits": [
                "Social feeds can rate-limit quickly, so this stage runs once daily.",
                "Social posts cannot corroborate evidence in current confidence rules.",
            ],
        },
    },
    "archive_launches": {
        "plain_name": "Collect recently launched payloads",
        "what_happens": [
            "Once a day, a program logs in to Space-Track and reads its list of payloads launched in the last 60 days.",
            "It saves a new dated copy only when the list changed, and logs the run result.",
            "The weekly registry update then proposes any payload in a navigation orbit that no table lists yet.",
        ],
        "why_it_matters": "Space-Track lists a new satellite weeks before the IGS file does, so this is how a launch is noticed early.",
        "technical": {
            "workflow_file": _workflow_file("archive_launches"),
            "workflow_job": "archive",
            "schedule_group": _schedule_group("archive_launches"),
            "commands": [f"python scripts/archive_sources.py --archive archive --group {_schedule_group('archive_launches')}"],
            "inputs": [
                "Group 'launches' in evidence/sources.py",
                "The Space-Track login, from the SPACETRACK_USERNAME and SPACETRACK_PASSWORD secrets",
            ],
            "outputs": [
                "Archive objects and versions in the private archive repository",
                "Run log line in archive/runs/archive.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "RECENT_LAUNCH_DAYS",
                "NAVIGATION_ORBITS",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/recent_launches.py",
                "evidence/settings.py",
                "evidence/sources.py",
            ],
            "limits": [
                "Space-Track allows one login an hour, so this stage runs once a day and apart from orbit ages.",
                "A geostationary navigation satellite looks like any communications satellite and is not picked out.",
            ],
        },
    },
    "archive": {
        "plain_name": "Keep a copy of each archived source",
        "what_happens": [
            "Changed copies are stored in a private history repository.",
            "Each copy is named by fingerprint, so unchanged files are not duplicated.",
            "Run logs are kept so every scheduled run can be traced later.",
        ],
        "why_it_matters": "The archive is the audit trail that lets people verify what was known and when.",
        "technical": {
            "workflow_file": _workflow_file("archive_documents"),
            "workflow_job": "archive",
            "schedule_group": "",
            "commands": ["python scripts/archive_sources.py --archive archive"],
            "inputs": [
                "Fetched source responses from each archive group run",
                "Archive layout settings in evidence/settings.py",
            ],
            "outputs": [
                "objects/ and versions.csv in the private archive repository",
                "runs/archive.csv in the private archive repository",
            ],
            "repositories": ARCHIVE_REPOSITORY_ONLY,
            "settings": [
                "ARCHIVE_OBJECTS_DIR",
                "ARCHIVE_VERSIONS_FILE",
                "ARCHIVE_RUNS_DIR",
                "ARCHIVE_RUN_COLUMNS",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/archive.yml",
                "scripts/archive_sources.py",
                "evidence/settings.py",
            ],
            "limits": [
                "Storage grows over time and is currently managed in git.",
                "Archive writes depend on the deploy key and GitHub push availability.",
            ],
        },
    },
    "registry_update": {
        "plain_name": "Rebuild the satellite list",
        "what_happens": [
            "Once a week, a program rebuilds satellite tables from the latest archived IGS file.",
            "If the tables changed, it opens or updates one GitHub proposal page (pull request).",
            "It also rebuilds the catalogue and library tables from the archived GCAT files, in the same proposal.",
            "It runs the test suite before opening or updating that proposal; the check that every broadcasting "
            "satellite is tracked or explained runs on the proposal itself, so it blocks the merge, not the proposal.",
        ],
        "why_it_matters": "This updates satellite identity data through review instead of direct edits to main.",
        "technical": {
            "workflow_file": _workflow_file("registry_update"),
            "workflow_job": "propose",
            "schedule_group": _schedule_group("registry_update"),
            "commands": [
                "python scripts/build_registry.py --archive archive --report \"$RUNNER_TEMP/registry-changes.md\"",
                "python scripts/build_catalogue_table.py --archive archive --report \"$RUNNER_TEMP/catalogue-changes.md\"",
                "python scripts/build_library_table.py --archive archive",
                "python scripts/describe_table_changes.py --report \"$RUNNER_TEMP/registry-changes.md\"",
                "python -m pytest -q -m \"not coverage_gate\" (the coverage gate runs in the proposal's own Tests job)",
                "gh pr edit registry-update --add-label \"decision: registry update\" --body-file \"$RUNNER_TEMP/registry-changes.md\" (when an open PR already exists)",
                "gh pr create --base main --head registry-update --title \"Registry update from the IGS satellite metadata file\" --label \"decision: registry update\" --body-file \"$RUNNER_TEMP/registry-changes.md\" (when no open PR exists)",
            ],
            "inputs": [
                "Latest archived IGS metadata copy in the archive repository",
                "Latest archived GCAT copies (satcat.tsv, psatcat.tsv, ftocat.tsv) in the archive repository",
                "Current registry tables in registry/",
            ],
            "outputs": [
                "registry/satellites.csv and registry/signal_ids.csv",
                "registry/catalogue.csv, registry/library_counts.csv and registry/library_matching.csv (from GCAT)",
                "Pull request from branch registry-update to main",
                "Run log line in archive/runs/registry-update.csv",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "REGISTRY_SATELLITES_FILE",
                "REGISTRY_SIGNAL_IDS_FILE",
                "REGISTRY_CONSTELLATIONS_FILE",
                "REGISTRY_SIGHTINGS_FILE",
            ],
            "settings_files": ["evidence/registry_settings.py"],
            "paths": [
                ".github/workflows/registry-update.yml",
                "scripts/build_registry.py",
                "registry/satellites.csv",
                "registry/sightings.csv",
                "registry/signal_ids.csv",
                "evidence/registry_settings.py",
            ],
            "limits": [
                "If the IGS file layout changes, the build exits and no tables are written.",
                "A proposal is created only when registry/ actually changes.",
            ],
        },
    },
    "orbit_ages": {
        "plain_name": "Measure orbit record ages",
        "what_happens": [
            "Once a day, a program checks the newest orbit record for each tracked satellite.",
            "If CelesTrak has old or missing rows, one Space-Track read can fill them in.",
            "It saves one run-log line and one per-satellite age table in the private archive.",
        ],
        "why_it_matters": "This gives a daily watch of record freshness across every tracked constellation.",
        "technical": {
            "workflow_file": _workflow_file("orbit_ages"),
            "workflow_job": "run",
            "schedule_group": _schedule_group("orbit_ages"),
            "commands": [
                "python scripts/orbit_ages.py --archive archive --outcome \"$RUNNER_TEMP/orbit-ages.json\"",
                "jq -r '.line // \"\"' \"$OUTCOME_FILE\" 2>/dev/null",
            ],
            "inputs": [
                "Tracked NORAD IDs from config/config.py",
                "Newest CelesTrak rows and optional Space-Track login credentials",
            ],
            "outputs": [
                "archive/runs/orbit-ages.csv",
                "archive/runs/orbit-age-by-satellite.csv",
                "Outcome JSON for Healthchecks.io pings",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "ORBIT_ALERT_DAYS",
                "ORBIT_STALE_DAYS",
                "ORBIT_AGE_COLUMNS",
            ],
            "settings_files": ["evidence/settings.py"],
            "paths": [
                ".github/workflows/orbit-ages.yml",
                "scripts/orbit_ages.py",
                "data/celestrak.py",
                "data/spacetrack.py",
                "evidence/settings.py",
            ],
            "limits": [
                "Space-Track can be skipped when no login is set or when it refuses this run.",
                "Old or missing orbit records do not fail the run; they are recorded as alert, stale, or missing.",
            ],
        },
    },
    "rinex_check": {
        "plain_name": "Measure orbit-record broadcast gaps and fit fresh records",
        "what_happens": [
            "Three times a day, at 06:00, 14:00 and 22:00 UTC, a program compares each tracked satellite's nearest orbit record with its own broadcast orbit over the day, and fits a fresh orbit record to those broadcast positions where regular records are stale.",
            "It also checks yesterday's fitted record against today's broadcast positions, so a bad fit would be caught the next day.",
            "It saves the day's markdown report, gap JSON and fitted records in the private archive, then records one run-log line.",
            "It publishes the day's derived JSON and fitted records to branch orbit-checks for the public dashboard to read.",
        ],
        "why_it_matters": "This checks daily whether orbit records still match broadcast orbits within expected kilometre gaps, and leaves behind a fresh fitted record when they do.",
        "technical": {
            "workflow_file": _workflow_file("rinex_check"),
            "workflow_job": "run",
            "schedule_group": _schedule_group("rinex_check"),
            "commands": [
                "python scripts/orbit_record_gap.py ${DAY_INPUT:+--day \"$DAY_INPUT\"} --json \"$RUNNER_TEMP/gap.json\" --fitted \"$RUNNER_TEMP/fitted.json\" --previous-fitted-dir archive/orbits/fitted --checked-dir archive/orbits/broadcast-gap --summary-out \"$RUNNER_TEMP/gap-summary.txt\" > \"$RUNNER_TEMP/gap.md\"",
                "python ../scripts/log_run.py --archive . --log rinex-check --job \"rinex check\" --started \"$STARTED\" --result \"$RESULT\" --changed \"$CHANGED\"",
            ],
            "inputs": [
                "Tracked satellites from registry tables",
                "The IGS merged navigation file for the checked day",
                "History and current GNSS orbit records",
            ],
            "outputs": [
                "archive/orbits/broadcast-gap/<day>.md and <day>.json in the private archive repository",
                "archive/orbits/fitted/<day>.json in the private archive repository",
                "Run log line in archive/runs/rinex-check.csv",
                "orbit_gap.json on branch orbit-checks in the project repository",
                "fitted_orbits.json on branch orbit-checks in the project repository",
            ],
            "repositories": PROJECT_AND_ARCHIVE_REPOSITORIES,
            "settings": [
                "RUN_LOGS",
            ],
            "settings_files": ["evidence/console_settings.py"],
            "paths": [
                ".github/workflows/rinex-check.yml",
                "scripts/orbit_record_gap.py",
                "analysis/orbit_fit.py",
                "scripts/log_run.py",
                "evidence/console_settings.py",
            ],
            "limits": [
                "The IGS daily file for a day usually lands by 01:30 UTC the next day, but some days much later; until a run finds it, the newest day shown is a day older.",
                "The branch publish step touches only orbit-checks, never main.",
            ],
        },
    },
    "decision_waiting": {
        "plain_name": "A change waits for a person",
        "what_happens": [
            "A proposal page on GitHub is marked as waiting for a decision label.",
            "After a decision, it can stay open for requested edits, or later be merged or closed.",
            "The waiting list is shown on the Approvals page.",
        ],
        "why_it_matters": "A person checks each proposed data change before it moves forward.",
        "technical": {
            "workflow_file": "",
            "workflow_job": "",
            "schedule_group": "",
            "commands": [
                "Label-based queue in GitHub pull requests (decision: <kind>)",
            ],
            "inputs": [
                "Open pull requests in the main repository",
                "Decision labels with the configured prefix",
            ],
            "outputs": [
                "Queue of waiting items on console/approvals.py",
            ],
            "repositories": PROJECT_REPOSITORY_ONLY,
            "settings": [
                "LABEL_PREFIX",
                "KINDS",
                "GROUPS",
                "WAIT_WARN_DAYS",
            ],
            "settings_files": ["evidence/decision_settings.py"],
            "paths": [
                "evidence/decision_settings.py",
                "evidence/decisions.py",
                "console/approvals.py",
            ],
            "limits": [
                "Queue speed depends on human availability.",
                "Any new decision kind not in KINDS is grouped under Other kinds.",
            ],
        },
    },
    "decision_made": {
        "plain_name": "A person decides",
        "what_happens": [
            "A reviewer records one decision with a reason on the proposal page.",
            "The choice can approve, ask for changes, or reject.",
            "The decision stays attached to that proposal record.",
        ],
        "why_it_matters": "Every approved or rejected change has a human reason attached.",
        "technical": {
            "workflow_file": "",
            "workflow_job": "",
            "schedule_group": "",
            "commands": [
                "Decision action in console/approvals.py via evidence/decisions.py",
            ],
            "inputs": [
                "Selected waiting pull request",
                "Decision choice and required reason",
            ],
            "outputs": [
                "Decision comment marker and pull-request state update in GitHub",
            ],
            "repositories": PROJECT_REPOSITORY_ONLY,
            "settings": [
                "CHOICES",
                "ACTIONS",
                "DECISION_MARKER",
                "REQUIRED_CHECK",
                "MERGE_METHOD",
            ],
            "settings_files": ["evidence/decision_settings.py"],
            "paths": [
                "evidence/decision_settings.py",
                "evidence/decisions.py",
                "console/approvals.py",
            ],
            "limits": [
                "A missing reason blocks the decision action.",
                "Merge approval is gated by the configured required check.",
            ],
        },
    },
    "merged_main": {
        "plain_name": "The change goes live",
        "what_happens": [
            "After approval, the proposal is merged into main.",
            "A push to main starts the tests job for that merged commit.",
            "The merge event is visible in the proof feed.",
        ],
        "why_it_matters": "This is the handoff from reviewed proposal to the live branch history.",
        "technical": {
            "workflow_file": _workflow_file("tests"),
            "workflow_job": "pytest",
            "schedule_group": _schedule_group("tests"),
            "commands": ["python -m pytest -q"],
            "inputs": [
                "Merged commit on main",
                "Repository code and test dependencies",
            ],
            "outputs": [
                "GitHub check result on the merged commit",
                "Tests run link in GitHub Actions",
            ],
            "repositories": PROJECT_REPOSITORY_ONLY,
            "settings": [
                "REQUIRED_CHECK",
                "MERGE_METHOD",
                "TESTS_WORKFLOW",
            ],
            "settings_files": ["evidence/decision_settings.py", "evidence/console_settings.py"],
            "paths": [
                ".github/workflows/tests.yml",
                "evidence/decision_settings.py",
                "evidence/console_settings.py",
            ],
            "limits": [
                "If tests fail on main, the change is merged but flagged as failed.",
                "This stage has no cron and only advances on merge events.",
            ],
        },
    },
    "dashboard": {
        "plain_name": "The dashboard shows it",
        "what_happens": [
            "The merged changes are ready to appear in the dashboard once tests on main pass.",
            "The live pipeline tracks this step from tests on main run results.",
            "People can then see the updated state in the dashboard views.",
        ],
        "why_it_matters": "It confirms that a reviewed and tested change is ready for users.",
        "technical": {
            "workflow_file": _workflow_file("tests"),
            "workflow_job": "pytest",
            "schedule_group": _schedule_group("tests"),
            "commands": ["python -m pytest -q"],
            "inputs": [
                "Registry files in registry/",
                "History orbit files in data/ plus live CelesTrak state",
            ],
            "outputs": [
                "Dashboard pages rendered from current repository data",
                "Tests-on-main proof events in the live pipeline",
            ],
            "repositories": PROJECT_REPOSITORY_ONLY,
            "settings": [
                "REGISTRY_DASHBOARD_SATELLITES_FILE",
                "TESTS_WORKFLOW",
            ],
            "settings_files": ["evidence/registry_settings.py", "evidence/console_settings.py"],
            "paths": [
                "dashboard.py",
                "registry/dashboard_satellites.csv",
                "evidence/registry_settings.py",
                "evidence/console_settings.py",
            ],
            "limits": [
                "If tests on main fail, this stage shows a failed state.",
                "History orbit-data refresh workflow can be turned off independently.",
            ],
        },
    },
}
