# Architecture

Target: a web app where team members manage their candidates, while a worker on a server searches offers, sends applications and watches replies. Built in small steps; the bot keeps working after every step.

Progress: [PROGRESS.md](PROGRESS.md).

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Language | Python everywhere | Reuse the existing bot, one language for a solo developer |
| Web | FastAPI + server-rendered pages (Jinja2 + HTMX) | No separate frontend to build and maintain |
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

## Deliberately postponed

AI letter writing, React, Postgres, payments, mobile app.
