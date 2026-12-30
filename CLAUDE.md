# ausbildung-bot

A bot and a team web app that apply for German Ausbildung places on behalf of candidates. Every day it searches the Bundesagentur job board, writes a letter from a YAML template, sends the application PDF by e-mail, and reads and classifies the employers' replies.

- Architecture and decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Change log, one line per change (in English): [docs/PROGRESS.md](docs/PROGRESS.md). Add a line for every change.
- Known points left for later: [docs/IMPROVEMENTS.md](docs/IMPROVEMENTS.md). Remove a point there once it is fixed.

## Working on the code

- Python, FastAPI with Jinja2 and HTMX, SQLite. No separate frontend yet.
- **Planned (2026-12-30): a React + Next.js front-end over a FastAPI JSON API, and a product for the applicants themselves.** Read "Where the project is going" in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) before working on the web part: the migration plan (API routes and tests first, nothing of the current app may break) and the open points, such as the 1 GB RAM server that may not hold a Node process.
- Tests: `python -m pytest -q` with the project venv (`.venv`). Keep them green before every commit. `ruff check .` must pass too (rules in `ruff.toml`, run by GitHub before the tests).
- One file, one job; one function, one step. Split a function when it needs comments to mark its parts, not to reach a line count.
- Names are whole words that say what the thing is: `candidate`, not `c`; `index`, not `i`. No one-letter name, not even in a comprehension or a lambda (checked by `tests/test_names.py`). When the outer name is taken, say how this one differs: `other`, `member`.
- Each layer imports only the ones below it (`docs/ARCHITECTURE.md`, checked by `tests/test_layers.py`). SQL belongs in `storage/`.
- A comment says why, not what. Do not add an option, a layer or a dependency before something needs it.
- Moving code and changing what it does are two separate commits.
- Code that sends e-mail: write the state "sending" before the send, and never retry when it is unknown whether the mail left (`DeliveryUnknown`). Only a person settles such a send, in the app, after a look in the Sent folder.
- The UI texts are written in English in the code. Every new text needs FR and DE entries in `ausbildung_bot/web/i18n_catalog.py`, otherwise `tests/test_i18n.py` fails. A message with a value is a `Message("… {value}", value=…)` (`core/messages.py`), never an f-string.
- State goes through `storage.current()`. Never read or write the state files directly.
- Settings: `config/automation.yaml`. Admins can override some of them on the Settings page (`services/settings.py`, stored in `run_state` as `setting:<name>`).
- Reply rules (`core/reply_kinds.py`): before deploying a change, dry-run it on the replies stored on the server.
- Keep changes small and readable. Commit to `main` directly (no PR needed; force-push and deletion are blocked).
- **A push to `main` deploys to production** once the tests pass (`.github/workflows/deploy.yml`). Push to `main` only what is ready to go live; unfinished work goes on a branch (the tests run there too, without a deploy). A push that changes only files the server does not use (docs, `.github/`, `scripts/`…) deploys nothing: the list is `paths-ignore` in `deploy.yml`. So when a failed Deploy run is repaired in `.github/` only, start the deploy with the button, otherwise the code that failed stays undeployed. The Actions tab also has a button to deploy again, roll back or show the status.

## Rules

- Never send an e-mail from a test, and never on a candidate's behalf without the owner's explicit OK.
- Never invent personal data (an address, a phone number) on a form.
- The repository is public: never write a real candidate's name or personal data in it (tests, examples, comments, docs, PROGRESS.md). Use example names such as Anna Muster or Max Mustermann.
- Write every repository file (docs, comments, commit messages) in English. French and German UI texts live only in `ausbildung_bot/web/i18n_catalog.py`.
- Mailbox passwords are entered by people in the app, never pasted in chat or written in files.
- Production data changes need the owner's OK. Deploys happen by pushing to `main` (see above).

## Private notes

Server access, the candidates, portal know-how and past decisions are kept outside git, in the Claude memory folder of this project (its index, `MEMORY.md`, is loaded at the start of each session). Open only the file the task needs.

- When a decision is made with Regis, add it to `decisions.md` (date, decision, why) before the end of the session.
- If it replaces an earlier decision, edit or remove the old row instead of adding a contradicting one, and say so in the new row ("replaces 2026-12-01").
- Same for the other notes: when a fact changes (a candidate's state, a server path), update the note instead of appending.
