# Tests and deploys with GitHub Actions

How code goes from GitHub to the server, what was set up on 2026-12-21, and how to change it later. This file holds no secret.

## The big picture

```
push to a branch       ──►  CI: tests  ──►  green or red mark, nothing else

push or merge to main  ──►  Deploy: tests ──► green? ──► SSH to the server (deploy account)
                                                          └─► ausbildung-deploy deploy
                                                               ├─ checks the archive
                                                               ├─ installs the packages
                                                               ├─ swaps the code, restarts the app
                                                               └─ app does not answer? back to the previous version
```

A push to `main` that changes **only** files the server does not use starts nothing at all: no tests, no deploy. The list is `paths-ignore` at the top of `deploy.yml`: the `.md` files at the root, `docs/`, `scripts/`, `.claude/`, `.github/`, `.gitignore`, `LICENSE`, `ruff.toml`. One other file in the push is enough to deploy. `tests/` is not on the list on purpose: a push to `main` that changes a test must still run the tests.

**After a failed run:** if the repair changes only `.github/` (a wrong Python version in `ci.yml`, an old `HOST_KEY` in `deploy.yml`…), pushing it starts nothing, and the code that failed to deploy is still waiting. Start it yourself: Actions > Deploy > **Run workflow** > `deploy`. It runs the tests, then deploys `main` as it is.

## The pieces, and where they live

| Piece | Where | Role |
|---|---|---|
| `ci.yml` | `.github/workflows/` | Checks the code with Ruff (`ruff.toml`), then runs the tests on a GitHub machine (Ubuntu 22.04, Python 3.10, like the server) |
| `deploy.yml` | `.github/workflows/` | On `main`: runs the tests again, then deploys. "Run workflow" button: `deploy`, `rollback`, `status` |
| `Production` environment | GitHub: Settings > Environments | Holds the `DEPLOY_SSH_KEY` secret. Only the `main` branch can use it |
| Ruleset "main: no force-push, no deletion" | GitHub: Settings > Rules > Rulesets | Forbids rewriting the history of `main` or deleting it |
| `deploy` account | server, `/var/lib/ausbildung-deploy` | The account GitHub logs in with. No password, no shell |
| `authorized_keys` of `deploy` | server, `/var/lib/ausbildung-deploy/.ssh/` (owned by root) | GitHub's public key, with a forced command: it can only run the script below |
| `ausbildung-deploy` | server, `/usr/local/sbin/` (copy of `deploy/ausbildung-deploy`) | The only script `deploy` may run as root, through a sudo rule (`/etc/sudoers.d/ausbildung-deploy`) |
| `setup-deploy-user.sh` | `deploy/` | Installs or reinstalls all of the above on the server. Safe to run again |

Your personal key (`oracle.key`, `ubuntu` account) is not used by GitHub at all. It is only for work done by hand.

## How to read a workflow file

GitHub runs every `.yml` file in `.github/workflows/`. Nothing has to be switched on: pushing the file is enough.

- `on:` says **when** the workflow starts: `push`, `pull_request`, `workflow_dispatch` (the button), `workflow_call` (called by another workflow).
- `jobs:` holds the **jobs**. Each one runs on a fresh machine (`runs-on`). `needs:` makes a job wait for another one.
- `steps:` holds the **steps** of a job, in order. `uses:` runs a ready-made action (for example `actions/checkout` to fetch the code), `run:` runs shell commands.
- `${{ secrets.X }}` reads a secret, `${{ inputs.X }}` reads a choice made on the button.

`deploy.yml` reuses `ci.yml` (`uses: ./.github/workflows/ci.yml`), so the tests are defined in one place only.

## See what happens

- **Actions** tab of the repository: one run per push or click. Click a run, then a job, to see the log of each step.
- The **summary** of a Deploy run shows the server's answer, the commits deployed since the previous deploy (with their author), and the new lines of `docs/PROGRESS.md`.
- In a terminal:

```powershell
gh run list --repo regis37/ausbildung-bot --limit 5
gh run view --repo regis37/ausbildung-bot --log-failed
```

- On the server, every deploy is logged in the journal: `sudo journalctl -t ausbildung-deploy -n 20`.

GitHub e-mails you when a run you started fails (you can change this in your GitHub notification settings).

## What the server does on each deploy

These steps are in `deploy/ausbildung-deploy`.

1. It refuses while an automatic sending run is in progress. The workflow then retries every 2 minutes, for at most one hour.
2. It refuses the archive if it is larger than 50 MB, holds links or paths outside its folder, or if `requirements.txt` holds URLs or options.
3. It installs the Python packages from ready-built wheels only, as the `deploy` account, never as root.
4. It replaces `/opt/ausbildung-bot` and keeps the previous version in `/opt/ausbildung-bot.old`.
5. It restarts the app and checks that it answers. If it does not, it goes back to the previous version by itself and the run turns red.
6. It writes the commit id to `/opt/ausbildung-bot/.release`.
7. It **never** touches Caddy, the systemd units, the `ausbildung-bot` wrapper or itself. When one of them changed in the repository, the run prints `NOTE: ... install it by hand`.

A `rollback` swaps the live version and the previous one, so two `rollback`s in a row bring back the starting version. Python packages are not rolled back.

## Changing things later

| I want to… | Do this |
|---|---|
| Pause the automatic deploys for a while | Actions > Deploy > "…" button > **Disable workflow** (Enable to resume). The tests keep running |
| Approve every deploy myself | Settings > Environments > Production > tick **Required reviewers** and add your account. GitHub then asks you before each deploy |
| Add a file to the list that never deploys, or remove one | `paths-ignore` at the top of `deploy.yml`. Only add files the server never reads |
| Deploy again, roll back, see the status | Actions > Deploy > **Run workflow**, pick `deploy`, `rollback` or `status` (branch `main`) |
| Add a step to the tests (a linter, say) | Add a `- name: … / run: …` step to `ci.yml`. Push it to a branch first to try it |
| Change the Python version | `python-version` in `ci.yml`. The server must have the same one, or tests pass on GitHub but not necessarily on the server |
| Change `deploy/ausbildung-deploy` | Push the change (the deploy brings it to `/opt/ausbildung-bot` and the run prints a `NOTE`), then install it: `ssh … ubuntu@152.70.21.255 "sudo bash /opt/ausbildung-bot/deploy/setup-deploy-user.sh"` |
| Change a systemd unit or the Caddyfile | Push, then by hand as `ubuntu`: `sudo install -m 644 /opt/ausbildung-bot/deploy/systemd/<file> /etc/systemd/system/ && sudo systemctl daemon-reload`, or for Caddy `sudo install -m 644 /opt/ausbildung-bot/deploy/Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy`. Or run `scripts\deploy.ps1`, which installs everything |
| Replace the deploy key (lost or stolen) | 1. `ssh-keygen -t ed25519 -N '""' -C github-actions-deploy -f C:\Users\regis\.ssh\ausbildung-deploy` · 2. on the server, replace the line in `/var/lib/ausbildung-deploy/.ssh/authorized_keys` with `command="sudo -n /usr/local/sbin/ausbildung-deploy ${SSH_ORIGINAL_COMMAND:-deploy}",restrict ` followed by the new public key · 3. `Get-Content -Raw C:\Users\regis\.ssh\ausbildung-deploy \| gh secret set DEPLOY_SSH_KEY --env Production --repo regis37/ausbildung-bot` · 4. delete the private key file |
| Cut GitHub's access to the server at once | On the server: empty `/var/lib/ausbildung-deploy/.ssh/authorized_keys` (`sudo truncate -s 0 …`) |
| Move to another server (IP, port) | `SERVER`, `PORT` and `HOST_KEY` at the top of `deploy.yml`. Read `HOST_KEY` on the server: `cut -d" " -f1,2 /etc/ssh/ssh_host_ed25519_key.pub`, preceded by `[IP]:port` |
| Protect `main` more (pull request required, green tests before merging) | Settings > Rules > Rulesets > the `main` rule: tick "Require a pull request" or "Require status checks" (check `tests`). Add yourself to the "Bypass list" to keep pushing directly |
| Deploy without GitHub (emergency) | `powershell -ExecutionPolicy Bypass -File "D:\Github\ausbildung-bot\scripts\deploy.ps1" -Server "ubuntu@152.70.21.255"`, with your personal key |

## What this protects, and what it does not

- **Protected:** a broken test never reaches production. A version that does not start is removed by itself. GitHub's key can do nothing but deploy, roll back or show the status. A pull request from a fork of the public repository has no access to the secret.
- **Not protected:** anyone with write access to the repository can change the code or the workflows, and that code runs on the server with access to the mailboxes. This guards against mistakes, not against a malicious collaborator. Give write access only to people you trust (Settings > Collaborators).
- **Not covered by the tests:** a bug the tests do not see. That is what `rollback` is for.

## Cost

GitHub Actions is free for a public repository. A deploy takes about 1 to 2 minutes.
