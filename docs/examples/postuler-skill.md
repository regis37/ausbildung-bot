# Example: a Claude skill that applies on portals

A skill is a text file that tells Claude Code how to do a recurring job. This one is a model to copy, not the file in use: everyone keeps their own, outside git, because it depends on their server access, their browser and their habits.

To make yours: copy the block below to `~/.claude/skills/postuler/SKILL.md` (on Windows `C:\Users\<you>\.claude\skills\postuler\SKILL.md`), replace everything between `<…>`, then type `/postuler` in Claude Code. You need access to a server where `ausbildung-bot` runs, and the Claude extension in Google Chrome.

What makes it work with several sessions at once:

- **The server hands out the work.** `portal-next` reserves one employer for one session, so the sessions never have to talk to each other.
- **A last check before sending.** `portal-hold` says whether the offer is still yours. Without its `OK to send`, nothing is sent.
- **Nobody waits.** A CAPTCHA or a password is parked with `portal-wait` for a person, and the session takes the next offer.

```markdown
---
name: postuler
description: Apply on employers' online forms for the candidates, with several Claude sessions side by side. Use when <your name> types /postuler. `/postuler 3 5` starts 3 sessions of 5 applications each; `/postuler` alone makes this session one worker.
---

# Apply on portals

Commands run on the server: `ssh <your server> "ausbildung-bot <command>"`.

## Launcher: `/postuler N [M]`

1. Run `ausbildung-bot portal-claims` and check that Chrome answers. If one fails, say so and start nothing.
2. Start N sessions, with worker names never used before (`p1-<4 random characters>`…) and a target of M applications each. Give them no candidate and no offer: the server spreads them.
3. Tell <your name> that Chrome must stay open, and that only CAPTCHAs, passwords and codes are for them.

## Worker

Repeat until the target is reached or the server answers `QUEUE FINISHED`:

1. **Take** an offer: `portal-next --worker <you>`. It prints the candidate, the ad and the letter.
2. **Judge** the ad. Not possible for this candidate (language level, no applicants from abroad…): `portal-skip --candidate <id> --refnr <ref> --reason "<short>"`.
   - E-mail only: give it to the bot. Write a YAML list with `employer` (exactly as `portal-next` printed it: the reservation goes by that name), `occupation` and `email`, copy it to the server and run `import-priority --candidate <id> <file> --approve`. Without `--approve` it stays a draft that somebody has to approve in the web app, and the bot sends nothing. Read the letter at the path it prints and correct the subject and the start date to match the ad. Only then `portal-skip --candidate <id> --refnr <ref> --reason "given to the bot"`, which frees the employer so the bot can send.
3. **Letter**: every sentence must be true for this ad and sound like a person. After a correction, run `portal-prepare --candidate <id> --refnr <ref>`.
4. **Fill** the form. Facts come only from the candidate's profile and documents. Never invent one.
5. **Read back** the whole form: name, e-mail, birth date and files are those of this candidate.
6. **Hold**: `portal-hold --worker <you> --candidate <id> --refnr <ref>`. Send only on `OK to send`.
7. **Send**, wait for the confirmation, then `portal-done --candidate <id> --refnr <ref> --url <form>`. No confirmation: do not send again, park it.

Park what needs a person (CAPTCHA, password, code, missing fact): leave the tab open, run `portal-wait --candidate <id> --refnr <ref> --note "<what to do>"`, take the next offer. At 5 parked tabs, stop and report.

Come back to the parked tabs after each application, and when <your name> says it is done: check the form again, run `portal-hold`, send, then `portal-done`. A parked employer stays reserved, and the bot does not write to it either, until `portal-done` or `portal-skip`: run `portal-skip` for every one you give up.

Browser: use your own tabs and close them when done. Never sign out or clear cookies. If a page or a code mail shows another candidate's name, change nothing and park the offer.

At the end, report what was sent, what went to the bot, and what is parked.
```
