---
name: postuler
description: Apply on employers' online forms for the candidates, with several Claude sessions side by side. Use when Regis types /postuler, or asks to apply online / on portals for the candidates ("postule pour tous", "lance 5 Claude"). `/postuler 5` starts 5 sessions; `/postuler` alone makes this session one worker.
---

# Apply on portals, several sessions at once

The server hands out the work. `portal-next` reserves one employer for one session, checks the ad, writes the letter and prints everything. Two sessions can never get the same employer, so **never** compare notes with other sessions, never wait for them, never pick an offer from `portal-queue` yourself.

Server access and portal traps are in the project memory (`serveur.md`, `portails.md`). Search `portails.md` for the name of the portal system (softgarden, rexx, pi-asp, umantis…) when you meet it; do not read it whole.

## Arguments

- `/postuler N [M]`, N ≥ 2: start N workers, M applications each (default 10). See "Launcher".
- `/postuler [M]` with nothing or `1`, or a brief naming you worker `pX-<tag>`: you are a worker. See "Worker".

## Launcher

1. Run `ausbildung-bot portal-claims` on the server. If it fails with "invalid choice", the command is not deployed: say so and stop. Then check that Google Chrome answers (`tabs_context_mcp` of Claude in Chrome). If it does not, ask Regis to open Chrome with the Claude extension, and start no session.
2. Start N sessions with `start_session` (`user_asked`, `fresh`, `use_worktree: false`), titled `Candidatures pX`. Worker names are `p1-<tag>`, `p2-<tag>`…, with one new tag of four random characters per launch: a name is never used twice. Brief: "Use the `postuler` skill as worker `pX-<tag>`, target M applications", plus Regis's own words. Give no candidate and no offer: the server spreads them.
3. Tell Regis in French, in three lines: the sessions are running; they work in his Google Chrome, each in its own tab group, so Chrome must stay open; he only has to step in for the CAPTCHAs and passwords a session lists, in that session's tabs. Do not poll them.

## Worker

Your name goes in `--worker`. Without one, make it up: `w-` and four random characters. If `portal-next` says you hold an offer you never took, another session has your name: make up a new one and leave that offer alone.

Work in Regis's Google Chrome with the Claude in Chrome tools (`mcp__claude-in-chrome__*`), not in the built-in browser: he follows the work there. Load them in one ToolSearch call and open your own tabs. Before you take the first offer, check that Chrome answers; if it does not, tell him to open Chrome with the Claude extension and stop. Never switch to the built-in browser on your own.

If Chrome stops answering later, or your tab group is gone, take no new offer. Run `portal-wait` on the offer you hold, with a note that says whether it was already sent and that the form has to be filled again. Then stop and report that offer and every parked one whose tab is lost, so nobody looks for forms that no longer exist.

Chrome's cookies and sign-ins are shared with the other sessions and with Regis: never clear them, never sign out. A portal can therefore open with another candidate's account or draft: if the name on the page is not your candidate's, change nothing there and park the offer.

The page does not always show whose account it is: with the shared mailbox, some portals only ask for a code, and the code opens the profile of the candidate who used that address first. Whenever a portal sends a code or a link by e-mail, name the candidate in the `portal-wait` note and in your report, and ask Regis to compare it with the name in the mail. If the mail greets someone else, nobody enters the code or clicks the link. Once the portal is open, check the profile's name again before you fill anything.

Close each tab as soon as you no longer need it: an ad you have read, an employer's site, an offer skipped or given to the bot, an application sent and recorded. Only the form you are filling and your parked tabs stay open, so Regis finds the CAPTCHAs at once. Close only the tabs you opened, never one of Regis's or one you are unsure about.

Repeat until M applications are sent or the queue is empty. Do not stop to report between two offers.

1. **Take**: `ausbildung-bot portal-next --worker <you>` (give the call 5 minutes). It prints the candidate, the link, the ad and the letter. The candidate changes from one offer to the next. On `MORE TO CHECK`, run it again; the queue is empty only on `QUEUE FINISHED`.
2. **Judge** the ad in one read. Out: residence permit or recognition (Anerkennung) wanted before applying, no applicants from abroad, German level above the candidate's, post only, clearly the same place as a "maybe the same" warning. Then `portal-skip --candidate <id> --refnr <ref> --reason "<short>"`, with `--everyone` when the reason does not depend on the candidate, and back to 1.
   - E-mail only: put it in a YAML, with the employer's name exactly as `portal-next` printed it (the reservation goes by that name), copy it to the server and run `import-priority --candidate <id> <file> --approve`. Read the letter at the path it prints (and `email.txt` beside it): it is written as an « Initiativbewerbung » with the template's own start date, so correct the subject and the start date to match the ad. Only then `portal-skip --reason "given to the bot"`: the bot sends nothing to this employer while you hold the reservation, and the skip lets it go.
   - Contact hidden behind the job board's CAPTCHA: look for the form on the employer's own site first.
3. **Letter**: every sentence must be true for this ad (housing, start date, occupation) and sound like a person: never a job-board reference number, in a letter or in a message field. If one is wrong, correct the file named in « Letter to correct » (never the copy inside `upload/`, which is thrown away) and run `portal-prepare --candidate <id> --refnr <ref>`. Check the new `upload/letter.txt` before copying the files.
4. **Files**: copy the upload folder to `output/portal/<candidate>-<refnr>/` (ignored by git): `ssh … "sudo tar -C <folder> -cf - ." | tar -xf - -C <local folder>`.
5. **Fill**: facts come only from the candidate's profile (`candidates/<id>.yaml` on the server), documents and `candidats.md`. Never invent or guess one. Set fields together with one script or batch when the portal allows it, then upload with `file_upload`.
6. **Read back** the whole form before sending: name, e-mail, birth date and files are those of the CANDIDATE printed in step 1, and the offer is the right one. Portals that read the CV overwrite fields.
7. **Hold**: `portal-hold --worker <you> --candidate <id> --refnr <ref>`. Send only if it answers `OK to send`. Otherwise close the tab without sending and go back to 1. Do this before every send, parked forms included.
8. **Send**, wait for the confirmation, and at once `portal-done --candidate <id> --refnr <ref> --url <form> [--contact <e-mail shown>]`. No confirmation seen: do not send again, park it.

Submitting a clean form needs no further OK (Regis, 2026-12-21). Optional consents (newsletter, talent pool) stay unticked.

### Park, do not wait

A CAPTCHA, a password, a code, an account to create, or a required fact you do not have is for Regis. Leave the tab open, filled as far as possible, run `portal-wait --candidate <id> --refnr <ref> --note "<what he has to do>"`, and take the next offer at once.

- After each application, look at your parked tabs: when a CAPTCHA is solved, check the form again, run `portal-hold`, send it and run `portal-done`. If the token expired, refill and tell him it must be solved within minutes.
- A parked offer stays reserved until `portal-done` or `portal-skip`: close every one you give up.
- At 5 parked tabs, stop taking offers and report.

### Report

At the end, in French: sent (candidate → employer), given to the bot, and the parked tabs with what Regis has to do in each. When he answers that it is done, finish those tabs, then go on if the target is not reached. Add only NEW portal traps to `portails.md`, one line each; the server already records what was sent and skipped.
