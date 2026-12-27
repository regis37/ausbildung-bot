# Contributing to ausbildung-bot

This guide sets the project up on your computer, runs it safely and explains how to ship a change. To understand the code: [README.md](README.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). For the GitHub Actions pipeline: [GITHUB-ACTIONS.md](GITHUB-ACTIONS.md).

## Read this first

- **A push to `main` goes to production.** GitHub runs the tests and, if they pass, deploys to the server, which sends real applications. Unfinished work goes on a branch: the tests run there too, without a deploy.
- **Never send an e-mail from your computer.** Only the server sends. Locally, always use `--dry-run`, and never put a real mailbox password in your `.env`.
- **Candidate data is not in git** (`candidates/`, `documents/`, `letters/` and `data/` are ignored). Locally you work with the examples; the real data stays on the server.

## Install

You need **Python 3.10 or newer** and **Git**. The server runs Python 3.10.

Windows (PowerShell):

```powershell
git clone https://github.com/regis37/ausbildung-bot.git
cd ausbildung-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Linux or macOS: the same, with `source .venv/bin/activate` as the fourth line.

Check that everything works:

```powershell
python -m pytest -q
```

All tests must pass (a few are skipped, that is expected).

GitHub also checks the code with Ruff. To run the same check before pushing: `pip install ruff==0.17.8` once, then `ruff check .` (`--fix` repairs the import order).

## Run the web app locally

```powershell
python -m ausbildung_bot migrate
python -m ausbildung_bot create-admin --email you@example.org --name "Your name"
python -m ausbildung_bot web
```

Then open <http://127.0.0.1:8000> and sign in with the account you created. The local database (`data/bot.db`) starts empty and lives only on your computer.

For a test candidate, copy `candidates/example.yaml` to `candidates/<id>.yaml` and `templates/example.yaml` to `templates/<id>.yaml`, or create one in the app. To see the letters the bot would write, without sending anything:

```powershell
python -m ausbildung_bot search --candidate <id>
python -m ausbildung_bot auto --dry-run --candidate <id>
```

The letters are written to `letters/<id>/`.

## Ship a change

1. Create a branch: `git switch -c my-fix`.
2. Make your change, small and readable, then run `python -m pytest -q`.
3. Add **one line** at the end of [docs/PROGRESS.md](docs/PROGRESS.md): the date and what changed, for someone who does not read the code. Regis reads these lines to follow what changed.
4. Push the branch: `git push -u origin my-fix`. The tests run on GitHub (Actions tab).
5. When it is ready, merge it into `main` (with a pull request, or directly: `git switch main`, `git pull`, `git merge my-fix`, `git push`). The deploy starts by itself, except when only files the server does not use changed (docs, `.github/`, `scripts/`…). Check its result in the Actions tab, workflow **Deploy**.

If something breaks after a deploy: Actions tab, **Deploy**, **Run workflow**, pick `rollback`. The server goes back to the previous version. Then fix and push again.

## Project rules

They are all in [CLAUDE.md](CLAUDE.md), which Claude Code reads by itself. The most important ones:

- The UI texts are written in English in the code. Every new text needs its FR and DE translation in `ausbildung_bot/web/i18n_catalog.py`, otherwise `tests/test_i18n.py` fails.
- State always goes through `storage.current()`. Never read or write the state files directly.
- A change to the reply rules (`core/reply_kinds.py`) is first dry-run on the replies stored on the server: ask Regis.
- Never invent personal data (an address, a phone number) on a form.
- Never put real candidate names or personal data in the repository (tests, examples, comments): use example names such as Anna Muster or Max Mustermann.

The private notes that `CLAUDE.md` mentions (server access, candidates, past decisions) live on Regis's computer, not in git. If your Claude needs them, ask Regis.

## With Claude Code

A Claude Pro plan is enough. Before merging into `main`, run `/code-review` in Claude Code to have your change reviewed. Remind it that `main` deploys to production; `CLAUDE.md` says so anyway.

Personal skills stay outside git, in `~/.claude/skills/`. To write one that applies on portals, start from [docs/examples/postuler-skill.md](docs/examples/postuler-skill.md).
