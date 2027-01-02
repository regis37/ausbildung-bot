# Project progress

Architecture: [ARCHITECTURE.md](ARCHITECTURE.md). Each step has its own `step-N-…` branch, merged into `main` once the tests pass and the bot runs.

| # | Step | Branch | State |
|---|---|---|---|
| 0 | Storage layer (no change in behaviour) | `step-0-storage` | ✅ merged |
| 1 | SQLite and import of the existing data | `step-1-sqlite` | ✅ merged |
| 2 | Accounts, approval by the admin, access rights, read-only dashboard | `step-2-web-auth` | ✅ merged |
| 3 | Server: HTTPS, the worker replaces the Task Scheduler | `step-3-deploy` | ✅ in production |
| 4 | Candidate management: encrypted mailbox, document upload, forward address | `step-4-candidates` | ✅ in production |
| 5 | Forwarding replies and tracking outcomes | `step-5-replies` | ✅ in production |
| 6 | Priority list reviewed before sending, better letters | `step-6-priority` | ✅ in production |
| 7 | New design (Claude Design mockups), app in French | `step-7-design` | ✅ in production |
| 8 | Mailbox shared between several candidates | `step-8-shared-mailbox` | ✅ in production |

Postponed: AI for the letters, React, Postgres, payments.

## Step 0: storage layer

Goal: the business code no longer reads or writes the state files directly. It goes through `storage.current()`, so step 1 can plug in SQLite without touching the rest.

- [x] Plan and architecture documents
- [x] `ausbildung_bot/storage/`: interface + `FileStorage` (the same files as before)
- [x] `auto`, `applications`, `replies`, `sent`, `letters` and the CLI go through the storage
- [x] Tests (a temporary storage per test): 84 tests OK
- [x] Check: old and new code in dry-run on two copies of the real data → the same 8 applications, identical letters, statuses and history
- [x] Merged into `main` (no sending in progress; the bot reads the real data through the storage)

What stays in files: documents, letters, PDFs, e-mails (`letters/`, `documents/`), logs, Excel reports. Passwords stay in `.env` until step 4.

## Step 1: SQLite

Goal: the same behaviour, but the state (history, application status, pause, alerts, seen replies) lives in a `data/bot.db` database that a web app and a worker can read at the same time.

- [x] `SqliteStorage`, same interface as `FileStorage`, picked automatically as soon as `data/bot.db` exists
- [x] All tests run on both backends (171 tests)
- [x] `migrate` command (once; refuses to run during a sending run) and `set-status` (replaces editing `status.json` by hand)
- [x] Check on a copy of the real data: identical state after migration, the same offers chosen in the same order, the same `sent` list
- [x] Merged into `main`
- [x] `migrate` run on the real data on 16.11 at 21:28 (backup in `data-backup-2026-11-16-before-migrate/`, database identical to the files)
- [ ] Check the 08:30 run of 17.11 in `data/auto.log` (first run on SQLite)

Still in files: the `candidates/*.yaml` profiles and the letter templates (moved in step 4, with candidate management in the app), documents, letters, PDFs and e-mails.

## Step 2: accounts and dashboard

Goal: everyone opens the app in their browser and sees their candidates; the admin sees everything and approves new accounts.

- [x] Accounts (`services/users.py`): passwords hashed with scrypt + salt, server-side sessions (revocable, expire after 14 days), sign-up pending until approved
- [x] Access rights (`services/access.py`): the admin sees everything; a member sees their candidates; a "sees all" right can be granted; `created_by` and owner shown; checked on the server at every request
- [x] Audit log (`services/audit.py`) shown on the Admin page
- [x] FastAPI + Jinja2 app: sign-in, sign-up, waiting page, dashboard, candidate page (sent applications, replies, log), Admin page (accounts, owners, log)
- [x] Security: CSRF on every signed-in form, rate limit on sign-in/sign-up, HttpOnly/SameSite cookie, the admin cannot deactivate themselves, an unauthorized candidate returns 404
- [x] `create-admin` and `web` commands; `AUSBILDUNG_BOT_ROOT` variable to separate code and data (Docker)
- [x] 183 tests; tried in the browser on a copy of the real data
- [x] Merged into `main`
- [ ] **For Regis**: `python -m ausbildung_bot create-admin --email … --name …`, then `python -m ausbildung_bot web` and open <http://127.0.0.1:8000>

Postponed: an e-mail to the admin when someone signs up (needs an "application" mailbox, step 3); the badge on the Admin menu replaces it for now.

## Step 3: server

Free Oracle Cloud server (Ubuntu 22.04, 1 GB RAM) that already hosts the SSH portfolio (port 22). Choice: no Docker (too heavy for 1 GB), a Python venv + hardened systemd services + Caddy. Detailed explanations, for learning and for job interviews: `docs/etape-3-deploiement.pdf`.

- [x] Read-only inspection (portfolio on 22, SSH on 2222, no swap, fwupd 165 MB)
- [x] Code ready for Linux: `config/` stays with the code, data in `AUSBILDUNG_BOT_ROOT`, Berlin time, `backup` command, real IP behind the proxy
- [x] Server prepared: 31 updates + new kernel, 2 GB swap, fwupd stopped, Python venv, Caddy, iptables 80/443 (reboot OK, portfolio back)
- [x] App installed: `ausbildung` account, `/opt` (code) + `/srv` (private data), web service, daily backup tested, one-command deploy (`scripts/deploy.ps1`) replayed 3 times
- [x] Sending timer installed but **disabled** (no double sending)
- [x] Ports 80/443 opened in the Oracle Security List (by Regis)
- [x] HTTPS online: https://candidatures.regisafack.duckdns.org (Let's Encrypt, valid until 15.02.2027, renewed automatically), security headers, port 8000 closed from the Internet
- [x] Switch-over on 17.11 at 13:10: PC paused, consistent copy of the database + profiles, templates, documents, letters (664 MB) + `.env` (600), server fingerprint identical to the PC, SMTP and IMAP OK for both mailboxes, `resume` on the server, timer enabled (first server run at 15:30)
- [x] Admin account already there (copied with the database)
- [x] 15:30 run checked (see step 4)
- [x] Windows task "ausbildung-bot auto" deleted on 17.11 (the PC also stays paused, to be safe)

## Step 4: candidate management

Explanations for learning and for job interviews: `docs/etape-4-candidats.pdf`.

- [x] 4a: create (the creator becomes the owner), edit (atomic write, `cv` part kept), turn on only when everything is ready, delete (admin, by typing the id again; erases everything)
- [x] 4b: encrypted app password (Fernet, key in `/etc/ausbildung-bot`, outside the backups), never shown again, rate-limited test button, forward address stored (used in step 5)
- [x] 4c: uploaded documents checked (PDF, 10 MB), renamed by the convention (`01_…`, `02a_…`/`02b_…`), order, replace, delete, CV photo
- [x] 4d: editable letter template with a preview; the preview reproduces, character for character, the 52 letters sent with the current template
- [x] 206 tests; tried in the browser on a copy of the real data
- [x] Deployed on 17.11 at 14:03 with Regis's OK: master key created, passwords imported and encrypted (decryption identical to `.env`, checked without showing them), **`MAIL_PASSWORD_` lines removed from the server's `.env`**, `check-mail` OK for both mailboxes from the encrypted database alone
- [x] 15:30 run checked (first on the server, first with encrypted passwords): 4 sent, 0 errors; quota of 10 per candidate reached for the day

## Step 5: employer replies

Explanations for learning and for job interviews: `docs/etape-5-reponses.pdf`.

- [x] 5a: rule-based classification (invitation, rejection, acknowledgement, out of office, other) from the subject, the text without the quote of our letter, and the auto-reply headers; log of every reply
- [x] 5b: each useful reply is forwarded once (original attached) to the candidate's forward address and notified to `ALERT_TO`, even after an outage; out-of-office replies are only logged
- [x] 5c: outcome of each application (interview, rejected, offer, accepted, withdrawn) suggested from the replies, changeable by hand; automatic replies no longer count; type and outcome columns in the Excel file
- [x] `classify-replies` (and `--fetch`, read-only on the mailboxes) to classify the 15 replies received before; tried on a copy of the real data: Anna goes from 11 "replies" to 6 real replies
- [x] 237 tests
- [x] Deployed on 17.11 (Regis's OK); `classify-replies --fetch` on the 15 real replies. Checking by hand found 2 errors and then 1 regression, fixed and tested before the last deploy: **7 rejections, 6 acknowledgements, 2 to handle by hand** (Würzburg: apply on the online portal; Krefeld: missing documents), no invitation yet
- [x] Forward address set for both candidates (Regis's Yahoo address), on 17.11
- [x] 20:00 run checked on 17.11 (first with forwarding on): quota reached for both, so nothing sent; replies fetched without errors, no new reply; service ended successfully; site, Caddy and portfolio up
- [x] Day of 18.11 checked: 20 sent (10 per candidate), 0 errors; first real forward (acknowledgement from Meiser for Max) forwarded and notified once only; 03:15 backup done

## Step 6: priority list

Goal: employers picked by hand (where other Cameroonians were taken) come before the Jobbörse offers, with letters reviewed by a person before sending.

- [x] "Priority list" block on the candidate page: add, order (↑ ↓), state of each employer
- [x] Each letter is a draft: review page (letter + e-mail text editable, full PDF to open), "Save and approve" button; any change puts it back to draft
- [x] The bot first sends the approved drafts, in order, then fills up with normal offers, within the limit of 10 per day; without an approved draft nothing changes
- [x] Employers without an e-mail address (online portal): "apply on their website", PDF ready to upload, "applied by hand" button
- [x] No duplicates: a warning when someone already applied to that address or employer; the list's addresses are reserved (the bot does not take them from an ad)
- [x] Better letters for everyone: unsolicited application letter (without "Referenznummer"), a sentence specific to each employer, short e-mail with the letter as a PDF (instead of the whole letter in the e-mail), run times shifted at random by up to 20 minutes
- [x] Tried on a copy of the data: 11 employers imported for Anna, 11 valid letters, dry run: 2 priority letters first, then 2 normal offers, nothing sent
- [x] 262 tests
- [x] Deployed on the evening of 18.11 (Regis's OK); new templates for Anna and Max installed after a test on their last 12 real offers (old version kept as `.yaml.bak`); list imported: 10 drafts + Koblenz (portal); next run shifted at random (08:42 on 19.11)
- [x] Commands run by hand on the server now create private files, like the services (umask 027)
- [ ] Regis: review and approve the 10 drafts in the app; apply by hand on the Koblenz portal with the PDF
- [x] Explanation PDF: `docs/etape-6-priorite.pdf`
- [x] 18.11: Mia created in the app (real test). 15 s delay then "unreachable": Caddy offered HTTP/3 (UDP 443), which firewalls block; HTTP/3 turned off (`Alt-Svc: clear`). Form sent twice: opens the existing profile. The start date must be in the future. Deployed (Regis's OK)
- [x] Mia's letter template installed (taken from her CV, tested on 12 real offers)
- [x] Mia: date (2027-08-01), town and documents (CV, Abitur + 3 translated internship certificates, B2); letter template completed with the facts from her certificates; letter and PDF (8 pages) checked
- [ ] Mia: check the phone number of the profile; mailbox to create (app password), then test and "Turn on"
- [x] Mia: priority list imported (10 drafts, the same homes as Anna without Koblenz)
- [x] 20.11: the dashboard seemed stuck on 18.11: it was a tab restored from the browser cache. Pages are never cached any more, and the dashboard shows when it was loaded. Deployed
- [x] 20.11: every reply arrived twice (forward + notification to the same Yahoo address): a single e-mail when both addresses are the same. Automatic acknowledgements are no longer forwarded (visible in the app). Deployed, `main` pushed to GitHub

## Step 7: new design

Mockups: Claude Design canvas "ausbildung-bot – maquettes" (dashboard, candidate page, review, phone), approved on 20.11.

- [x] Shared style: colours, buttons, state labels (with a word, not only a colour), cards; no external font (no visitor data sent to Google)
- [x] Dashboard: "To do" block (drafts, portals, replies to handle, blocked candidates), cards with figures and a bar for the day, readable activity (only the candidates the member can see)
- [x] Candidate page: header, 4 figures, tabs (Priority, Applications, Replies, Documents), "Ready to apply" panel, mailbox, letter template
- [x] Review: the letter shown as a page, sending and the approve button on the right
- [x] The whole app in French, error messages included; on a phone, tables become cards
- [x] 271 tests; checked in the browser on the copy of the data (computer and phone)
- [x] 3 languages: French, English, German. FR · EN · DE button at the top right (choice kept in a cookie), otherwise the browser's language. A test checks that every text has its translation; 279 tests
- [x] Deployed on 20.11 (Regis's OK); pages rendered on the real data in the 3 languages before approving
- [x] Explanation PDF: `docs/etape-7-design.pdf`

## Maintenance

- [x] 23.11: the app moves to **https://candidatures.registsafack.duckdns.org** (DuckDNS name without the typo, new Let's Encrypt certificate); the old regisafack address redirects to the new one and keeps the page. The regisafack name stays reserved in DuckDNS. SSH: `ssh -p 2222 -i …\oracle.key ubuntu@registsafack.duckdns.org`
- [x] 23.11: Caritas in Bavaria for Anna (a collaborator's idea). Most Bavarian Caritas homes only take applications through a portal or by phone: 7 e-mail contacts checked (Augsburg, Donaustauf, 2 Caritas schools in München, Dachau, 2 homes in Würzburg), approved without review at Regis's request; 5 portals to do by hand (München, Regensburg, Eichstätt, Bamberg, Passau). At most 5 priority letters per day, the rest for normal offers. To redo for Mia once her mailbox exists
- [x] 26.11: reply sorting fixed (invitation or conditional rejection = "to read", "anderweitig" only in "anderweitig vergeben/besetzt", delivery failures = "to read"), tested on the 43 stored replies then deployed; 4 replies reclassified (Caritas school München, Krefeld, Cellitinnen, Christophorus failure)

## Step 8: shared mailbox

Explanations: `docs/etape-8-boite-partagee.pdf`.

- [x] Replies matched to the exact e-mail (Message-ID taken from In-Reply-To / References, or quoted in a delivery failure); in a shared mailbox, an unmatched reply is kept only if it names the candidate
- [x] Never two candidates of the same mailbox at the same employer (priority letters blocked with a note); at most 30 sends per day for the mailbox
- [x] The app shows "Mailbox shared with …"
- [x] 303 tests; dry run on the real mailboxes of Anna and Max (no regression, 2 matches fixed, 4 old delivery failures recognised); deployed on 26.11 (Regis's OK)
- [ ] For each new candidate: put the shared address and the same app password in their profile

## Log

- **2026-11-16**: architecture approved (team + account approval by the admin, VPS, YAML templates, no AI for now). Step 0 starts.
- **2026-11-16**: step 0 merged into `main`. Tomorrow's 08:30 run will be the first with the new code: check `data/auto.log`.
- **2026-11-16**: step 1 merged into `main`. The real data was migrated the same evening: the bot runs on `data/bot.db`.
- **2026-11-16**: step 2 merged into `main`. The app runs locally; no account created yet on the real database.
- **2026-11-17**: first real run on SQLite at 08:30 (8 sent, 0 errors). Admin account created. Server prepared and app installed. Switch-over at 13:10: **the server sends, the PC is paused for good.**
- **2026-11-17**: step 4 in production at 14:03. No plain-text password left on the server.
- **2026-11-17**: step 5 in production. The 15 existing replies are classified; 2 need action (Würzburg, Krefeld).
- **2026-12-01**: letter templates of Anna and Max fixed (false mentions of "accommodation" and "family business" triggered by "Wohnraumlüftung", "Fachhandwerksbetrieb", "Wohnheim für Menschen mit Behinderung"; "beglaubigte Übersetzung" removed; interview "am einfachsten online" instead of "nur online"), dry run on 375 offers. Limit raised to 20 sends per day and per candidate (6 per run); 40 if no mailbox is blocked by 08.12.
- **2026-12-01**: forwarded replies readable in Yahoo: the employer's text is decoded in the body, their files are attached as files and the full original as `original-message.eml` (Yahoo showed the attached e-mail as raw quoted-printable, with `=C3=BC` and broken lines).
- **2026-12-02**: the dashboard shows the real daily limit (read from `config/automation.yaml`; it was hard-coded to 10). Clean-up of Anna's to-dos: 3 Caritas priority letters removed (München, Eichstätt, Passau), 9 replies settled (delivery failures, Helios and BayWa redone on their portal, München → removed; FIMAG → rejected). 2 real actions left: Rems-Murr-Kliniken and CAB Caritas Augsburg ask for an application on their portal.
- **2026-12-03**: Clara's mailbox: the stored password (23 letters) is not a Gmail app password (16 letters); 199 refused logins since 28.11, automatic sending turned off on 02.12. The bot now stops a candidate's run at the first refused login; the app refuses a Gmail/Yahoo password that does not have 16 letters and only turns automatic sending on after a successful login test. Left to do by her contact person: create Clara's app password.
- **2026-12-08**: shared mailbox `ausbildungsbewerbung.de@gmail.com` in service for new candidates. Lea Sophie Becker and Jonas Peter Schmidt created (documents, generated CVs, adapted letter templates, e-mail = full letter). The shared mailbox starts at 10 sends per day in total (`max_per_mailbox_per_day`), to raise towards 30 if Gmail blocks nothing.
- **2026-12-08**: TRP Bau (Max) asks him to come to Germany with an Ausbildung search visa for an interview and a trial week: this is not an invitation. A reply that asks for a visa or a trip first is now classified "to read" (dry run on 122 replies: 2 changes, both right). Reply sent to TRP Bau in the thread to ask for a video interview first.
- **2026-12-08**: the app has its icon in the browser tab (blue-green "ab" square, like the logo): `/favicon.svg`, `/favicon.ico` and `/apple-touch-icon.png`, public and cached for 7 days.
- **2026-12-08**: **Settings** page for admins: sends per day and per candidate, total of a shared mailbox, priority letters per day, minimum score, maximum offer age, alert after X days without sending, and pause / resume of sending. Values changed in the app are stored in the database (`run_state`, key `setting:…`), take precedence over `config/automation.yaml`, count from the next run and are written to the audit log. Sends per run grow by themselves with the daily limit. Shared mailbox cards show the mailbox total.
- **2026-12-09**: the shared mailbox is split fairly: each candidate gets at most their share of the daily total (10 for 3 → 4 each); otherwise Jonas and Lea took everything and Mia sent nothing. HTML e-mails ("f&uuml;r", "&nbsp;") are decoded before classifying, and "bitten Sie um Geduld" / "sobald wir Neuigkeiten" count as acknowledgements (dry run on 131 replies: 4 changes, all right).
- **2026-12-10**: `CLAUDE.md` added (versioned technical index). The private notes (server, candidates, portals, decisions) are in Claude's memory folder for this project, outside git. One conversation per topic to save tokens.
- **2026-12-10**: `CLAUDE.md` now asks to record each decision in the memory notes, and to fix the old one when a new one replaces it (no contradicting rows). The summaries of past sessions are merged into those notes, plus a "traps" note.
- **2026-12-10**: "la Stelle mit einer anderen Person / einem anderen Bewerber zu besetzen" (FIMAG) now counts as a rejection (dry run on 136 replies: 1 change, right).
- **2026-12-10**: "Zu unserem Bedauern" and "keine Einsatzmöglichkeit" (Uniklinik Heidelberg) now count as a rejection (dry run on 136 replies: 1 change, right).
- **2026-12-10**: a profile can have `extra_occupations` (a list of {search, match}): occupations on top of those of the domain, for that candidate only. Anna has Pflegefachassistenz, Pflegeassistenz, Altenpflegehilfe and Gesundheits- und Krankenpflegehilfe there (her letter template is adapted). Settings: maximum offer age 180 days (instead of 90) and minimum score 40 (instead of 50), for all candidates. Looking for the e-mail address on the employer's website was tested and dropped (40 employers: no application address, mostly info@ ones or those of job sites).
- **2026-12-11**: applications on employer portals (offers without an e-mail), done with Claude in the browser. `portal-queue` lists the offers (one per employer, best first, with a warning when an employer with a similar name was already contacted). `portal-prepare` writes the letter and the files to send (full PDF, letter alone, each document alone). `portal-done` records the application: state "portal", apart from "sent" so it does not use up the daily e-mail limit. The employer counts as contacted, and its replies are matched by the contact address or the portal's domain.
- **2026-12-11**: the optional sentences of the letters (accommodation, applications from abroad, Praxisanleitung…) are only written when the ad really states it: not denied ("leider keine Wohnmöglichkeit"), not a heading of a list of papers to provide ("Bewerber aus dem Ausland: – Aufenthaltstitel"), not a residence permit requirement. Dry run on ~800 sent letters: 6 wrong sentences found, including "KEINE Anfragen aus dem AUSLAND!". "Azubiwohnbereich" (a care unit) no longer counts as accommodation (score and 5 templates on the server). A residence permit required as a document ("– Aufenthaltstitel für Deutschland", "Arbeits- und Aufenthaltserlaubnis") costs 60 points. `portal-queue` reads the best offers again and rescores them with the current rules before showing them (a removed offer becomes "unavailable"; one that now shows an e-mail is left to the bot).
- **2026-12-11**: preparation of the next portal session. `portal-queue` drops any offer with a penalty of -45 or worse (residence permit required, no visa support), even if bonuses push it up. The "applications from abroad" sentence is no longer written when the ad mentions foreigners in a condition ("Nachweis eines gleichwertigen Schulabschlusses … (für ausländische Bewerber)"): dry run on 780 letters, only the Nordhausen one changes. New `portal-email` command: when the Jobbörse CAPTCHA shows the employer's e-mail, it puts the address and the salutation ("Sehr geehrter Herr Köhn,") into the application, shows the letter, and sends it with `--send` through the bot's usual path. `deploy.ps1` deploys main as it is on GitHub, without a `git pull` first, refuses if unpushed commits are left, and then updates the local folder.
- **2026-12-14**: reply sorting. An e-mail whose encoding is declared only in the HTML ("<meta charset=utf-8>", the case of Lebenshilfe Bad Dürkheim) is read as UTF-8: before, the "ü" became unreadable and "Leider müssen" was no longer recognised as a rejection. "Anderweitige Anhänge können nicht berücksichtigt werden" (a sentence about attachments) no longer counts as a rejection (Aatalklinik). Dry run on the server's 173 replies: only the Aatalklinik one changes.
- **2026-12-15**: offer sorting. "Bitte keine Bewerbungen aus dem Ausland", "fester Wohnsitz in Deutschland" and "Nicht-EU-Staaten: Aufenthaltserlaubnis mit Arbeitserlaubnis" cost 60 points (the offer leaves `portal-queue` and falls under the minimum score). "Vorpraktikum" and "gültiger Führerschein" cost 10 points. The "applications from abroad" sentence is no longer written when the ad says "bei/für Bewerber(n) aus dem Ausland: …" (a list of conditions). Dry run on the 1,029 ads behind the server's letters: 4 offers excluded (DRK Limbach, 2 Aragon, one "KEINE Anfragen aus dem AUSLAND"), 7 fewer wrong "abroad" sentences, 14 Vorpraktikum. First portal batch of 15.12: Anna's 5 best offers all had a flaw.
- **2026-12-15**: letter templates on the server (Anna, Mia, Jonas, Lea; copies `.bak-20261215`): the "Psychiatr|Psychosomat" rule now only looks at the title and the employer (`scope: title`). Every general nursing training has a mandatory psychiatry placement, so almost every ad quoted the word (Mobile Hilfe Kuchen: 120 h). Dry run on the 29 letters that had this paragraph: it stays for the Psychiatrische Klinik and Rodewisch; the others take the "elderly people" or "hospital" paragraph.
- **2026-12-15**: offer sorting, continued. Also costing 60 points: "aktueller Aufenthaltstitel", "Aufenthalts- und Arbeitserlaubnis", "Aufenthaltsgenehmigung beizulegen" and "die Bewerbung erst einzureichen, wenn" (recognition required before applying). Found while reading Anna's next 6 offers: only Klinik Eichstätt (Altmühltal) was clean. Dry run on the 1,029 ads behind the letters: 1 change, right ("gültige Aufenthalts- und Arbeitserlaubnis").
- **2026-12-15**: the "applications from abroad" sentence is not written either for "Wenn Du aus dem Ausland kommst, benötigen wir zusätzlich:" or "Bei Auszubildenden aus dem Ausland sind B1-Kenntnisse erwünscht" (a condition, not a welcome). Dry run on the 1,033 ads behind the letters: 3 changes, all right (Uniklinikum Dresden, Caritas Kinzigtal, a third "Wenn Du Dich aus dem Ausland bewerben möchtest, benötigst Du…").
- **2026-12-15**: an e-mail address glued to the next word in an ad ("info@pflegedienst-hassel.deExterner", Pflegedienst Hassel) no longer takes that word along: the extension stops before the capital letter. Anna's application of 08.12 had gone to "…deexterner" (domain not found).
- **2026-12-15**: before each send (offers and priority letters), the bot checks that the address's domain receives mail (MX record, else A/AAAA). If it clearly does not, the application is skipped (priority letter: error "the address's domain does not receive mail"); if DNS does not answer, it is sent anyway. New dependency `dnspython`. Checked: pflegedienst-hassel.de yes, …deexterner no. From now on we deploy once per finished task, not after each commit.
- **2026-12-15**: shared mailbox: a reply is no longer matched to the wrong candidate when two candidates wrote to the same employer (Asklepios, 14.12: Lübben's reply to Lea was also stored for Jonas, who had written to Stadtroda). A reply whose headers point to another candidate's e-mail in the same mailbox is ignored; matching by domain alone only counts if the reply names the candidate. Dry run on the server's 178 replies: no shared-mailbox reply was matched by domain alone (the Asklepios case had been fixed by hand), so no change.
- **2026-12-16**: "we cannot offer you a matching place" ("keinen entsprechenden Platz anbieten", Caritas St. Anna Haus for Lea) is classified as a rejection. Dry run on the server's 198 replies: only this one changes (other → rejection).
- **2026-12-16**: the received time of a reply is converted to local time (Berlin), like the sent time. Before, the sender's time zone was kept: Google's undelivered-mail notices (-0800) seemed to arrive 9 h before the send, Outlook replies (+0000) one hour too early. Replies already stored are not fixed.
- **2026-12-16**: two new domains: "Refrigeration and air conditioning" (`cooling`: Mechatroniker/in – Kältetechnik, Anlagenmechaniker/in SHK) and "Cooking" (`cooking`: Koch/Köchin, Fachkraft – Küche), with their scoring keywords. The candidate form shows the domains in French. Shared mailbox: each candidate's share is computed among those who really send (automatic sending on); Clara (automatic sending off) no longer takes a share.
- **2026-12-18**: on a phone, a candidate's Replies tab is no longer squeezed into a narrow column on the left: the stacked table kept its fixed column widths (120 px). Stacked tables now ignore those widths and use the full width of the screen.
- **2026-12-18**: the bot also reads the spam folder ("[Gmail]/Spam", "Bulk" at Yahoo) besides the inbox; in spam it only keeps e-mails matched to an application (on 17.12, a bounce for Jonas was only in spam).
- **2026-12-21**: in an HTML e-mail, the `<style>` block (and `<head>`, `<script>`, comments) is removed before reading the text. rexx e-mails (Alexianer, Bethesda, MUL Cottbus) started with CSS that filled the 700-character snippet: the "Leider…" was not read and the rejection was classified "other". Dry run on the server's 246 replies: 4 change, all other → rejection. Replies already stored are not fixed.
- **2026-12-21**: groundwork for deploying from GitHub Actions (step 3 of 7). New server account `deploy`, set up once by hand with `deploy/setup-deploy-user.sh`: it can only run a root script that stays fixed on the server, `/usr/local/sbin/ausbildung-deploy` (`deploy`, `rollback`, `status`). The script receives the archive, refuses links and paths outside its folder, installs packages from wheels only and never as root, swaps the code, and goes back to the previous version by itself if the app does not answer. It touches neither Caddy nor systemd. `install.sh` also installs the packages as `deploy` once that account exists. Nothing installed on the server yet.
- **2026-12-21**: continuous integration (step 5 of 7): GitHub Actions runs the tests (Python 3.10, like the server) on every push and every PR (`.github/workflows/ci.yml`). The result shows as green or red on each commit.
- **2026-12-21**: automatic deploy (step 6 of 7). A push or merge to `main` runs the tests and, if they pass, deploys to the server through the `deploy` account (`.github/workflows/deploy.yml`). A push to another branch only runs the tests. If an automatic sending run is in progress, the deploy waits for it to finish (up to one hour). The run summary lists the deployed commits and the new lines of this file. "Run workflow" button in the Actions tab: deploy again, roll back (`rollback`) or show the state (`status`).
- **2026-12-21**: two guides at the root of the repository. `CONTRIBUTING.md` explains how to install the project, run it locally without sending anything and ship a change (a branch, a line in this file, a merge to `main` that deploys). `GITHUB-ACTIONS.md` explains the automatic tests and deploys, and how to change them: pause the deploy, add an approval, replace the key, roll back.
- **2026-12-21**: the project is licensed under the AGPL-3.0 (`LICENSE` file with the official text, notice in the README): anyone may reuse and change the code, but a changed version offered as an online service must publish its code. In `.env.example`, the names of two candidates are replaced by example names (`MUSTERMANN_MAX`, `MUSTER_ANNA`).
- **2026-12-21**: the repository is public, so no real candidate name is left in it: README, tests, guides, comments and this file use example names (Anna Muster, Max Mustermann, Lea Becker, Jonas Schmidt, Mia, Clara). The guides `CONTRIBUTING.md` and `GITHUB-ACTIONS.md` are now in English. `CLAUDE.md` adds two rules: no personal data in the repository, and every file in English (except the UI).
- **2026-12-21**: this change log is now in English, like every other file of the repository.
- **2026-12-22**: several Claude sessions can apply on portals at the same time. `portal-next --worker <name>` reserves one employer (table `portal_claims`), reads the ad again, writes the letter and prints everything; the candidate with the fewest portal applications of the last day comes first. `portal-wait` keeps a form that needs a person (CAPTCHA), `portal-skip` rules an offer out for good, `portal-claims` shows who is where. `portal-hold` confirms the reservation right before a form is sent. The bot leaves reserved employers alone, for priority e-mails too, and reserves an employer itself while it writes to it. Checking an offer no longer overwrites what another process just recorded. New skill `/postuler`: `/postuler 5` starts five sessions.
- **2026-12-22**: the `/postuler` launcher now tells Regis that the sessions work in the browser built into the Claude app, not in his Chrome, and where to watch them.
- **2026-12-22**: `portal-next` no longer offers an ad the bot already handled through a priority list. It compared employer names only, and a list often spells them differently from the ad ("KLIMOS GmbH", "Fa. KLIMOS GmbH"); the ad behind the link of the list now counts too, for every candidate. `portal-hold` also checks this again right before sending, even when the reservation is still valid.
- **2026-12-22**: the `/postuler` workers close each browser tab as soon as they no longer need it, so only the forms waiting for a person stay open.
- **2026-12-22**: the `/postuler` workers now apply in Regis's Google Chrome (Claude in Chrome), each in its own tab group, instead of the browser built into the Claude app: he follows the work more easily there. No session starts if Chrome does not answer, and a worker that loses Chrome reports the forms that are gone. When a portal opens with another candidate's account, or its code mail greets another candidate, nothing is filled in or confirmed there.
- **2026-12-22**: a push to `main` that changes only files the server does not use (docs, `.github/`, `scripts/`…) no longer runs a deploy; the list is `paths-ignore` in `deploy.yml`. The `/postuler` skill left the repository: everyone keeps their own outside git, and `docs/examples/postuler-skill.md` is a model to start from.
- **2026-12-22**: replies are sorted better. A standard notice about the measles certificate ("Hospitation") or our own text sent back by a web form ("Videogespräch") is no longer an invitation, three more rejection wordings are recognised, and most plain receipts are now "acknowledgement" instead of "other". A mail that also asks for something (confirm a link, fill in a form, apply on the portal) always stays "other", even when the request is below the stored 700 characters, because acknowledgements are not forwarded. Dry run on the server's 329 replies: 2 invitations → acknowledgement, 3 other → rejection. Replies already stored are not changed.
- **2026-12-22**: repair of the change above, found by its review: the wider receipt wording could hide an offer, an invitation or a request, and acknowledgements are not forwarded. A mail is now an acknowledgement only if its first 4,000 characters (not 700) hold no offer, request, question or problem with the documents; in doubt it stays "other" and is forwarded. The small print about travel costs and data deletion counts neither as an invitation nor as a rejection. `classify-replies --fetch` follows the same rule (`classify_long`). Dry run on the full mails since 1 December.
- **2026-12-22**: simpler again: the wider receipt wording of the two changes above is taken back, because every list of exceptions still let some offers and requests through, and acknowledgements are not forwarded. Only the short list of receipt wordings from before counts; a receipt in other words is "other" and is forwarded. Text below the first 700 characters can only turn a receipt into "other", never set a rejection or an interview. The fixes for the false invitations and the missed rejections stay.
- **2026-12-22**: small repairs of the reply rules after a review. "Apply only on our portal", "fill in the form" and a request in a sentence with "versehentlich" or "Spam" stay "other" and are forwarded. The standard notices about deleting data after a rejection and about unpaid travel costs no longer set a rejection or an interview.
- **2026-12-27**: the modules of the package are sorted into layers (`core`, `integrations`, `storage`, `services`, `worker`, `web`), with no change in behaviour; commands, settings and data stay the same. `api.py` is now `integrations/jobboard.py`, and the letter checks left `writer.py` for `core/letter_checks.py`. `tests/test_layers.py` checks which layer may import which.
- **2026-12-27**: English is now the source language of the interface and the default when the browser asks for none of the three; French and German come from `web/i18n_catalog.py`. A priority list note stored in French before this change is still translated. Messages that hold a name or a number (a duplicate employer, a setting out of range) exist only in English, as they existed only in French before. The six step guides in `docs/` are in English too.
- **2026-12-27**: GitHub checks the code with Ruff before the tests (`ruff.toml`: real mistakes, import order, functions too tangled to follow), so a deploy needs it to pass too. The coding conventions are in `CLAUDE.md`.
- **2026-12-27**: `worker/auto.py` (562 lines) is split by job: `services/sending.py`, `services/offer_choice.py`, `worker/reply_check.py`, `worker/alerts.py`, `worker/run_settings.py`, `worker/run_log.py`. Old and new code gave the same sends, letters, statuses and log on a fictional scenario of 9 candidates and 5 runs. One difference on purpose: the pause now comes only between a send and the next attempt, no longer in a dry run or after the last send. A test that reaches a real mail server now fails. Before the deploy: a dry run on a copy of the real data.
- **2026-12-27**: no more one-letter names: the 233 of the Python files and those of the pages are whole words now (`candidate`, not `c`), with no change in behaviour. `tests/test_names.py` fails on a new one and gives its line.
- **2026-12-28**: repairs after a review. When the connection breaks while a mail is handed over, nobody knows whether it left: it now stays "sending" (counted in the daily limit, never sent again) and the log says to check the Sent folder; before, the offer was sent again at the next run. The pause between two sends holds for a shared mailbox, also from one candidate to the next. A dry run no longer changes the priority list. A candidate's own earlier application no longer blocks her approved letter with the words "another candidate". Messages with a value (`core/messages.py`) and the checks of letters and templates are translated again, and `tests/test_i18n.py` now also reads the messages of the Python code.
- **2026-12-28**: an interrupted send is followed up. A reply to an application that stayed "sending" is matched and forwarded like the others (its copy, with the Message-ID, is now saved before the send). The dashboard and the Applications tab name the employer of each interrupted job board send, and a person says whether the mail is in the Sent folder: "sent", or free again for the next run. `CLAUDE.md` has the rule. During the first 15 minutes the send may still be going on: the buttons are visible but disabled, with the time from which they work. A click says at once that it was received and blocks a second one. Interrupted priority letters are on the dashboard too. `docs/IMPROVEMENTS.md` lists known points left for later.
- **2026-12-30**: `docs/ARCHITECTURE.md` describes where the project is going, nothing built yet: a product for the applicants themselves (also Werkstudent, Praktikum, duales Studium), sold as a tool with prepaid credits per application, never as placement. The front-end will be rebuilt in React + Next.js over a FastAPI JSON API, without breaking the current app: API routes and their tests first, then login and security, then the back-office (identical to today) and the new candidate space in parallel, and the HTMX templates removed only after the merge. Open points are listed (front-end hosting on the 1 GB server, mail addresses, CAPTCHAs, AI letters, name).
- **2026-12-30**: `CLAUDE.md` points to the planned React + Next.js front-end and asks to read "Where the project is going" in `docs/ARCHITECTURE.md` before working on the web part. The local `Guide d'utilisation.pdf` is git-ignored, so it can never be published by mistake.
- **2027-01-02**: the bot frees the disk at the end of each automatic run, also for the applications from before this change; a dry run deletes nothing. A sent application (e-mail or portal) loses its PDFs, its portal upload folder and its e-mail copy, and keeps its texts (ad, letter, short e-mail): the PDF can be built again from them. A rejected one also loses its texts, 14 days after the clean-up first saw the rejection, so a reply wrongly read as a rejection can be corrected; before that, the employer is marked as applied to in the history. The sent list still shows employer, position and link, and the Message-ID is now kept in the status from the send on, so a later mail of that employer is still matched. An interrupted send keeps its files until a person settles it. The log says how many megabytes were freed and which application could not be cleaned up. A status change in the database now touches only its own values, so the web app and the worker no longer undo each other's change.
