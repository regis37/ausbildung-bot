# Architecture

Today: a web app where team members manage their candidates, while a worker on a server searches offers, sends applications and watches replies. Built in small steps; the bot keeps working after every step.

Next: a product for the applicants themselves, with a new React + Next.js front-end. See [Where the project is going](#where-the-project-is-going-decided-2026-12-30) at the end; nothing of it is built yet.

Progress: [PROGRESS.md](PROGRESS.md).

## Decisions (current app)

| Topic | Decision | Why |
|---|---|---|
| Language | Python everywhere | Reuse the existing bot, one language for a solo developer |
| Web | FastAPI + server-rendered pages (Jinja2 + HTMX). To be replaced by a React + Next.js front-end over a FastAPI JSON API (see the end of this file) | No separate frontend to build and maintain |
| Database | SQLite | One server, few users; one file to back up. Postgres only if ever needed |
| Files | Documents, letters, PDFs and e-mails stay on disk | Binary files; the database only keeps their state |
| Hosting | Existing free Oracle Cloud VM (1 GB RAM): Python venv + hardened systemd services and timers, Caddy (HTTPS). No Docker: its daemon costs too much memory here | Always on, replaces the laptop and the Task Scheduler; other apps on other subdomains |
| Processes | `web` (pages, login) and `worker` (search, send, replies), same database | A slow run never blocks the pages |
| Letters | YAML templates, edited in the app with a preview | Free and controlled. AI later, through the existing writer switch (`integrations/writer.py`) |
| CLI | Kept, on the same business logic | Scripts and debugging |

## Layers

```
ausbildung_bot/
  core/          rules only: scoring, letters from templates, letter checks, reply sorting
  integrations/  the outside world: job board, SMTP/IMAP, PDF, Claude API
  storage/       state behind one interface: candidates, history, application status, run state
  services/      what the app can do: applications, portals, replies, users, permissions, candidates
  worker/        the daily automatic run
  web/           FastAPI app
deploy/       server-setup.sh, install.sh, Caddyfile, systemd units (web, 4 daily runs, backup)
```

A layer imports only the ones it needs below it, checked by `tests/test_layers.py`:

| Layer | May import |
|---|---|
| `core`, `integrations`, `storage` | themselves, `core`, `config` |
| `services` | `integrations`, `storage`, `core`, `config` |
| `web`, `worker` | `services` and everything below, but not each other |

`__main__.py` (the CLI) may import everything. Still to do: several services run SQL themselves on the SQLite connection instead of going through `storage/`.

The business logic never reads or writes state files directly: it asks `storage.current()`. `FileStorage` is the original files; `SqliteStorage` (`data/bot.db`, WAL mode so the web app and the worker can share it) is used as soon as the database exists, created by the one-time `migrate` command. Both pass the same test suite.

Portal applications are made by several Claude sessions at the same time (a personal Claude skill, kept outside git; model in [examples/postuler-skill.md](examples/postuler-skill.md)). They do not talk to each other: `portal-next` reserves one employer per session in the table `portal_claims` (primary key: the employer), and the bot leaves a reserved employer alone too.

## Users and permissions (step 2)

| Role | Access |
|---|---|
| Admin | Everything; approves new accounts; grants "see all" |
| Member | Only the candidates they own |
| Member with "see all" | Every candidate |
| Pending | Nothing until approved |

- Anyone can sign up; the account stays `pending` until the admin approves it (admin notified by e-mail, sign-up rate limited).
- Each candidate has `created_by` (never changes) and `owner` (can be transferred). Both are visible.
- One permission check, `can_access(user, candidate)`, on the server for every request. Every change goes to an audit log.
- Passwords: salted scrypt hashes. Sessions: random token in an HttpOnly/SameSite cookie, stored hashed in SQLite, so they can be revoked (disabling an account deletes its sessions). CSRF token per session on every authenticated form. Login and sign-up are rate limited per client address.
- `AUSBILDUNG_BOT_ROOT` points the code at the data folder (candidates, data, letters, documents, templates), so the container image holds no personal data.

## Secrets and personal data

- Candidates give their **mailbox address and app password** (the 16-letter code from the 2-step verification settings), never the account password. It can be revoked in the account at any time.
- Encrypted in the database with Fernet; the master key is `/etc/ausbildung-bot/master.key` (root:ausbildung 640), outside the data folder, so backups only hold ciphertext. Write-only in the app: it can be replaced, not read. `.env` is still read as a fallback.
- Removing a candidate deletes their documents, password and history.

## Documents (step 4)

Upload in the app: choose the type (Lebenslauf, Abiturzeugnis, Übersetzung, …), the server renames the file to the current convention (`01_Lebenslauf.pdf`, `02a_Abiturzeugnis.pdf`, `02b_…`) in `documents/<id>/`. The number sets the order in the application PDF. PDF and JPG only (content checked), 10 MB max, the uploaded name is never used as a path.

## Replies (step 5)

Rule-based classification (`core/reply_kinds.py`), a `replies` table keyed by (candidate, Message-ID) with one timestamp per delivery (forward, notification) so a retried run never delivers twice, and an outcome per application suggested from the replies and editable by hand.

Each automatic run ends with a clean-up (`services/cleanup.py`): a sent application keeps only its texts (the PDF can be built again), and one with the outcome "rejected" loses these too after 14 days, the time to correct a wrong outcome. The status keeps what is still read afterwards: employer, position, link and the Message-ID of our mail.

## Deliberately postponed

AI letter writing, Postgres, a native mobile app. (React and payments left this list on 2026-12-30: see below.)

## Where the project is going (decided 2026-12-30)

### The product

- **For the applicants themselves**, not only for a team that manages candidates. The problem: applying is long, repetitive and manual. The promise: the app finds the offers that fit the profile, and the applicant applies in one click.
- **Wider than nursing and Ausbildung**: also Werkstudent, Praktikum and duales Studium. The job-board API already covers them (one search parameter).
- **A software tool, never placement**: we charge for automating applications, never for a place found. No promise of a place and no payment on result, in ads, terms or prices.
- **Pay per application with prepaid credit packs**: a bigger pack makes each application cheaper; credits stay valid a long time; only an application really sent uses a credit, never a failed one.
- **Volume first**: without partner schools or employers yet, we apply wherever we can. Partners come later.
- **CAPTCHAs are never bypassed** (no disguised server, no paid solving service): a person solves them.

### Target shape

```
Next.js front-end (React)
  candidate space    new: profile, applications to validate, sent, important replies
  back-office        rebuilt identical to today's pages, for the team
        │  JSON over HTTPS, session cookie + CSRF
FastAPI             API only: every page's data, the same permission checks
services/ core/ integrations/ storage/ worker/   unchanged business logic
```

The layers and their import rules above stay as they are; `web/` changes from HTML pages to API routes.

New pieces the product needs (none built yet):

| Piece | What it does |
|---|---|
| Candidate accounts | A "candidate" role whose account owns exactly one candidate: their own. Today every account is a team member who manages candidates |
| Credits | A credits ledger per account: packs bought, one credit used per application really sent, nothing used by a failed send |
| GDPR | Explicit consent at sign-up; export and deletion of one's own data by the candidate (deletion exists today for the team only) |
| Sending mail | One sending module that works both with our own domain and with the applicant's own mailbox, since that choice is still open |

### Migration plan: nothing may break

The current app keeps running for the whole job. All work is on branches; `main` gets it only when it works.

1. **API routes**: FastAPI gets JSON routes next to the HTML ones, with the same data. The existing pages are not touched. Tests prove that each route returns the same data as its page.
2. **Login and security for the API**: sessions, CSRF and access rights. The team agrees on the format of the routes before anyone splits off.
3. **Then in parallel**, each on its own branch: the back-office rebuilt identical to today (page by page, compared with the original), and the new candidate space.
4. **Merge and deploy** once everything is identical. Only then are the Jinja/HTMX templates removed.

Both fronts depend on the API, so steps 1 and 2 come first. Two people changing the API at the same time is the main risk: agree on the routes before step 3.

### Still open

- **Hosting the front-end**: the server has 1 GB of RAM. A Next.js Node server next to the web app and the worker may not fit; a static export served by Caddy needs no Node process. To decide before step 3.
- **Mail addresses**: our own domain (one address per applicant) or the applicant's own mailbox (app password, or "Sign in with Google" later).
- **How applicants solve CAPTCHAs**: proposed, a daily list of prepared applications to validate, with the CAPTCHA shown at the moment of sending.
- **Letters with AI**: a model hosted by us or an API; to be tested on real letters first. Until then, YAML templates.
- **Product name and domain**: a serious German word ending in "-bewerbung", wider than Ausbildung.
