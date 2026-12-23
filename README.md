# SF Beach Water — Surfrider SF Blue Water Task Force

A Python web app for San Francisco beach conditions, discharge-linked water
quality forecasts, public monitoring records, and email alerts. Built for the
Surfrider Foundation San Francisco chapter's Blue Water Task Force (BWTF).

Start with [Installation](#installation) and [Quick Start](#quick-start).
[Working in this repository](#working-in-this-repository) covers branches and
reviews. This README and `.env.example` are sufficient for initial local setup;
the linked research and operations documents are optional background.

This is a community-science tool, not an official beach advisory. Forecast risk
scores are model outputs, not bacteria measurements or calibrated probabilities
of contamination. Follow official notices and posted signs.

## What the app does

| Area | Routes | Purpose |
|---|---|---|
| Today | `/`, `/today` | Current city beach status, sample dates, Surfrider results, map layers, and recent history. |
| Forecast | `/forecast` | Water Quality Forecast, SewerCast, and Model Check: modeled effects of combined sewer discharges, including lingering effects. |
| Data | `/data` | Entry point to samples, graphs, source comparison, site analysis, postings, and discharge records. |
| Samples and comparison | `/samples`, `/graphs`, `/compare`, `/analysis` | City and volunteer results, sampling history, and comparisons between sources. |
| City records | `/postings`, `/discharges`, `/cso-history` | Published advisories, reported discharges, and recorded station-status changes. |
| Learn and About | `/learn`, `/learn/collect`, `/about` | Methods, collection guidance, sources, and project context. |
| Subscriber pages | `/signup`, `/manage`, `/unsubscribe` | Sign up for alerts and manage preferences; management links use subscriber tokens. |
| Admin | `/alerts` | Protected email history and coordinator tools. Alert controls have an additional passphrase. |

Recent work includes the city-email viewer, sample-date and source-comparison
improvements, and an Admin rainfall explorer with live AQPI data. Feature-specific
notes are linked under [Documentation](#documentation); the route registrations
in `app/wsgi.py` and each feature's route map are the source of truth.

## Installation

Use **Python 3.12**, as specified in `.python-version`. There is no npm install or
JavaScript build step. From your cloned repository, on macOS or Linux:

```bash
cd BWTF_SF
python3.12 -m venv venv
source venv/bin/activate
python -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` installs the app dependencies plus `pytest`. For a
runtime-only installation, use `requirements.txt`. The forecast dependencies are
included; trained models and training inputs are committed, so starting the app
requires no retraining. Keep the scikit-learn version pinned as specified in
`requirements.txt` for compatibility with those models.

Research collectors have extra dependencies documented with their scripts.
For example, gridded rainfall research uses
`features/forecast/requirements-rain.txt`, and the PDF collectors need
`pdfplumber`. Neither is required for the normal dashboard.

## Quick Start

Copy the template once; do not overwrite an existing personal `.env`:

```bash
cp .env.example .env
python -m app.wsgi
```

Open [http://localhost:8080](http://localhost:8080). Stop the server with Ctrl+C.
The first forecast request may take longer while it loads models and fetches
public data. Internet access is needed for current upstream data.

[`.env.example`](.env.example) has three sections:

1. Ordinary settings: local port, site URL, and forecast options.
2. Optional credentials: development database access and local Admin passphrases.
3. Optional alerts and email: disabled or unconfigured for ordinary development.

Start with credentials blank. Today and Forecast work without Supabase access;
local JSON stores are used where supported, and forecasts compute in memory.
Database-backed history and Admin features can be empty or unavailable. **With
no production database credentials, the local app cannot directly write to the
production database.**

The app reads `.env` itself; no separate dotenv package is required. Existing
shell variables take precedence, even over blank entries in `.env`. Make sure
`SUPABASE_URL` and `SUPABASE_SERVICE_KEY` are not already exported from another
project. `.env` is gitignored; share `.env.example`, never populated credentials.

`PORT` is a numeric local HTTP port. Keep `8080` unless it is occupied; then set,
for example, `PORT=8081` and `SITE_URL=http://localhost:8081`. Leave `VERCEL` and
`VERCEL_ENV` unset locally.

To work on protected pages, choose local values for
`ADMIN_DASHBOARD_PASSPHRASE` and `ADMIN_ALERT_CONTROLS_PASSPHRASE`; use distinct
values. Blank passphrases reject new logins. `FLASK_SECRET_KEY` is optional
locally: without it, restarting the app generates a new session-signing key.

## Project structure

For a visual overview, see [How it's built — systems diagram](https://bwtf-sf.vercel.app/about#built)
on the live site. It shows how the data sources, web app, database, and alerts
fit together. The same section is available at `/about#built` in the local app.

```text
app/
  wsgi.py            Flask entry point, route registration, Admin access gates
  landing.py         Today board builder and shared navigation model
  templates/         Shared frame and page templates
  static/            CSS, JavaScript, images, and brand assets
features/
  today/             Home page and map layers
  forecast/          Forecast routes, models, research, and committed data
  comparison/        Samples, graphs, and source comparison
  alerts/            Admin tools, subscriptions, delivery, and legacy watcher
  sfpuc_updates/     Inbound city emails, presentation, and visibility
  signup/            Public subscription form
  manage/            Subscriber preference updates
  unsubscribe/       Subscriber opt-out
  ...                Data index, records, analysis, Learn, and About pages
shared/              Data clients, stations, zones, standards, and common logic
db/                  SQL migrations and operational scripts
data/                Local runtime JSON state (gitignored)
tests/               Test scripts, fixtures, and forecast regression checks
scripts/             Test runner and focused development/data utilities
docs/                Product decisions, investigations, and review notes
reports/             Static reports served by the app
run_*.py             Legacy monitoring and report command-line entry points
```

## Working in this repository

Use a separate branch for each change:

- `design/<short-description>` for layout, copy, styling, and user-facing flows.
- `performance/<short-description>` for measured improvements to speed, caching,
  query efficiency, or resource use. Include before/after evidence.
- Other focused work can use an appropriate prefix, such as `codex/` for
  agent-assisted maintenance.

**Branch names affect deployment as well as organization.** The checked-in
`vercel.json` enables automatic Git deployments for `main` and `design/**`;
other branches, including `performance/**` and `codex/**`, are disabled by that
configuration. Its ignore command skips changes limited to Markdown, docs,
TODO, and tests. Do not assume every push is deployment-free: obtain explicit
approval before pushing a change that will trigger a deployment. Preview
credentials are separate configuration; a preview URL does not itself guarantee
an isolated database.

Open a PR for review. Merging and deploying each require the repo owner's
explicit approval; a request to implement, test, push a branch, or open a PR is
not approval to merge or deploy. Never bypass branch protections, repository
rules, required reviews, required checks, or merge blockers, including through
an account's implicit admin privileges. Verify required checks and reviews
before an approved merge. Leave blocked PRs open and report the blocker.

### Tests

Run the repository's test runner before pushing:

```bash
bash scripts/check.sh
# Or a focused subset while developing:
bash scripts/check.sh tests/test_today.py tests/test_admin_passphrase.py
```

The runner executes each `tests/test_*.py` in its own process. Some files use
pytest and others have their own runners, so use this command for the complete
suite. It finds `venv/bin/python`, or the main checkout's venv when used from a
worktree. Set `PYTHON=/absolute/path/to/python` to override that choice.

The runner blanks `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` to keep tests off a
configured database. Scripts under `db/scripts/` are **not** this test suite;
some intentionally use a real database. No GitHub Actions workflow is checked
in; local checks do not replace any required checks or reviews on the PR.

Fresh-install verification on 2026-11-29 confirmed Python 3.12 installation,
`pip check`, and browser rendering of Today and Forecast without credentials.
After adding pytest and rerunning the affected files, 82 test files passed and
5 remained failing: `test_city_email_preview.py` (401/404 expectation),
`test_stages_build.py` and `test_stages_s1.py` (artifact/source freshness),
`test_stages_entries.py` and `test_stages_s2.py` (exact numerical comparisons).
This is a recorded baseline, not permission to ignore failures or bypass checks.

Forecast regression tests protect the served model and its artifacts. Follow
[STAGES_PROTOCOL.md](features/forecast/STAGES_PROTOCOL.md) for model changes;
do not regenerate artifacts or golden fixtures merely to turn a test green.

### Local development and database access

For initial UI work, leave database and delivery credentials blank. For
integration work, use a separate development database and test delivery accounts.
A Git branch does not isolate a database. The configured service key gives the
server write access; there is **no global read-only development mode**.

| If you configure a database and… | Possible writes or side effects |
|---|---|
| Submit signup, manage, or unsubscribe forms | Adds or updates subscribers. |
| Use Admin simulations or email visibility controls | Changes simulation or review state. |
| Enable forecast persistence with `FORECAST_CACHE_WRITE=1` or `VERCEL_ENV=production` | Enables forecast cache/history persistence paths. |
| Enable the Python alert watcher | Writes watcher state and alert/delivery logs, even in `observe` mode. |
| Use manual send actions or enable watcher send mode | Can send real messages when delivery credentials are configured. |
| Run database setup/import scripts or migrations | Can change data, configuration, and scheduled jobs. |

`ALERT_WATCHER_INTERVAL=off` stops only the local background watcher.
`ALERT_WATCHER_MODE=observe` suppresses its sends, **not its database writes**.
Neither setting stops jobs already running inside a Supabase project. Do not
copy production sender configuration or enable scheduled senders as part of
getting started. Use local URLs for testing; public forms on the production
website still operate on production regardless of your local `.env`.

## Data and model sources

The app combines sources with different publication schedules. The time we
fetch a result is not necessarily the time it was sampled or first published.

| Source | Used for | Code or documentation |
|---|---|---|
| SFPUC getBeaches | Today uses the watcher's complete 20-station check with a direct SFPUC fallback | [Status freshness and reloads](docs/OVERVIEW.md#today-beach-statuses), `features/today/feed.py`, `shared/sfpuc_api.py` |
| DataSF and SFPUC getCSV | Published city samples and earlier result observations | `shared/datasf.py`, `shared/sfpuc_live.py`, [source comparison notes](docs/source-comparison-getcsv.md) |
| Surfrider BWTF | Volunteer lab results and comparisons | `features/comparison/` |
| NOAA gauges, NWS, Open-Meteo | Rain observations and forecast inputs | `features/forecast/live_dashboard.py`, `shared/weather_tides.py` |
| AQPI | Admin rainfall-source exploration | `shared/aqpi.py`, [rain investigation](docs/aqpi-sfpuc-rain-api-investigation.md) |
| SFPUC/CIWQS records | Historical discharges and forecast training labels | `features/forecast/data/`, `shared/outfalls.py` |
| Captured SFPUC emails | City bulletin viewer and Admin email history | `features/sfpuc_updates/` |

Use `shared/stations.py`, `shared/zones.py`, and `shared/standards.py` for station
identifiers, display groupings, and implemented bacteria thresholds. Avoid
copying a second station or threshold table into UI code or documentation.

## Documentation

The documents below have different purposes; a dated plan or verification report
is evidence about that work, not a guarantee of the current deployment. None is
an additional step in initial onboarding.

| Document | How to use it |
|---|---|
| [Repo overview](docs/OVERVIEW.md) | Historical architecture and source inventory, partially updated; use this README for current navigation and setup. |
| [Today performance baseline](docs/performance/2026-12-22-pr66/README.md) | Compare station statuses, warm and cold response times, and invocation counts before and after PR #66. |
| [Deployment notes](DEPLOY.md) | Operations and migration history, including superseded instructions. Verify live state before any approved operation; do not replay as onboarding. |
| [Forecast README](features/forecast/README.md) | Current startup pointer plus early research and reports; not a complete specification of the served model. |
| [Stage protocol](features/forecast/STAGES_PROTOCOL.md) | Frozen scoring contract. Its older date is intentional; do not edit it as documentation cleanup. |
| [Source comparison](docs/source-comparison-getcsv.md), [sample-aging plan](docs/sample-aging-getcsv-plan.md) | Design rationale and validation records for result timing; plans can include unfinished work. |
| [City-email viewer review](docs/review/city-email-viewer/mobile-validation.md) | Dated browser-test evidence; later email cleanup has separate validation limits. |
| [Email capture notes](docs/sfpuc-email-capture.md) | Email behavior and recorded cleanup rollout; deployment identifiers and validation statements refer to that rollout. |
| [Rainfall investigation](docs/aqpi-sfpuc-rain-api-investigation.md) | AQPI investigation and recorded viewer checks, not a production setup checklist. |
| [TODO.md](TODO.md) | Backlog and historical decisions; verify an item's status before starting work. |

## Optional alerts, email, and operations

The deployment notes identify Vercel as the current web host. `app/wsgi.py`
exports the Flask application; `vercel.json` holds repository deployment rules.
`Procfile` remains available for a conventional gunicorn host. `/api/build`
reports build metadata and the environment for the running app.

Automatic subscriber email alerts run in Supabase/Postgres through scheduled
jobs, with Brevo delivery. They are not driven by a new developer's web server
or a laptop cron job. The Python watcher is an opt-in fallback; Vercel disables
that thread. Admin manual sends are a separate path.

The bottom of `.env.example` contains optional inbound-email, Brevo, and legacy
SMTP/CLI settings. Do not configure these for ordinary page work. Legacy
notification integrations remain in `features/alerts/notifiers.py`; they are
not part of the initial setup. Review [DEPLOY.md](DEPLOY.md) and the relevant
migration before deliberately changing production alert behavior.

Legacy command-line reporting is still available:

```bash
python run_alerts.py --dry-run
python run_alerts.py --dry-run --weather
python run_geometric_mean_report.py
```

Use `--help` on these scripts for options. Do not add cron or launchd jobs as an
onboarding step; that would create another independent monitoring process.

## License

MIT License — use and modify for water quality monitoring purposes.
