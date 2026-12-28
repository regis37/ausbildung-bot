# ausbildung-bot

Command-line tool that **finds, scores and ranks German apprenticeship (Ausbildung) offers** for several candidates across several fields (nursing, metalworking, …), and **sends the applications automatically** every day from each candidate's mailbox.

It is built for candidates who still live abroad (e.g. Cameroon). The score favours employers that are most likely to accept an international application: accommodation offered, visa support, foreign applicants welcome, e-mail contact, and a start date late enough to obtain a visa.

> New here? Install and contribute: [CONTRIBUTING.md](CONTRIBUTING.md). Tests and deploys on GitHub Actions: [GITHUB-ACTIONS.md](GITHUB-ACTIONS.md).

> Status: search, scoring, Excel report, CV, application PDF, e-mail drafts and **fully automatic applications** (`auto`) are working.

---

## Quick guide

All commands are run in the project folder with the virtual environment active (`.venv\Scripts\activate`).

### Web app (local, read-only)

1. Once: `python -m ausbildung_bot migrate` (SQLite database), then `python -m ausbildung_bot create-admin --email you@example.org --name "Your name"` (asks for a password, at least 10 characters).
2. `python -m ausbildung_bot web`, then open <http://127.0.0.1:8000>.

Team members create their own account on the sign-up page; it stays blocked until an administrator approves it on the **Admin** page (a badge in the menu shows how many are waiting). An administrator sees every candidate; a member only sees the candidates assigned to them on the Admin page, unless they were given "sees all". Every account action is listed at the bottom of the Admin page. The app only shows data for now: candidates, applications sent, replies, the last log lines. Only reachable from this computer until step 3 (server with HTTPS).

### Server (Oracle Cloud VM)

The app runs on `candidatures.registsafack.duckdns.org` (the old `candidatures.regisafack.duckdns.org` redirects to it) (Ubuntu 22.04, 1 GB RAM): code in `/opt/ausbildung-bot`, Python in `/opt/ausbildung-venv`, data in `/srv/ausbildung-bot` (owned by the `ausbildung` service account), Caddy in front for HTTPS. How and why it was set up: `docs/etape-3-deploiement.pdf` (not versioned, generated locally).

| I want to… | Do this |
|---|---|
| Deploy the committed code | Push or merge to `main`: GitHub Actions runs the tests, then deploys (`.github/workflows/deploy.yml`, server account `deploy`). By hand: Actions tab > Deploy > Run workflow |
| Deploy without GitHub Actions (emergency) | `powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1` (Regis's own key) |
| Set up the `deploy` account (once) | `sudo bash /opt/ausbildung-bot/deploy/setup-deploy-user.sh`, then add the key line in `/var/lib/ausbildung-deploy/.ssh/authorized_keys` |
| Prepare a new server (updates, swap, venv, Caddy, firewall) | `ssh … 'bash -s' < deploy/server-setup.sh`, then open TCP 80 and 443 in the Oracle Security List |
| See the web app status / logs | `systemctl status ausbildung-web`, `journalctl -u ausbildung-web -n 50` |
| See the next runs | `systemctl list-timers 'ausbildung-*'` |
| Read the bot log | `sudo tail -f /srv/ausbildung-bot/data/auto.log` |
| Go back to the previous version | Actions tab > Deploy > Run workflow > `rollback` (or on the server: `sudo ausbildung-deploy rollback`) |

The automatic runs (`ausbildung-auto.timer`) run on the server since 2026-11-17; the PC stays paused (never `resume` it, or both would send).

On the server, `ausbildung-bot <command>` runs any command of the Usage table as the service account (e.g. `ausbildung-bot check-mail`, `ausbildung-bot pause`).

### Managing candidates in the app

On a candidate page: **edit** the profile, set and **test** the mailbox app password (stored encrypted, never shown again; the key is `/etc/ausbildung-bot/master.key`, outside the data folder and its backups), upload the **documents** (PDF, 10 MB max; renamed to `01_Lebenslauf.pdf`, `02a_…`/`02b_…` for a translation, in the attachment order), the CV **photo**, edit the **letter template** with a preview on real offers, and turn **automatic sending** on (only once mailbox, password, documents and template are ready). New candidates start with sending off. Admins can delete a candidate and all its data.

Replies: every reply found in a candidate's inbox is classified (invitation, rejection, acknowledgement, out of office, other) from its subject, its text without the quoted application, and the auto-reply headers. Real replies are forwarded once, with the original e-mail attached, to the candidate's **forward address**, and notified to `ALERT_TO`; out-of-office messages are only logged. Each application has an **outcome** (interview, rejected, offer, accepted, withdrawn), suggested from the replies and changeable on the candidate page; a choice made by hand is never overwritten.

### Automatic sending: on and off

| I want to… | Do this |
|---|---|
| **Stop** all sending (all candidates) | `python -m ausbildung_bot pause` |
| **Restart** sending | `python -m ausbildung_bot resume` |
| Stop or start **one** candidate | In `candidates/<id>.yaml`: `auto_apply: false` / `auto_apply: true` |
| See what was sent | `python -m ausbildung_bot sent` (also in `output/sent/<id>.xlsx`, oldest first, with replies in green) |
| See what happened | `data/auto.log` |
| Remove the scheduled task | `Unregister-ScheduledTask -TaskName "ausbildung-bot auto"` (PowerShell) |
| Test that the computer wakes up | `powershell -ExecutionPolicy Bypass -File scripts\wake-test.ps1`, close the lid, open it 10 minutes later and read the last line of `data/auto.log` |
| Install it again | `powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1` (accept the administrator prompt) |

How it runs: the task runs **4 times a day, at 08:30, 11:30, 15:30 and 20:00**, without any window. It **wakes the computer from sleep** for each run, even with the lid closed and on battery, then lets it go back to sleep. Applications are spread over the day: at most 4 per candidate and run, with a random pause of 1 to 3 minutes between two e-mails of the same mailbox, up to 10 per candidate and day. Each run also checks for replies. A computer that is shut down (Start > Shut down) cannot be woken: close the lid or use Start > Sleep instead, and **leave it plugged in at night** (a computer in sleep slowly uses its battery, and an empty battery cannot wake up). Each run sends what is still missing for the day, so a run that fails (computer off, no internet) is simply done by the next one. If the computer is off at a planned time, that run starts as soon as it is switched on. If nothing could be sent that day, the next day starts again with 10 per candidate (missed days are not caught up). New offers are searched once a day, at the first run.

E-mails to `ALERT_TO` (in `.env`):

- **Reply**: at the next run (at most a few hours later) after a candidate receives an e-mail from an employer they applied to (same address or company domain), or with a subject like *Bewerbung*, *Einladung zum Vorstellungsgespräch*, *Absage*. The candidate's mailbox is only read: nothing is marked as read.
- **Problem**: at the 20:00 run (from 18:00) when the day's applications could not all be sent because of an error, or when nothing has been sent for 3 days. At most one per candidate per day.

### Adding a candidate

1. Create the profile: `python -m ausbildung_bot add-candidate` (name, domain, German level, mailbox provider and address). It creates `candidates/<id>.yaml` and `documents/<id>/`.
2. Mailbox password: in the candidate's Gmail / Yahoo / … account, turn on 2-step verification and create an **app password**. Add it to `.env`: `MAIL_PASSWORD_<ID>=…` (id in upper case, `-` replaced by `_`, e.g. `MAIL_PASSWORD_MUSTER_ANNA`). Check it with `python -m ausbildung_bot check-mail --candidate <id>`.
3. Documents: put the PDFs in `documents/<id>/`. Only files whose name starts with a number are attached, in that order: `01_Lebenslauf.pdf`, `02a_Abiturzeugnis.pdf`, `02b_Abiturzeugnis_Uebersetzung.pdf`, `03_…`. The CV can be generated from the `cv` section of the profile: `python -m ausbildung_bot cv --candidate <id>`.
4. Letter template: copy `templates/example.yaml` to `templates/<id>.yaml` and write the candidate's paragraphs (only true facts). See [Letter templates](#letter-templates).
5. Test without sending: `python -m ausbildung_bot search --candidate <id>`, then `python -m ausbildung_bot auto --dry-run --candidate <id>` and read the `letters/<id>/*/letter.txt` files.
6. Turn it on: add `auto_apply: true` to `candidates/<id>.yaml`. The scheduled task picks the candidate up at its next run.

Occupations searched today: **nursing** – Pflegefachfrau, Operationstechnische/Anästhesietechnische Assistentin (OTA/ATA), Heilerziehungspflegerin; **metal** – Metallbauer, Konstruktionsmechaniker, Anlagenmechaniker (SHK or industrial), Industriemechaniker, Behälter- und Apparatebauer, Fachkraft für Metalltechnik, Mechatroniker für Kältetechnik. Offers come from the whole of Germany, not only large cities. A new occupation needs a line in `config/occupations.yaml` and in the `occupations` of each candidate's template (else its offers are skipped).

A candidate can be in the same domain as others or in a new one. A new domain (e.g. electrician) must first be added to `config/occupations.yaml` (search words and official occupation labels, see [Domains and occupations](#domains-and-occupations)); domain-specific scoring keywords in `config/scoring.yaml` are optional. Candidates never apply to the same employer: the first one to apply keeps it.

---

## Table of contents

1. [How it works](#how-it-works)
2. [Installation](#installation)
3. [Usage](#usage)
4. [Adding a candidate](#adding-a-candidate)
5. [Domains and occupations](#domains-and-occupations)
6. [Naming conventions](#naming-conventions)
7. [Project structure](#project-structure)
8. [Candidate profile reference](#candidate-profile-reference)
9. [Scoring](#scoring)
10. [Excel report](#excel-report)
11. [Bundesagentur für Arbeit API](#bundesagentur-für-arbeit-api)
12. [Extending the project](#extending-the-project)
13. [Applications and e-mail drafts](#applications-and-e-mail-drafts)
14. [Automatic applications](#automatic-applications)
15. [Personal data](#personal-data)
16. [Troubleshooting](#troubleshooting)
17. [Code conventions](#code-conventions)
18. [Roadmap](#roadmap)

---

## How it works

```mermaid
flowchart LR
    A[candidates/*.yaml] --> B[BA search API<br/>v6 /jobs]
    B --> C[Title filter +<br/>excluded keywords]
    C --> D[Offer details<br/>v4 /jobdetails]
    D --> E[Score 0–100<br/>config/scoring.yaml]
    E --> F[Deduplicate +<br/>sort]
    F --> G[output/YYYY-MM-DD_offers.xlsx]
    E --> H[data/history.json]
```

For every active candidate:

1. **Search** – every occupation listed in the profile is searched on the Bundesagentur für Arbeit job board (apprenticeships only, no temp agencies, no private recruiters).
2. **Pre-filter** – the API returns every offer that mentions the search word, including unrelated jobs. Each offer carries an official occupation label from the Bundesagentur (e.g. `Metallbauer/in - Konstruktionstechnik`). Offers whose label does not belong to the candidate's domain, or that contain an excluded keyword, are dropped automatically *before* their details are downloaded.
3. **Details** – the full description is fetched (needed for e-mail addresses and keywords).
4. **Score** – each offer gets a 0–100 score based on `config/scoring.yaml`.
5. **Report** – the best offers are written to an Excel file, one sheet per candidate.
6. **History** – every processed offer is stored so it is not proposed twice (`data/history.json`, or the SQLite database `data/bot.db` once `migrate` was run).

---

## Installation

Requirements: **Python 3.10+** and **Git**.

```powershell
git clone https://github.com/regis37/ausbildung-bot.git
cd ausbildung-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On Linux/macOS use `source .venv/bin/activate` instead of `.venv\Scripts\activate`.

> The virtual environment is created **once**. Afterwards, only activate it.

---

## Usage

| Command | Effect |
|---|---|
| `python -m ausbildung_bot add-candidate` | Interactive wizard: creates a candidate profile and documents folder |
| `python -m ausbildung_bot search` | Searches **new** offers for all active candidates and writes the report |
| `python -m ausbildung_bot search --candidate muster-anna` | Single candidate (value = `id` of the profile) |
| `python -m ausbildung_bot search --days 60` | Offers published within the last 60 days (default: `published_within_days`) |
| `python -m ausbildung_bot search --all` | Re-scores **all** offers, including ones already seen (use after changing the scoring rules) |
| `python -m ausbildung_bot search --no-details` | Skips description download (fast, but less accurate and no e-mail addresses) |
| `python -m ausbildung_bot prepare-letters` | Exports every offer marked `x` in the latest report to `letters/<candidate>/<reference>/offer.md` (full description, address, contact) |
| `python -m ausbildung_bot auto` | Searches new offers, then writes and **sends** up to 4 applications per run and 10 per day for every candidate with `auto_apply: true` (see [Automatic applications](#automatic-applications)) |
| `python -m ausbildung_bot auto --dry-run` | Same, but sends nothing: writes `letter.txt` and `draft.eml` to check the result (also for candidates without `auto_apply`) |
| `python -m ausbildung_bot pause` | Stops all automatic sending; the daily task still starts but does nothing |
| `python -m ausbildung_bot resume` | Restarts automatic sending after `pause` |
| `python -m ausbildung_bot migrate` | **Once**: imports the history, the application states and the run state from the files into the SQLite database `data/bot.db`. From then on the bot uses the database; `history.json` and the `status.json` files are no longer read |
| `python -m ausbildung_bot set-status --candidate <id> --refnr <ref> state=sent` | Changes the state of one application (any `key=value`), e.g. to mark a draft as sent by hand |
| `python -m ausbildung_bot create-admin --email <e-mail> --name <name>` | Creates an administrator account for the web app (asks for the password) |
| `python -m ausbildung_bot web` | Starts the web app on <http://127.0.0.1:8000> (`--host`, `--port`) |
| `python -m ausbildung_bot classify-replies [--fetch]` | Classifies the replies received before reply types existed and suggests the outcomes; `--fetch` reads them again in the mailboxes (read-only) to classify them by their text. Safe to run again |
| `python -m ausbildung_bot import-mail-passwords` | Encrypts the `MAIL_PASSWORD_…` values of `.env` into the database (then remove them from `.env`) |
| `python -m ausbildung_bot backup` | Copies `data/bot.db` to `backups/bot-YYYY-MM-DD.db` (consistent even while the bot runs), keeps the last 14 |
| `python -m ausbildung_bot check-mail` | Tests the SMTP login of every candidate mailbox; sends nothing |
| `python -m ausbildung_bot portal-next --worker p1` | Reserves the next offer to apply to on an employer's portal, writes its letter and lists the files to upload. Several sessions can run it at the same time: each gets another employer |
| `python -m ausbildung_bot portal-done` / `portal-wait` / `portal-skip` | Closes the reserved offer: sent, form waiting for a person (CAPTCHA), or ruled out for good |
| `python -m ausbildung_bot portal-hold --worker p1` | Right before a form is sent: checks that the offer is still reserved for this session |
| `python -m ausbildung_bot portal-claims` | Shows who is applying where |
| `python -m ausbildung_bot sent` | Lists the applications sent per candidate, oldest first, and writes `output/sent/<id>.xlsx` |
| `python -m ausbildung_bot check-replies` | Looks for employer replies in the candidate mailboxes and notifies `ALERT_TO` |
| `python -m ausbildung_bot cv` | Generates `documents/<id>/01_Lebenslauf.pdf` from the `cv` section of each profile (photo: `documents/<id>/photo.jpg`) |
| `python -m ausbildung_bot drafts` | For every `letters/.../letter.txt`: builds one application PDF (cover letter + numbered documents) and creates an e-mail draft in the candidate's mailbox, or a `draft.eml` file if no password is configured |
| `python -m ausbildung_bot probe` | API diagnostics: tests endpoints and saves raw responses to `output/` |
| `python -m pytest -q` | Runs the test suite |

With automatic sending on (see [Quick guide](#quick-guide)), there is nothing to run by hand. The manual workflow (`search`, mark offers with `x` in the report, `prepare-letters`, `drafts`) is still available, see [Applications and e-mail drafts](#applications-and-e-mail-drafts).

The first run can take 10–15 minutes (hundreds of descriptions to download). Later runs only process new offers.

**Ctrl+C** stops any command at any time:
- during `search`, progress is saved and a partial report is written;
- during `add-candidate`, nothing is written (files are only created at the very end).

---

## Adding a candidate

```powershell
python -m ausbildung_bot add-candidate
```

Fields with a fixed set of valid values are shown as **numbered lists**. Answer with one number, several numbers separated by commas (`2,13`), the exact value, or `all`. Values outside the list are rejected.

| Prompt | Input type | Options |
|---|---|---|
| First name(s), last name(s) | free text | – |
| Domain | one number | domains in `config/occupations.yaml` |
| German level | one number (default B2) | A1–C2 |
| Earliest possible start | date `YYYY-MM-DD` or empty | – |
| Mailbox provider | one number | gmail, yahoo, outlook, gmx, web.de, other |
| Mailbox address | free text (validated) | – |
| Preferred / excluded federal states | several numbers or empty | the 16 German federal states |
| Excluded keywords | free text, comma-separated | – |

The occupations to search are **not asked**: they come from the chosen domain (see [Domains and occupations](#domains-and-occupations)).

The wizard then:

- creates `candidates/<id>.yaml`,
- creates `documents/<id>/` for the application documents,
- prints the command to run the first search.

An existing profile is never overwritten unless `--force` is given. The profile can be edited by hand afterwards.

---

## Domains and occupations

`config/occupations.yaml` defines, for each domain, which occupations are searched and which official labels are kept. It is maintained by the developer, not by the end user.

```yaml
domains:
  metal:
    label: Metalworking
    occupations:
      - search: Metallbauer
        match: "Metallbauer/in"
      - search: Industriemechaniker
        match: "Industriemechaniker/in"
```

| Key | Meaning |
|---|---|
| `domains.<key>` | Domain key used in candidate profiles and in `scoring.yaml` → `domains:` |
| `label` | Display name in the wizard |
| `occupations[].search` | Word sent to the search API (`was` parameter) |
| `occupations[].match` | Regex matched against the official occupation label of each offer. Offers matching no `match` of the domain are dropped |

Example: searching `Metallbauer` returns ~1,900 offers, labelled `Metallbauer/in - Konstruktionstechnik`, `Metallbauer/in - Nutzfahrzeugbau`, but also a few `Lokführer/in` or `Bachelor of Engineering`. The `match` pattern `Metallbauer/in` keeps the first two and drops the others.

If an offer has no official label, its title is used instead.

A profile may still override the domain search words with its own `searches` list (see [Candidate profile reference](#candidate-profile-reference)).

---

## Naming conventions

| Item | Rule | Example |
|---|---|---|
| Candidate `id` | `<last-name>-<first-name>`, lowercase, accents removed, spaces and special characters replaced by `-` | `Anna Lena Muster` → `muster-anna-lena` |
| Profile file | `candidates/<id>.yaml` | `candidates/muster-anna-lena.yaml` |
| Documents folder | `documents/<id>/` | `documents/muster-anna-lena/` |
| Domain key | short English word, lowercase | `nursing`, `metal`, `gastronomy` |
| Report | `output/<date>_offers.xlsx` | `output/2026-10-14_offers.xlsx` |

The `id` is the key that links everything: profile, documents, history and `--candidate`. **Do not change an `id` once offers have been processed**, otherwise the history no longer matches. Profiles created by hand may use a shorter `id` (e.g. `muster-anna`) as long as the file name and documents folder use the same value.

---

## Project structure

The web app is being built step by step: see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/PROGRESS.md](docs/PROGRESS.md).

```
ausbildung-bot/
├── ausbildung_bot/          Source package
│   ├── __main__.py          CLI entry point: every command of the Usage table
│   ├── prompts.py           Interactive prompts of the CLI: numbered single/multiple choice, dates, lists
│   ├── config.py            Loads candidate profiles and scoring rules, project paths
│   ├── core/                Rules only: no network, no database
│   │   ├── jobs.py          An offer of the job board
│   │   ├── scoring.py       Offer scoring and e-mail extraction
│   │   ├── templates.py     Cover letters from a per-candidate template, salutation detection
│   │   ├── letter_checks.py Checks every letter must pass before it is sent
│   │   └── reply_kinds.py   Sorts the employers' replies
│   ├── integrations/        The outside world
│   │   ├── jobboard.py      Job board API client (search, details, diagnostics)
│   │   ├── mail.py          E-mail message, .env passwords, IMAP draft upload, SMTP sending
│   │   ├── pdf.py           Renders cover letters and CVs, merges PDFs
│   │   └── writer.py        Optional letter generation with the Claude API
│   ├── storage/             All state behind one interface (storage.current()): candidates, history, application status, pause, alerts, seen replies
│   │   ├── history.py       Already-seen offers
│   │   ├── files.py         FileStorage: the files below (history.json, status.json, …)
│   │   ├── sqlite.py        SqliteStorage: data/bot.db, used as soon as it exists
│   │   └── migrate.py       One-time import of the files into the database (`migrate` command)
│   ├── services/            What the app can do, for the web app, the worker and the CLI
│   │   ├── candidates.py    Candidate creation: id generation, validation, file creation
│   │   ├── letters.py       Reads offers marked "x" in the report and exports them for letter writing
│   │   ├── applications.py  Builds the application PDF and the e-mail draft per letter
│   │   ├── offer_choice.py  What a candidate may still send today, and which offers come next
│   │   ├── sending.py       Writes, checks and sends one application (job board or priority list)
│   │   ├── portal.py        Applications on employer portals (`portal-…` commands)
│   │   ├── replies.py       Reply detection in the candidate inboxes, drafts found in the Sent folder
│   │   ├── sent.py          Per-candidate list of sent applications (output/sent/<id>.xlsx)
│   │   ├── report.py        Excel report generation
│   │   ├── users.py         Accounts (scrypt password hashes), sessions, approval, "sees all"
│   │   ├── access.py        Who manages which candidate, can_access() checked on every request
│   │   ├── audit.py         Log of account and permission changes
│   │   └── …                Profiles, documents, letter templates, priority list, portal reservations, settings, passwords
│   ├── worker/
│   │   ├── auto.py          One automatic run: priority letters first, then the best offers
│   │   ├── reply_check.py   Reads the replies, forwards and notifies each of them once
│   │   ├── alerts.py        E-mails that warn when a candidate's sending does not work
│   │   ├── run_settings.py  Settings of a run: defaults, automation.yaml, Settings page
│   │   ├── run_log.py       The bot's log (data/auto.log)
│   │   └── runtime.py       One run at a time, keep the computer awake, wait for the internet
│   └── web/                 FastAPI app: login, sign-up, admin page, dashboard, candidate page (Jinja2 templates in web/templates/)
├── candidates/              Candidate profiles (YAML) — NOT versioned except example.yaml
│   └── example.yaml         Template
├── templates/               Cover letter template per candidate (YAML) — NOT versioned except example.yaml
├── deploy/                  Server: server-setup.sh, install.sh, Caddyfile, systemd/ (web, auto + timer, backup + timer)
├── scripts/
│   ├── deploy.ps1           Ships the committed code to the server and runs deploy/install.sh
│   ├── install-task.ps1     Installs the scheduled task (4 runs a day, wakes the computer)
│   └── wake-test.ps1        Checks that the computer wakes up from sleep
├── config/
│   ├── automation.yaml      Settings of the automatic applications
│   ├── occupations.yaml     Domains: search words and occupation filters
│   └── scoring.yaml         Scoring rules: points, keywords, regions, thresholds
├── tests/
│   ├── test_scoring.py      Scoring and API parsing tests
│   ├── test_candidates.py   Candidate creation tests
│   ├── test_prompts.py      Choice parsing tests
│   ├── test_letters.py      Report reading and offer export tests
│   ├── test_applications.py Application PDF, e-mail body and draft tests
│   ├── test_mail.py         IMAP draft replacement tests
│   ├── test_auto.py         Offer choice, quota, templates and sending tests
│   ├── test_downloads.py    Offer details download errors and refused addresses
│   ├── test_monitoring.py   Pause, alerts, replies and sent list tests
│   ├── test_storage.py      Storage interface (every test runs on a temporary storage, see conftest.py)
│   ├── test_web.py          Accounts, approval, permissions, CSRF, rate limiting, pages
│   ├── test_layers.py       Which layer of the package may import which
│   └── test_runtime.py      One run at a time
├── documents/               CVs and certificates per candidate — NOT versioned
├── letters/                 Per offer: offer.md (exported) and letter.txt (cover letter) — NOT versioned
├── data/                    Generated — history, auto.log, replies, pause file — NOT versioned
├── output/                  Generated — reports, sent lists (output/sent/), probe output — NOT versioned
├── requirements.txt
└── .gitignore
```

### Modules

**`integrations/jobboard.py`**
- `Job` – normalised offer (reference, title, employer, city, region, dates, description).
- `JobSearchClient.search()` – paginated search (100 offers per page, up to `max_pages_per_search` pages per query).
- `JobSearchClient.fetch_description()` – full description plus required school degree.
- `JobSearchClient.probe()` – diagnostics when the API changes.
- `_job_from_search_item()` – converts an API item into a `Job`; supports both the old (v4) and current (v6) formats.
- Endpoints are tried in the order of `SEARCH_PATHS` / `DETAIL_PATHS`; the first one that answers is kept.

**`services/candidates.py`**
- `make_candidate_id()` – builds the `id` from the names.
- `validate()` – checks names, domain, language level, e-mail format.
- `FEDERAL_STATES`, `LANGUAGE_LEVELS`, `MAIL_PROVIDERS` – valid values for the wizard.
- `create_candidate()` – writes the YAML profile and creates the documents folder.

**`prompts.py`**
- `choose()` / `choose_many()` – numbered lists, single or comma-separated multiple choice, input validated against the list.
- `ask()`, `ask_date()`, `ask_list()` – free text, date and list input.

**`config.py`**
- `Candidate`, `SearchQuery` – profile structure.
- `load_domains()` – reads `config/occupations.yaml`.
- `load_candidates()` – reads every `candidates/*.yaml` except files starting with `example`, and attaches the search words and occupation filters of its domain.
- `load_scoring()` – reads `config/scoring.yaml`.
- Path constants: `CANDIDATES_DIR`, `DOCUMENTS_DIR`, `OCCUPATIONS_FILE`, `SCORING_FILE`, `DATA_DIR`, `OUTPUT_DIR`.

**`core/scoring.py`**
- `score_job(job, candidate, rules)` → `ScoredJob` (score, reasons, e-mails, excluded flag).
- `extract_emails()` – finds addresses in the description, ignoring Arbeitsagentur addresses.
- `normalize_region()` – compares regions regardless of spelling (`BADEN_WUERTTEMBERG` = `Baden-Württemberg`).

**`storage/history.py`**
- Key = `candidate:reference`, default status `new`.
- `other_candidates_at_employer()` – flags employers where another candidate already applied (status `selected` / `applied`).

**`services/report.py`**
- One sheet per candidate, colour by score, clickable link, auto-filters.

**`__main__.py`**
- `run_search()` – search → filter → details → score → deduplicate → report.
- `run_add_candidate()` – interactive candidate wizard.
- `entry()` – handles Ctrl+C cleanly.
- `deduplicate()` – removes duplicates (same employer + title + city).

---

## Candidate profile reference

```yaml
id: muster-anna
name: Anna Muster
full_name: Anna Lena Muster
status: active
auto_apply: true
domain: nursing
german_level: B2
earliest_start: 2027-04-01
mailbox:
  provider: gmail
  address: firstname.lastname@gmail.com
preferred_regions: [Bayern, Sachsen]
excluded_regions: []
excluded_keywords: [Nachtdienst]
```

| Field | Required | Description |
|---|---|---|
| `id` | no (default: file name) | Short identifier used by `--candidate`, the history and `documents/` |
| `name` | yes | Display name (Excel sheet name) |
| `full_name` | no (default: `name`) | Name as written on the letter, the CV and the e-mail sender |
| `status` | no (default `active`) | `active` = processed; any other value (`paused`, `placed`) = skipped |
| `domain` | yes | Key in `config/occupations.yaml`; defines what is searched and kept |
| `german_level` | no (default `B1`) | CEFR level. Offers requiring more are penalised |
| `earliest_start` | no | Earliest possible start. Offers starting earlier are penalised |
| `mailbox` | no | Candidate's mailbox: drafts and automatic sending |
| `auto_apply` | no (default `false`) | `true` = `auto` writes and sends applications for this candidate |
| `preferred_regions` | no | Bonus for offers in these federal states |
| `excluded_regions` | no | Offers in these federal states are dropped |
| `excluded_keywords` | no | Regex; if found in title/description, the offer is dropped |
| `searches` | no | Overrides the domain search words: plain text or `{query, location, radius_km}` |

Region names are normalised, so `Bayern`, `BAYERN` and `bayern` are equivalent.

---

## Scoring

Every offer starts at `base_score` (40) and gains or loses points. The final score is clamped to 0–100. Each adjustment is listed in the **Reasons** column of the report.

| Criterion | Default | Rationale |
|---|---|---|
| Start ≥ 5 months away and ≥ `earliest_start` | +5 | Time needed for the visa |
| Start too early | −30 | Visa not possible in time |
| Published ≥ 21 / 45 / 90 days ago | +3 / +6 / +8 | Hard-to-fill position, employer more open |
| E-mail address in the offer | +15 | Direct application possible |
| No e-mail address | −10 | Harder to apply |
| Region with high shortage (East, Bavaria, BW) | +4 to +6 | More unfilled positions |
| Candidate's preferred region | +10 | Personal preference |
| Large city | −5 | More competition |
| Required German level above candidate's | −25 | Application unlikely to succeed |
| "internationale Bewerber", "aus dem Ausland", … | +20 | Strongest signal |
| Accommodation offered | +12 | Eases relocation |
| Visa / Anerkennungsverfahren / Integrationskurs | +12 | Employer familiar with the process |
| Language course | +8 | |
| Small / family business | +4 | Faster, more flexible decisions |
| Video interview mentioned | +5 | Works for candidates abroad |
| Trial day / prior internship | −10 | Impossible from abroad |
| Work permit already required | −20 | Excludes candidates abroad |
| Application via portal only | −8 | Cannot be done by e-mail |
| Dual study programme | −30 | Out of scope |
| Domain-specific rules (`domains:`) | varies | e.g. SHK/piping +8 for metal |

Global settings in `scoring.yaml`:

| Key | Purpose |
|---|---|
| `min_score_to_list` | Minimum score to appear in the report (55) |
| `max_offers_per_candidate` | Offers in the main sheet (40); the rest goes to the "… - more" sheet |
| `published_within_days` | Default search window (30 days) |
| `fetch_descriptions` | `false` to never download descriptions |
| `max_pages_per_search` | Pages of 100 offers read per search word (50) |

Keywords are **case-insensitive regular expressions**: `"Unterkunft|Wohnheim": 12` means "+12 if *Unterkunft* or *Wohnheim* appears".

> After changing the scoring rules, run `search --all` to re-score offers already seen.

---

## Excel report

File: `output/YYYY-MM-DD_offers.xlsx`

| Column | Content |
|---|---|
| Apply (x) | To fill in: `x` for offers to apply for |
| Score | Green ≥ 70, yellow ≥ 55 |
| Title / Employer / City / Region | Offer data |
| Start / Published | Start date / first publication date |
| Email | Address(es) found in the offer |
| Link | Offer page on arbeitsagentur.de |
| Notes | e.g. "already used for: …" if another candidate applied to this employer |
| Reasons | Score breakdown |
| Refnr | BA reference number |

---

## Bundesagentur für Arbeit API

There is no officially documented API. The project uses the public job board API documented by the community at [bundesAPI/jobsuche-api](https://github.com/bundesAPI/jobsuche-api).

| Purpose | Working endpoint (10/2026) |
|---|---|
| Search | `GET /pc/v6/jobs` |
| Details | `GET /pc/v4/jobdetails/{base64(referenznummer)}` |

- Base URL: `https://rest.arbeitsagentur.de/jobboerse/jobsuche-service`
- Header: `X-API-Key: jobboerse-jobsuche`
- Parameters used: `was`, `wo`, `umkreis`, `angebotsart=4` (apprenticeship), `veroeffentlichtseit`, `zeitarbeit=false`, `pav=false`, `page`, `size`
- Pages of 100 offers; every page is read, up to `max_pages_per_search` (50, i.e. 5,000 offers per search word) in `config/scoring.yaml`. A search word like `Pflegefachfrau` returns about 3,800 offers. `veroeffentlichtseit` seems to be ignored by the API (11/2026): totals are the same for 30 and 100 days.

**If the API changes** (403/404 errors):
1. Run `python -m ausbildung_bot probe`.
2. Inspect `output/probe_search.json` and `output/probe_detail.json`.
3. Adjust `SEARCH_PATHS` / `DETAIL_PATHS` and `_job_from_search_item()` in `integrations/jobboard.py`.

---

## Extending the project

### New domain (e.g. gastronomy)
1. Add the domain to `config/occupations.yaml`:
   ```yaml
   gastronomy:
     label: Gastronomy
     occupations:
       - search: Koch
         match: "Koch/Köchin"
       - search: Hotelfachmann
         match: "Hotelfachmann/-frau"
   ```
   To find the exact official labels for `match`, run a search with `--all` and check the occupation labels in `output/probe_search.json` after `python -m ausbildung_bot probe`, or look at an offer on arbeitsagentur.de.
2. Optionally add domain-specific scoring rules in `config/scoring.yaml`:
   ```yaml
   domains:
     gastronomy:
       positive:
         "Hotel|Restaurant|Kantine": 3
       negative:
         "Systemgastronomie": -5
   ```
3. The domain is now available in `add-candidate`.

### New or changed criterion
- **Keyword**: add a line under `keywords.positive` / `keywords.negative` (all domains) or under `domains.<domain>` (one domain).
- **New criterion type** (e.g. minimum pay): add the logic to `score_job()` in `core/scoring.py`, the setting to `scoring.yaml`, and a test in `tests/test_scoring.py`.

### New report column
Add an entry to `COLUMNS` and the matching value to `values` in `services/report.py`.

### New CLI command
Add a sub-parser in `main()` and a `run_<command>()` function in `__main__.py`.

---

## Applications and e-mail drafts

Weekly workflow:

1. `search` → open the report, put `x` in **Apply (x)** for the offers to apply for.
2. `prepare-letters` → creates `letters/<id>/<reference>/offer.md` for each selected offer.
3. Claude writes `letter.txt` next to each `offer.md` (first line `Betreff: …`). An offer that should not be applied for gets a `skipped.txt` instead.
4. `drafts` → for each letter:
   - renders `Anschreiben.pdf` (sender, recipient, date, subject, body),
   - merges it with every PDF in `documents/<id>/` whose name starts with a number, optionally followed by one letter (`01_…`, `02a_…`, `02b_…`, `04_…`), in that order, into `Bewerbung_<Name>_<Employer>.pdf`,
   - creates the e-mail in the **Drafts** folder of the candidate's mailbox via IMAP: the subject is the `Betreff:` line of `letter.txt`, the body is the full cover letter (everything after the `Betreff:` line), and the application PDF is attached,
   - writes `status.json` so the draft is not created twice. `--force` rebuilds the PDF and **replaces** the previous draft in the mailbox (same recipient and subject).
5. Open the candidate's mailbox, check the draft, click **Send**.

Optional per offer: `recipient.txt` overrides the recipient block of the cover letter (one line per row), e.g. when the employer name in the API is abbreviated.

### Mailbox passwords

Drafts are uploaded with an **app password** (requires 2-step verification on the account). Create a `.env` file at the project root (never committed), based on `.env.example`:

```
MAIL_PASSWORD_MUSTERMANN_MAX=abcdabcdabcdabcd
```

Key = `MAIL_PASSWORD_` + candidate id in upper case with `-` replaced by `_`. Without a password, `drafts` writes `draft.eml` in the offer folder instead: open it with Outlook or Thunderbird and send it from there.

Supported providers (IMAP): gmail, yahoo, outlook, gmx, web.de.

### Candidate CV

The optional `cv` section of a profile (`profile`, `personal`, `experience`, `education`, `language_training`, `languages`, `skills`, `interests`) is rendered by `python -m ausbildung_bot cv`. Optional profile keys used in the documents: `full_name` (name as written on documents), `contact.address`, `contact.city`, `contact.phone`.

---

## Automatic applications

`python -m ausbildung_bot auto` runs the whole chain without human review, for every active candidate whose profile contains `auto_apply: true`:

1. **Search** new offers (same as `search`; skip with `--no-search`).
2. **Sync**: every folder in `letters/` with a draft, a sent application or a `skipped.txt` is marked in `data/history.json`, so it is never applied for again.
3. **Choose** the best offers that are still `new` in the history and meet all of: score ≥ `min_score`, an e-mail address in the ad (no-reply and data-protection addresses are ignored), published within `max_offer_age_days`, start date at least `visa_lead_months` away and not before `earliest_start`, and an employer and address that **no candidate** has applied to yet.
4. **Write** the cover letter from the candidate's template `templates/<id>.yaml` (free, offline, see [Letter templates](#letter-templates)). The occupation is taken from the ad title; an offer whose occupation is not in the template gets a `skipped.txt`. With `writer: api` in `config/automation.yaml`, the Claude API writes the letter instead (paid, needs `ANTHROPIC_API_KEY`).
5. **Check** the letter: `Betreff:` line, salutation, closing, full name on the last line, 180–550 words, no placeholders or Markdown. A letter that fails is saved as `letter_rejected.txt` and nothing is sent.
6. **Send** the e-mail (cover letter as body, followed by the candidate's phone and e-mail address; application PDF attached) from the candidate's mailbox via SMTP, save a copy as `sent.eml`, set `status.json` to `sent` and the history entry to `applied`.

The run stops for a candidate once `daily_limit` applications were sent that day (counted from the application states), so running it twice the same day sends nothing more. A failed send, or an offer whose details could not be downloaded, is retried on a later run; an offer that is no longer online, or whose address the mail server refuses, gets a `skipped.txt`. An application whose state stays `sending` (crash during sending) is never sent again automatically: the dashboard and the candidate's Applications tab ask you to check the mailbox's **Sent** folder and to say whether the mail left. Replies to it are still recognised.

All results are appended to `data/auto.log`.

### Setup

1. `pip install -r requirements.txt`.
2. `.env`: the `MAIL_PASSWORD_…` app password of each candidate (the same as for the drafts) is used for sending.
3. Template: create `templates/<id>.yaml` from `templates/example.yaml` (only true facts from the CV).
4. Profile: add `auto_apply: true`.
5. Once after updating: `python -m ausbildung_bot search --all`, so that the history stores the e-mail address and start date of the offers already seen.
6. `python -m ausbildung_bot auto --dry-run`, read the `letter.txt` files it wrote, then run without `--dry-run`.

Supported providers (SMTP): gmail, yahoo, outlook, gmx, web.de.

### Letter templates

`templates/<id>.yaml` (not versioned, except `example.yaml`):

| Key | Meaning |
|---|---|
| `subject` | Subject line, after `Betreff:` |
| `occupations` | List of `{match, text}`: the first `match` (regex) found in the ad title or employer name (else in the description) gives `{occupation}`, e.g. `zur Pflegefachfrau` |
| `paragraphs` | The letter body. A paragraph is a text, or a list of parts joined with spaces. A part is a text, `{first: [{match, text, scope}], default}` (first rule found in the ad title or employer name, else the first rule found in the description, else `default`; a rule with `scope: title` is only searched in the title and employer name), or `{all: [{match, text}], max}` (texts of every rule found in the ad, at most `max`) |

Ads for apprenticeships often list every placement (hospital, nursing home, home care…): rules about the type of employer work best with `scope: title`.

Placeholders: `{occupation}`, `{start}` (start date of the ad, else `earliest_start`), `{city}`, `{refnr}` (reference of the ad on the job board). The salutation is built automatically: `Sehr geehrte Frau …` / `Sehr geehrter Herr …` when the ad names a contact person unambiguously (after `Ansprechpartner`, `zu Händen`, or alone on a line), otherwise `Sehr geehrte Damen und Herren`. The closing and full name are added at the end.

### Settings (`config/automation.yaml`)

| Key | Default | Meaning |
|---|---|---|
| `daily_limit` | 10 | Applications sent per candidate and per day |
| `max_per_run` | 4 | Applications sent per candidate in one run, to spread them over the day |
| `pause_between_sends_seconds` | `[60, 180]` | Random pause between two e-mails of the same mailbox, so the sending looks like a person |
| `min_score` | 50 | Minimum offer score |
| `max_offer_age_days` | 90 | Maximum age of an offer; an offer that is no longer online is skipped before the letter is written |
| `visa_lead_months` | 5 | Minimum time between today and the start date |
| `max_attempts_per_candidate` | 8 | Offers tried per run (some are skipped or rejected) |
| `writer` | `template` | `template` (free) or `api` (Claude API, paid) |
| `model` | `claude-haiku-5-5` | Model used with `writer: api` |
| `effort` | `medium` | Used with `writer: api`: `low`, `medium` or `high` |
| `alert_after_days_without_send` | 3 | Alert when a run sends nothing and the last application is this many days old |
| `max_run_minutes` | 90 | A run still busy after this time stops itself and is retried at the next run |
| `alert_errors_from_hour` | 18 | Errors are only reported from this hour on, and only if the day's applications are not all sent (an error at 08:30 fixed by the next run is not reported) |
| `alert_to` | (candidate mailbox) | Address receiving alerts and reply notifications; `ALERT_TO` in `.env` takes precedence |

### Stopping and alerts

`python -m ausbildung_bot pause` creates `data/PAUSED`: every following run (task or manual) sends nothing, until `python -m ausbildung_bot resume`. Replies are still watched while paused.

Alerts are sent from the candidate's mailbox to `ALERT_TO` (`.env`), `alert_to`, or else the candidate's own address, **at most once per candidate per day**: from `alert_errors_from_hour` on when an error kept the day's applications from being sent (failed sending, missing password or template…), or at any run when nothing was sent for `alert_after_days_without_send` days. If the mailbox password itself is wrong, the alert cannot be sent either: the reason is only in `data/auto.log`.

### Replies and sent lists

After every run (and with `python -m ausbildung_bot check-replies`), each candidate's mailbox is read over IMAP in read-only mode:

- **Sent folder**: drafts created by `drafts` and sent by hand are found there and marked `sent` with their real sending date.
- **Inbox**: messages since the first application (at most 60 days back) whose sender is an address the candidate applied to, or from the same company domain (not for free-mail domains such as gmail.com or t-online.de), or whose subject looks like an answer (*Bewerbung*, *Vorstellungsgespräch*, *Einladung zum*, *Absage*, *Zusage*, *Eingangsbestätigung*). Each one is notified once to `ALERT_TO` with sender, subject and the beginning of the text, and the first reply is recorded in the application's `status.json`. Notified messages are stored in `data/replies.json`.

`output/sent/<id>.xlsx` (rewritten after every run, or with `python -m ausbildung_bot sent`) lists the candidate's sent applications from oldest to newest: number, date and time sent, employer, position, address, reply date, sender and subject (rows with a reply in green), reference and link to the ad. If the file is open in Excel during a run, it is updated at the next run.

### Running it every day (Windows Task Scheduler)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1
```

Creates the task **ausbildung-bot auto** (the script asks for administrator rights once), which runs `pythonw -m ausbildung_bot auto` (no console window) every day at **08:30, 11:30, 15:30 and 20:00** (other times: `-At 07:30,12:00,18:00`). It **wakes the computer from sleep** for each run (without waking: `-NoWake`), and if the computer is off at a planned time, the run starts as soon as it is on again. The script also allows wake timers on charger and on battery in the current power plan (undo: `powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 0` then `powercfg /setactive SCHEME_CURRENT`). The task runs **also when nobody is logged on** (logon type *S4U*: Windows keeps no password; the task can use the internet and the project files), so a computer that restarted after a crash and waits at the sign-in screen still sends the applications. Running the script again replaces the previous task.

Every run writes `auto: run started (pid …)` in `data/auto.log`. Only one run can work at a time (`data/auto.lock`); a run starting while another is busy stops at once, and the lock of a run that no longer exists is removed. A run that takes longer than `max_run_minutes` (90) stops itself (for example a network call that hangs without internet), and the next planned run replaces a run that is still busy. The internet check itself gives up after 10 seconds even when the name lookup hangs. The script also turns on the Task Scheduler history (Event Viewer → Applications and Services Logs → Microsoft → Windows → TaskScheduler → Operational). During a run the computer is kept awake, and after a wake-up the run waits up to 2 minutes for the internet connection. Windows puts the computer back to sleep a few minutes after the run. New offers are searched only at the first successful run of the day; later runs only send what is still missing for the day (up to `daily_limit`) and check for replies, which takes about 30 seconds. Without a window, messages of a run are only in `data/auto.log`, including an unexpected crash (`crash: …`).

Waking works from sleep, which the lid or Start > Sleep triggers, not from a shut-down computer. By default Windows switches from sleep to hibernation after some hours; some computers crash at that moment (event `Kernel-Power 41` with bug check `0x9F` in the Windows event log) and restart with every app closed. On such a computer, turn hibernation off in an administrator terminal: `powercfg /hibernate off` (undo: `powercfg /hibernate on`). It stays in sleep, which the task can wake it up from. Do not leave a computer that wakes itself up in a closed bag.

---

## Personal data

Never committed to Git (see `.gitignore`):

- `candidates/*.yaml` (except `example.yaml`)
- `documents/` (CVs, certificates)
- `data/` (history, SQLite database, logs)
- `output/` (reports)
- `letters/` (offers and cover letters)
- `templates/*.yaml` (letter templates, except `example.yaml`)
- `.env` (mailbox app passwords, optional Anthropic API key)
- `data/bot.db` also holds the web accounts: only salted scrypt hashes of the passwords, never the passwords; sessions are stored hashed too

Environment variables: `AUSBILDUNG_BOT_ROOT` moves the project folders (candidates, data, letters, …) elsewhere, e.g. in a container; `WEB_HTTPS=1` marks the session cookie as secure (only behind HTTPS, step 3).

Never write passwords in code or in any versioned file.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `403 … No match found for request` | Endpoint changed → see [API](#bundesagentur-für-arbeit-api) and run `probe` |
| `Permission denied: .venv\Scripts\python.exe` | The venv already exists and is active: do not run `python -m venv .venv` again |
| `No active candidate found` | No profile in `candidates/`, or `status` is not `active` |
| An offer no longer appears | It is in the history → run with `--all` |
| Start over from scratch | Delete `data/history.json` (before `migrate`) or `data/bot.db` (after; this also deletes the application states, run `migrate` again to rebuild them from the files written before the migration) |
| `LF will be replaced by CRLF` warnings | Harmless (Windows line endings) |
| `AUTHENTICATIONFAILED … Invalid credentials` in `drafts` | `.env` contains the normal account password instead of the app password (16 lowercase letters, no spaces) |
| A draft must be recreated (e.g. a document was added) | Run `drafts --candidate <id> --force`: the old draft is replaced automatically |
| An application was already sent and must never be recreated | `python -m ausbildung_bot set-status --candidate <id> --refnr <ref> state=sent` (before `migrate`: set `"state": "sent"` in its `status.json`); `drafts` skips it even with `--force` |
| A document is missing from the application PDF | Its file name must start with a number (`04_…` or `02a_…`); other files are ignored |
| Nothing was sent this morning | Read the end of `data/auto.log`. No `run started` line at the planned time → the task did not start (computer shut down or task missing); a `run started` line followed by nothing → look for `run stopped after … minutes` and at the Task Scheduler history. `paused` → `python -m ausbildung_bot resume`. No line at all → the computer was shut down, or the task is missing or not installed in the *S4U* mode (reinstall it): `Get-ScheduledTask -TaskName "ausbildung-bot*"` (PowerShell), reinstall with `scripts\install-task.ps1` |
| `not enough eligible offers` in `data/auto.log` | All offers matching `config/automation.yaml` were used: wait for new offers, or lower `min_score` / raise `max_offer_age_days` |
| `SMTPAuthenticationError` in `data/auto.log` | The app password in `.env` was revoked or changed: create a new one and test with `check-mail` |
| The computer restarts instead of waking up, every app closed | Crash when switching to hibernation: `powercfg /hibernate off`, see [Running it every day](#running-it-every-day-windows-task-scheduler) |
| `notification not sent (gaierror …)` in `data/auto.log` | Short network failure: the connection is tried twice, and the notification is sent again at the next run |
| Alerts or reply notifications land in spam | Mark them as "not spam" and add the candidates' addresses to your contacts |
| A letter says something wrong for an employer | Correct the rule in `templates/<id>.yaml`; letters already written are in `letters/<id>/<reference>/letter.txt` and can be edited until they are sent |

---

## Code conventions

- Code, identifiers, strings and documentation **in English**.
- **No comments in code**: names must be self-explanatory; documentation lives in this README.
- Every new scoring rule comes with a test in `tests/`.
- Tunable values belong in `config/`, not in code.
- State (status, history, pause, alerts, seen replies) is read and written only through `storage.current()`, never by opening the files directly.

---

## Roadmap

- [x] Multi-candidate / multi-domain search via the BA API
- [x] Configurable scoring and Excel report
- [x] History and deduplication
- [x] Interactive candidate creation with validated choices
- [x] Automatic occupation filtering per domain
- [x] Export of offers marked `x` for cover letter writing
- [x] CV, application PDF and e-mail drafts
- [x] Automatic applications: offer choice, letters from templates (or the Claude API), SMTP sending, daily quota, scheduled task
- [x] Cover letters tailored per offer (written with Claude in Cowork, stored in `letters/`)
- [x] Draft creation in the candidate's mailbox (IMAP, app password in `.env`) with attachments from `documents/<id>/`
- [x] CV generation from the profile
- [x] Reply detection with notifications, list of sent applications per candidate
- [x] Runs 4 times a day without a window, wake-up from sleep (Windows Task Scheduler)
- [ ] Status tracking (`rejected`, `interview`) and automatic follow-ups

Smaller known points left for later: [docs/IMPROVEMENTS.md](docs/IMPROVEMENTS.md).

---

## License

Copyright (C) 2026 Regis Tsafack and the ausbildung-bot contributors.

This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY; see [LICENSE](LICENSE) for the full text.

In short: anyone may use, change and share the code, but whoever runs a changed version as an online service must publish its source code under the same license.
