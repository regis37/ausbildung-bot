import argparse
import getpass
import os
import sys
from datetime import date, datetime
from pathlib import Path

import requests

from . import storage
from .config import DOCUMENTS_DIR, OUTPUT_DIR, Candidate, load_domains, load_scoring
from .core.jobs import Job
from .core.scoring import ScoredJob, contact_email, score_job
from .integrations.jobboard import JobSearchClient
from .integrations.mail import check_login, password_key
from .integrations.pdf import render_cv
from .prompts import ask, ask_date, ask_list, choose, choose_many
from .services import portal
from .services.applications import create_draft, find_applications
from .services.candidates import FEDERAL_STATES, LANGUAGE_LEVELS, MAIL_PROVIDERS, NewCandidate, create_candidate, make_candidate_id, validate
from .services.letters import latest_report, prepare_letters, read_selected_offers
from .services.portal_claims import OPEN, WAITING, PortalClaims
from .services.report import write_report
from .services.secrets import runtime_env
from .services.sent import sent_applications, write_sent_list
from .storage.history import History
from .worker.auto import is_paused, mark_searched, run_auto, searched_today, update_sent_lists
from .worker.file_cleanup import clean_up_files
from .worker.reply_check import check_replies
from .worker.run_log import log
from .worker.run_settings import load_settings
from .worker.runtime import LOCK_FILE, keep_awake, single_run, wait_for_network, watchdog


def collect_jobs(client: JobSearchClient, candidate: Candidate, days: int, failures: list[str] | None = None, max_pages: int = 50) -> list[Job]:
    unique: dict[str, Job] = {}
    for search in candidate.searches:
        try:
            jobs = client.search(search.query, search.location, search.radius_km, published_within_days=days, max_pages=max_pages)
        except requests.RequestException as error:
            print(f"  ! search '{search.query}' failed: {error}")
            if failures is not None:
                failures.append(f"{candidate.id}: '{search.query}': {error}")
            continue
        print(f"  - '{search.query}': {len(jobs)} offers")
        for job in jobs:
            unique.setdefault(job.refnr, job)
    return list(unique.values())


def deduplicate(rows: list[tuple[ScoredJob, str]]) -> list[tuple[ScoredJob, str]]:
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for row in rows:
        job = row[0].job
        key = (" ".join(job.employer.lower().split()), " ".join(job.title.lower().split()), job.city.lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def offer_details(scored: ScoredJob) -> dict:
    job = scored.job
    details = {
        "title": job.title,
        "city": job.city,
        "region": job.region,
        "start": job.start_date.isoformat() if job.start_date else None,
        "published": job.published.isoformat() if job.published else None,
    }
    email = contact_email(scored.emails)
    return details | {"email": email} if email else details


def run_search(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if candidate.active]
    if args.candidate:
        candidates = [candidate for candidate in candidates if candidate.id == args.candidate]
    if not candidates:
        print("No active candidate found in candidates/*.yaml")
        return 1
    _, failures = search_and_report(candidates, storage.current().history(), args.days, args.all, args.no_details)
    return 1 if failures else 0


def search_and_report(candidates: list[Candidate], history: History, days: int | None = None, include_seen: bool = False, no_details: bool = False) -> tuple[Path | None, list[str]]:
    rules = load_scoring()
    client = JobSearchClient()
    days = days or rules.get("published_within_days", 30)
    min_score = rules.get("min_score_to_list", 45)
    fetch_details = rules.get("fetch_descriptions", True) and not no_details
    results: dict[str, list[tuple[ScoredJob, str]]] = {}
    failures: list[str] = []

    interrupted = False
    for candidate in candidates:
        print(f"\n{candidate.name} ({candidate.domain})")
        rows: list[tuple[ScoredJob, str]] = []
        try:
            jobs = collect_jobs(client, candidate, days, failures, rules.get("max_pages_per_search", 50))
            fresh = [job for job in jobs if include_seen or not history.seen(candidate.id, job.refnr)]
            print(f"  {len(fresh)} new offers to score")
            for index, job in enumerate(fresh, start=1):
                prescore = score_job(job, candidate, rules)
                if prescore.excluded:
                    history.record(candidate.id, job.refnr, job.employer, 0)
                    continue
                if fetch_details:
                    job.description = client.fetch_description(job)
                    print(f"\r  details {index}/{len(fresh)}", end="", flush=True)
                    if client.last_detail_status == "error":
                        failures.append(f"{candidate.id}: details of {job.refnr} not downloaded")
                        continue
                scored = score_job(job, candidate, rules)
                history.record(candidate.id, job.refnr, job.employer, scored.score, **offer_details(scored))
                if scored.excluded or scored.score < min_score:
                    continue
                others = history.other_candidates_at_employer(candidate.id, job.employer)
                note = f"already used for: {', '.join(others)}" if others else ""
                rows.append((scored, note))
        except KeyboardInterrupt:
            interrupted = True
        print()
        rows.sort(key=lambda row: row[0].score, reverse=True)
        rows = deduplicate(rows)
        limit = rules.get("max_offers_per_candidate", 40)
        print(f"  {len(rows)} offers kept (score >= {min_score}), top {min(limit, len(rows))} in main sheet")
        results[candidate.name] = rows[:limit]
        if rows[limit:]:
            results[f"{candidate.name} - more"] = rows[limit:]
        if interrupted:
            print("\nInterrupted by user: saving progress and writing a partial report.")
            break

    history.save()
    path = None
    if not any(results.values()):
        print("\nNo new offer above the minimum score: no report written")
    else:
        try:
            path = write_report(results, OUTPUT_DIR)
            print(f"\nReport: {path}")
        except PermissionError:
            print("\nReport not written: today's report is open in another program")
    if failures:
        print(f"{len(failures)} download(s) failed; those offers are tried again at the next search")
    return path, failures


def run_add_candidate(args: argparse.Namespace) -> int:
    domains = load_domains()
    print("New candidate (Ctrl+C to cancel, nothing is saved before the end)\n")
    first_name = ask("First name(s)", required=True)
    last_name = ask("Last name(s)", required=True)
    print(f"  -> id: {make_candidate_id(first_name, last_name)}\n")
    labels = [f"{domain.label} ({', '.join(domain.searches)})" for domain in domains.values()]
    domain = list(domains.values())[labels.index(choose("Domain", labels))]
    german_level = choose("German level", list(LANGUAGE_LEVELS), default="4")
    earliest_start = ask_date("Earliest possible start")
    provider = choose("Mailbox provider", list(MAIL_PROVIDERS), required=False)
    address = ask("Mailbox address")
    preferred_regions = choose_many("Preferred federal states", list(FEDERAL_STATES))
    excluded_regions = choose_many("Excluded federal states", [state for state in FEDERAL_STATES if state not in preferred_regions])
    excluded_keywords = ask_list("Excluded keywords (free text, e.g. Nachtdienst)")

    candidate = NewCandidate(
        first_name=first_name,
        last_name=last_name,
        domain=domain.key,
        german_level=german_level,
        earliest_start=earliest_start,
        mailbox_provider=provider,
        mailbox_address=address or None,
        preferred_regions=preferred_regions,
        excluded_regions=excluded_regions,
        excluded_keywords=excluded_keywords,
    )
    errors = validate(candidate, list(domains))
    if errors:
        for error in errors:
            print(f"Error: {error}")
        return 1
    try:
        profile_path, documents_path = create_candidate(candidate, overwrite=args.force)
    except FileExistsError as error:
        print(f"Error: {error} (use --force to overwrite)")
        return 1
    print(f"\nCreated {profile_path}")
    print(f"Created {documents_path}")
    print(f"Next: put the application documents (PDF) into {documents_path}, then run:")
    print(f"  python -m ausbildung_bot search --candidate {candidate.id}")
    return 0


def run_prepare_letters(args: argparse.Namespace) -> int:
    report = args.report or latest_report()
    if report is None:
        print("No report found in output/. Run 'search' first.")
        return 1
    offers = read_selected_offers(report, storage.current().candidates())
    if not offers:
        print(f"No offer marked with 'x' in {report}.")
        return 1
    print(f"{len(offers)} selected offer(s) in {report}")
    paths = prepare_letters(offers, JobSearchClient())
    for offer, path in zip(offers, paths):
        letter = path.parent / "letter.txt"
        status = "letter ready" if letter.exists() else "letter missing"
        print(f"  - {offer.candidate.id} | {offer.employer} | {status}")
    print("\nOffer files are in letters/<candidate>/<reference>/offer.md.")
    print("Ask Claude to write the letters, then each folder will contain letter.txt.")
    return 0


def run_drafts(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if candidate.active and (not args.candidate or candidate.id == args.candidate)]
    applications = find_applications(candidates)
    if not applications:
        print("No letter found in letters/. Run 'prepare-letters' and ask Claude to write the letters.")
        return 1
    for application in applications:
        state = application.status.get("state")
        label = f"{application.candidate.id} | {application.offer.get('employer', application.folder.name)}"
        if state == "sent" or (state in ("drafted", "eml") and not args.force):
            print(f"  = {label}: already done ({state})")
            continue
        try:
            print(f"  + {label}: {create_draft(application, replace=args.force)}")
        except Exception as error:
            application.save_status(state="error", error=f"{type(error).__name__}: {error}")
            print(f"  ! {label}: {type(error).__name__}: {error}")
    return 0


def run_auto_command(args: argparse.Namespace) -> int:
    log(f"auto: run started (pid {os.getpid()})")
    minutes = load_settings()["max_run_minutes"]
    with single_run() as acquired:
        if not acquired:
            log("auto: another run is still in progress, skipped")
            return 0

        def stop() -> None:
            log(f"auto: run stopped after {minutes} minutes (stuck), retried next run")
            LOCK_FILE.unlink(missing_ok=True)

        with keep_awake(), watchdog(minutes, stop):
            if not wait_for_network():
                log("auto: no internet connection, retried next run")
                return 0
            return auto_once(args)


def auto_once(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if not args.candidate or candidate.id == args.candidate]
    auto_candidates = [candidate for candidate in candidates if candidate.active and (args.dry_run or candidate.profile.get("auto_apply"))]
    today = date.today()
    if is_paused():
        log("auto: paused (python -m ausbildung_bot resume to restart), no application sent")
        result = 0
    else:
        history = storage.current().history()
        if auto_candidates and not args.no_search and not searched_today(today):
            log(f"auto: searching new offers for {', '.join(candidate.id for candidate in auto_candidates)}")
            try:
                _, failures = search_and_report(auto_candidates, history)
            except requests.RequestException as error:
                failures = [str(error)]
            if failures:
                log(f"auto: search incomplete ({len(failures)} failed download(s), e.g. {failures[0]}), retried next run")
            else:
                mark_searched(today)
        result = run_auto(candidates, history, dry_run=args.dry_run)
    if not args.dry_run:
        check_replies(auto_candidates, load_settings(), runtime_env(), today)
        clean_up_files(candidates, today)
        update_sent_lists(auto_candidates)
    return result


def run_wake_check(args: argparse.Namespace) -> int:
    with keep_awake():
        online = wait_for_network()
    log(f"wake-check: computer awake, internet {'OK' if online else 'NOT available after 2 minutes'}")
    return 0 if online else 1


def run_sent(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if not args.candidate or candidate.id == args.candidate]
    for candidate in candidates:
        rows = sent_applications(candidate)
        path = write_sent_list(candidate, rows)
        print(f"\n{candidate.name}: {len(rows)} application(s) sent -> {path}")
        for number, row in enumerate(rows, start=1):
            reply = f"  REPLY {row['reply'][:10]}" if row["reply"] else ""
            print(f"  {number:3}. {row['sent'][:10]}  {row['employer'][:45]}{reply}")
    return 0


def run_check_replies(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if candidate.active and (not args.candidate or candidate.id == args.candidate)]
    check_replies(candidates, load_settings(), runtime_env(), date.today())
    update_sent_lists(candidates)
    return 0


def run_pause(args: argparse.Namespace) -> int:
    storage.current().pause(f"paused {datetime.now():%Y-%m-%d %H:%M}")
    log("auto: paused by user, no application is sent until 'resume'")
    return 0


def run_resume(args: argparse.Namespace) -> int:
    storage.current().resume()
    log("auto: resumed by user")
    return 0


def run_migrate(args: argparse.Namespace) -> int:
    database = storage.database_path()
    if database.exists():
        print(f"Already migrated: {database} exists. Delete it to migrate again.")
        return 1
    with single_run() as acquired:
        if not acquired:
            print("An automatic run is in progress: try again in a few minutes.")
            return 1
        target = storage.SqliteStorage()
        try:
            counts = storage.migrate(storage.FileStorage(), target)
        finally:
            target.close()
    storage.use(None)
    log(f"migrate: files imported into {database.name} ({', '.join(f'{name} {count}' for name, count in counts.items())})")
    print(f"From now on the bot reads and writes {database}; the status.json and history.json files are no longer used.")
    return 0


def run_create_admin(args: argparse.Namespace) -> int:
    from .services.users import Users, validate_signup

    store = storage.current()
    if not isinstance(store, storage.SqliteStorage):
        print("The accounts live in the SQLite database: run 'python -m ausbildung_bot migrate' first.")
        return 1
    password = getpass.getpass("Password (at least 10 characters): ")
    if password != getpass.getpass("Repeat the password: "):
        print("The passwords differ.")
        return 1
    errors = validate_signup(args.email, args.name, password)
    if errors:
        for error in errors:
            print(f"Error: {error}")
        return 1
    try:
        user = Users(store.connection).create(args.email, args.name, password, role="admin", status="active")
    except ValueError as error:
        print(f"Error: {error}")
        return 1
    print(f"Administrator {user.email} created. Start the app with: python -m ausbildung_bot web")
    return 0


def run_web(args: argparse.Namespace) -> int:
    import uvicorn

    from .web import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", proxy_headers=True, forwarded_allow_ips="127.0.0.1")
    return 0


def run_classify_replies(args: argparse.Namespace) -> int:
    from collections import Counter

    from .core.reply_kinds import classify, classify_long
    from .services.replies import read_texts
    from .services.reply_log import ReplyLog, status_values

    store = storage.current()
    reply_log = ReplyLog.of(store)
    env = runtime_env() if args.fetch else {}
    kinds = Counter()
    for candidate in store.candidates():
        replied = {refnr: status for refnr, status in store.statuses(candidate.id).items() if status.get("reply_subject")}
        texts = {}
        if args.fetch and env.get(password_key(candidate.id)) and replied:
            wanted = [(refnr, status.get("reply_from", ""), status["reply_at"]) for refnr, status in replied.items() if status.get("reply_from")]
            try:
                texts = read_texts(candidate, env[password_key(candidate.id)], wanted)
            except Exception as error:
                log(f"classify-replies: {candidate.id}: mailbox not read ({type(error).__name__}: {error})")
        for refnr, status in replied.items():
            snippet, long_text, automatic = texts.get(refnr, ("", "", False))
            kind = classify_long(status["reply_subject"], snippet, long_text, automatic) if refnr in texts else status.get("reply_kind") or classify(status["reply_subject"])
            kinds[kind] += 1
            values = status_values(status, status["reply_at"], status.get("reply_from", ""), status["reply_subject"], kind, replace=refnr in texts)
            if values:
                store.update_status(candidate.id, refnr, **values)
            if reply_log:
                reply_log.record(candidate.id, f"status:{refnr}", refnr, status["reply_at"], status.get("reply_from", ""), status["reply_subject"], kind, snippet, "before forwarding existed")
                if refnr in texts:
                    reply_log.update_text(candidate.id, f"status:{refnr}", kind, snippet)
    log(f"classify-replies: {sum(kinds.values())} replies ({', '.join(f'{kind} {count}' for kind, count in sorted(kinds.items())) or 'none'})")
    return 0


def run_import_mail_passwords(args: argparse.Namespace) -> int:
    from .integrations.mail import load_env
    from .services.secrets import MailSecrets

    store = storage.current()
    if not isinstance(store, storage.SqliteStorage):
        print("The passwords are stored in the SQLite database: run 'python -m ausbildung_bot migrate' first.")
        return 1
    env, secrets = load_env(), MailSecrets(store)
    imported = []
    for candidate in store.candidates():
        password = env.get(password_key(candidate.id))
        if password and secrets.info(candidate.id) is None:
            secrets.set(candidate.id, password, None)
            imported.append(candidate.id)
    log(f"import-mail-passwords: {len(imported)} encrypted into the database ({', '.join(imported) or 'none'})")
    if imported:
        print(f"Key: {secrets.path}. Check with check-mail, then remove the MAIL_PASSWORD_ lines from .env.")
    return 0


def run_backup(args: argparse.Namespace) -> int:
    from .storage.backup import backup_database

    database = storage.database_path()
    if not database.exists():
        print(f"No database {database}: nothing to back up")
        return 1
    path = backup_database(database, args.dir or database.parent.parent / "backups", date.today(), args.keep)
    log(f"backup: {path}")
    return 0


def _candidate(candidate_id: str) -> Candidate | None:
    found = next((candidate for candidate in storage.current().candidates() if candidate.id == candidate_id), None)
    if found is None:
        print(f"Unknown candidate {candidate_id}")
    return found


def run_portal_queue(args: argparse.Namespace) -> int:
    candidate = _candidate(args.candidate)
    if candidate is None:
        return 1
    store = storage.current()
    history = store.history()
    settings, scoring = load_settings(), load_scoring()
    total = len(portal.queue(history, candidate, settings, scoring, date.today()))
    offers = portal.checked_queue(history, candidate, settings, scoring, date.today(), JobSearchClient(), args.limit)
    contacted = portal.contacted_employers(history, store)
    print(f"{total} offer(s) without e-mail for {candidate.id}; the best {len(offers)}, read again and scored with today's rules:")
    for entry in offers:
        print(f"{entry.get('score', 0):4}  {entry['refnr']}  start {entry.get('start') or '?':10}  {entry.get('employer', '')[:50]} | {entry.get('city', '')} | {entry.get('title', '')[:60]}")
        similar = portal.similar_contacted(entry.get("employer", ""), contacted)
        if similar:
            print(f"      ! already contacted, maybe the same: {'; '.join(similar[:3])}")
    return 0


def run_portal_prepare(args: argparse.Namespace) -> int:
    candidate = _candidate(args.candidate)
    if candidate is None:
        return 1
    entry = storage.current().history().entries.get(History.key(candidate.id, args.refnr))
    if entry is None:
        print(f"Offer {args.refnr} is not in {candidate.id}'s history")
        return 1
    try:
        folder, link = portal.prepare(candidate, entry, JobSearchClient())
    except RuntimeError as error:
        print(f"Not prepared: {error}")
        return 1
    log(f"portal-prepare: {candidate.id} | {args.refnr}: {folder}")
    print(f"Apply here: {link}")
    print(f"Files to upload: {folder}")
    for path in sorted(folder.iterdir()):
        print(f"  {path.name}")
    return 0


def _portal_claims() -> PortalClaims | None:
    claims = PortalClaims.of(storage.current())
    if claims is None:
        print("Portal reservations need the SQLite database (run migrate first)")
    return claims


def run_portal_next(args: argparse.Namespace) -> int:
    claims = _portal_claims()
    if claims is None:
        return 1
    held = [claim for claim in claims.live() if claim.worker == args.worker and claim.state == OPEN]
    if held:
        print(f"{args.worker} still holds {held[0].candidate} | {held[0].refnr} | {held[0].employer}: close it with portal-done, portal-wait or portal-skip first")
        return 1
    store = storage.current()
    candidates = [
        candidate for candidate in store.candidates()
        if candidate.active and candidate.profile.get("auto_apply") and args.candidate in (None, candidate.id)
    ]
    if not candidates:
        print("No active candidate with automatic applications" + (f" named {args.candidate}" if args.candidate else ""))
        return 1
    try:
        found = portal.next_offer(args.worker, candidates, store.history(), load_settings(), load_scoring(), date.today(), JobSearchClient())
    except portal.QueueNotFinished:
        print("MORE TO CHECK: no good offer among the ads read in this call. Run the same command again.")
        return 1
    if found is None:
        print("QUEUE FINISHED: no offer left.")
        return 1
    candidate, entry = found.candidate, found.entry
    log(f"portal-next: {args.worker} | {candidate.id} | {entry['refnr']}: {entry['employer']}")
    print(f"CANDIDATE: {candidate.id} ({candidate.profile.get('full_name') or candidate.name})")
    print(f"Reserved for {args.worker}: {entry['refnr']} | {entry['employer']} | {entry.get('city', '')} | {entry.get('title', '')} | start {entry.get('start') or '?'}")
    for name in found.similar[:3]:
        print(f"! already contacted or reserved, maybe the same: {name}")
    print(f"Apply here: {found.link}")
    print(f"Files to upload: {found.folder}")
    for path in sorted(found.folder.iterdir()):
        print(f"  {path.name}")
    print(f"Letter to correct, if needed: {found.folder.parent / 'letter.txt'} (then run portal-prepare, which builds the files again)")
    print(f"\n===== AD =====\n{(found.folder.parent / 'offer.md').read_text(encoding='utf-8')}")
    print(f"\n===== LETTER =====\n{(found.folder / 'letter.txt').read_text(encoding='utf-8')}")
    return 0


def run_portal_hold(args: argparse.Namespace) -> int:
    candidate = _candidate(args.candidate)
    if candidate is None or _portal_claims() is None:
        return 1
    if not portal.hold(args.worker, candidate, args.refnr, storage.current().history()):
        print("DO NOT SEND: this offer is no longer yours, somebody applied or is applying to this employer.")
        return 1
    print("OK to send.")
    return 0


def run_portal_wait(args: argparse.Namespace) -> int:
    claims = _portal_claims()
    if claims is None:
        return 1
    if not claims.set_state(args.candidate, args.refnr, WAITING, args.note):
        print(f"No reservation for {args.candidate} | {args.refnr}")
        return 1
    log(f"portal-wait: {args.candidate} | {args.refnr}: {args.note}")
    return 0


def run_portal_skip(args: argparse.Namespace) -> int:
    candidate = _candidate(args.candidate)
    if candidate is None:
        return 1
    count = portal.skip(candidate, args.refnr, storage.current().history(), args.reason, args.everyone)
    if not count:
        print(f"Offer {args.refnr} is not a new offer of {candidate.id}")
        return 1
    log(f"portal-skip: {candidate.id} | {args.refnr}: {args.reason} ({count} candidate(s))")
    return 0


def run_portal_claims(args: argparse.Namespace) -> int:
    claims = _portal_claims()
    if claims is None:
        return 1
    for claim in claims.live():
        print(f"{claim.state:8} {claim.worker:10} {claim.updated_at}  {claim.candidate} | {claim.refnr} | {claim.employer}" + (f" | {claim.note}" if claim.note else ""))
    return 0


def run_portal_email(args: argparse.Namespace) -> int:
    from .services.sending import apply_to
    candidate = _candidate(args.candidate)
    if candidate is None:
        return 1
    history = storage.current().history()
    entry = history.entries.get(History.key(candidate.id, args.refnr))
    if entry is None or entry.get("status") != "new":
        print(f"Offer {args.refnr} is not a new offer of {candidate.id}")
        return 1
    try:
        letter = portal.email_found(candidate, entry, history, args.email, args.salutation or "", JobSearchClient())
    except (ValueError, RuntimeError) as error:
        print(f"Not ready: {error}")
        return 1
    print(f"To: {args.email.strip().lower()}\n\n{letter}\n")
    if not args.send:
        print("Read the letter, then run the same command with --send to send it.")
        return 0
    if is_paused():
        print("The bot is paused: nothing sent.")
        return 1
    with single_run() as acquired:
        if not acquired:
            print("An automatic run is in progress: try again when it is over.")
            return 1
        entry = history.entries[History.key(candidate.id, args.refnr)]
        sent, message = apply_to(entry, candidate, history, None, JobSearchClient(), load_settings(), runtime_env())
    log(f"portal-email: {candidate.id} | {entry.get('employer', '')} | {args.refnr}: {message}")
    print(message)
    return 0 if sent else 1


def run_portal_done(args: argparse.Namespace) -> int:
    candidate = _candidate(args.candidate)
    if candidate is None:
        return 1
    history = storage.current().history()
    try:
        status = portal.mark_done(candidate, args.refnr, history, args.url or "", args.contact or "")
    except FileNotFoundError as error:
        print(error)
        return 1
    log(f"portal-done: {candidate.id} | {args.refnr}: {args.url or ''}")
    print(status)
    return 0


def run_set_status(args: argparse.Namespace) -> int:
    store = storage.current()
    if not store.application_folder(args.candidate, args.refnr).exists() and not store.status(args.candidate, args.refnr):
        print(f"No application folder letters/{args.candidate}/{args.refnr}")
        return 1
    values = {}
    for item in args.values:
        if "=" not in item:
            print(f"Expected key=value, got '{item}'")
            return 1
        key, value = item.split("=", 1)
        values[key.strip()] = value.strip() or None
    status = store.update_status(args.candidate, args.refnr, **values)
    log(f"set-status: {args.candidate} | {args.refnr}: {', '.join(f'{key}={value}' for key, value in values.items())}")
    print(status)
    return 0


def run_check_mail(args: argparse.Namespace) -> int:
    env = runtime_env()
    failures = 0
    for candidate in storage.current().candidates():
        if not candidate.active or (args.candidate and candidate.id != args.candidate):
            continue
        mailbox = candidate.mailbox or {}
        password = env.get(password_key(candidate.id))
        if not mailbox.get("address") or not password:
            print(f"  ! {candidate.id}: missing mailbox address or password (app or .env)")
            failures += 1
            continue
        try:
            check_login(mailbox.get("provider") or "", mailbox["address"], password)
            print(f"  + {candidate.id}: SMTP login OK ({mailbox.get('provider')})")
        except Exception as error:
            print(f"  ! {candidate.id}: {type(error).__name__}: {error}")
            failures += 1
    return 1 if failures else 0


def run_cv(args: argparse.Namespace) -> int:
    candidates = [candidate for candidate in storage.current().candidates() if not args.candidate or candidate.id == args.candidate]
    for candidate in candidates:
        if not candidate.profile.get("cv"):
            print(f"  - {candidate.id}: no 'cv' section in the profile, skipped")
            continue
        folder = DOCUMENTS_DIR / candidate.id
        photo = next((path for path in folder.glob("photo.*") if path.suffix.lower() in (".jpg", ".jpeg", ".png")), None)
        path = render_cv(candidate.profile, folder / "01_Lebenslauf.pdf", photo)
        print(f"  + {candidate.id}: {path}{'' if photo else ' (no photo.jpg found)'}")
    return 0


def run_import_priority(args: argparse.Namespace) -> int:
    import yaml

    from .services.priority import PriorityList, clean_fields

    store = storage.current()
    priorities = PriorityList.of(store)
    candidate = next((candidate for candidate in store.candidates() if candidate.id == args.candidate), None)
    if priorities is None or candidate is None:
        print("Needs the SQLite database and an existing candidate id.")
        return 1
    entries = yaml.safe_load(args.file.read_text(encoding="utf-8")) or []
    checked, history = [], store.history()
    for number, entry in enumerate(entries, start=1):
        values, errors = clean_fields(entry)
        warnings = priorities.duplicates(values | {"candidate": candidate.id}, history)
        if errors or (warnings and not args.force):
            print(f"{number}. {values['employer'] or '?'}: " + "; ".join(errors + warnings))
        checked.append((values, errors, warnings))
    if any(errors or (warnings and not args.force) for _, errors, warnings in checked):
        print("Nothing imported (fix the file, or --force to accept the warnings).")
        return 1
    approved = 0
    for values, _, _ in checked:
        target = priorities.add(candidate, values, None)
        problems = priorities.approve(candidate, priorities.get(candidate.id, target.id), None) if args.approve and target.email else []
        target = priorities.get(candidate.id, target.id)
        approved += target.state == "approved"
        note = "; ".join(problems) or target.note
        print(f"{target.position}. {target.employer}: {target.label}{' - ' + note if note else ''}")
        print(f"   letter: {priorities.folder(target) / 'letter.txt'}")
    kind = f"{approved} approved without review, {len(checked) - approved} to check" if args.approve else "added as drafts"
    log(f"import-priority: {candidate.id}: {len(checked)} employer(s), {kind}")
    return 0


def main() -> int:  # noqa: C901 - one branch per command
    parser = argparse.ArgumentParser(prog="ausbildung_bot")
    sub = parser.add_subparsers(dest="command", required=True)
    search = sub.add_parser("search", help="find and score apprenticeship offers")
    search.add_argument("--candidate", help="only this candidate id")
    search.add_argument("--days", type=int, help="offers published within N days")
    search.add_argument("--all", action="store_true", help="include offers already seen")
    search.add_argument("--no-details", action="store_true", help="skip fetching full descriptions")
    sub.add_parser("probe", help="check which API endpoints respond")
    add = sub.add_parser("add-candidate", help="interactively create a candidate profile and documents folder")
    add.add_argument("--force", action="store_true", help="overwrite an existing profile")
    letters = sub.add_parser("prepare-letters", help="export offers marked with 'x' for letter writing")
    letters.add_argument("--report", type=Path, help="report file (default: latest in output/)")
    drafts = sub.add_parser("drafts", help="build the application PDF and create e-mail drafts for every written letter")
    drafts.add_argument("--candidate", help="only this candidate id")
    drafts.add_argument("--force", action="store_true", help="rebuild drafts already created")
    auto = sub.add_parser("auto", help="search, write and send up to daily_limit applications per candidate with auto_apply: true")
    auto.add_argument("--candidate", help="only this candidate id")
    auto.add_argument("--dry-run", action="store_true", help="write letters and draft.eml files, send nothing")
    auto.add_argument("--no-search", action="store_true", help="skip the search and use offers already in the history")
    sent = sub.add_parser("sent", help="list the applications sent per candidate, in order, and write output/sent/<id>.xlsx")
    sent.add_argument("--candidate", help="only this candidate id")
    replies = sub.add_parser("check-replies", help="look for employer replies in the candidate mailboxes and notify ALERT_TO")
    replies.add_argument("--candidate", help="only this candidate id")
    sub.add_parser("wake-check", help="log that the computer is awake and online (used by scripts/wake-test.ps1)")
    sub.add_parser("pause", help="stop all automatic sending until 'resume'")
    sub.add_parser("resume", help="restart automatic sending after 'pause'")
    sub.add_parser("migrate", help="import history, application states and run state from the files into data/bot.db (SQLite), once")
    set_status = sub.add_parser("set-status", help="change the state of one application, e.g. set-status --candidate <id> --refnr <ref> state=sent")
    set_status.add_argument("--candidate", required=True, help="candidate id")
    set_status.add_argument("--refnr", required=True, help="reference of the offer (folder name in letters/<id>/)")
    set_status.add_argument("values", nargs="+", help="key=value pairs, an empty value removes nothing but sets null")
    portal_queue = sub.add_parser("portal-queue", help="list the offers without e-mail a candidate could apply to on the employer's portal")
    portal_queue.add_argument("--candidate", required=True)
    portal_queue.add_argument("--limit", type=int, default=30)
    portal_prepare = sub.add_parser("portal-prepare", help="write the letter and the files to upload for one portal application")
    portal_prepare.add_argument("--candidate", required=True)
    portal_prepare.add_argument("--refnr", required=True)
    portal_next = sub.add_parser("portal-next", help="reserve and prepare the next portal offer for one session (several sessions can run side by side)")
    portal_next.add_argument("--worker", required=True, help="name of the session, different for each one")
    portal_next.add_argument("--candidate", help="only this candidate; by default the one with the fewest portal applications today")
    portal_hold = sub.add_parser("portal-hold", help="right before sending a form: check that the offer is still reserved for this session")
    portal_hold.add_argument("--worker", required=True)
    portal_hold.add_argument("--candidate", required=True)
    portal_hold.add_argument("--refnr", required=True)
    portal_wait = sub.add_parser("portal-wait", help="the form is filled but needs a person (CAPTCHA, password): keep the reservation and go on")
    portal_wait.add_argument("--candidate", required=True)
    portal_wait.add_argument("--refnr", required=True)
    portal_wait.add_argument("--note", required=True, help="what the person has to do")
    portal_skip = sub.add_parser("portal-skip", help="rule an offer out for good and free its employer")
    portal_skip.add_argument("--candidate", required=True)
    portal_skip.add_argument("--refnr", required=True)
    portal_skip.add_argument("--reason", required=True)
    portal_skip.add_argument("--everyone", action="store_true", help="the reason holds for every candidate, not only this one")
    sub.add_parser("portal-claims", help="who is applying where: reserved, waiting for a person, done in the last day")
    portal_email = sub.add_parser("portal-email", help="the job board showed the employer's e-mail behind its CAPTCHA: apply to it by e-mail")
    portal_email.add_argument("--candidate", required=True)
    portal_email.add_argument("--refnr", required=True)
    portal_email.add_argument("--email", required=True, help="the e-mail address shown on the job board")
    portal_email.add_argument("--salutation", help="e.g. \"Sehr geehrter Herr Köhn,\" when a contact person is named")
    portal_email.add_argument("--send", action="store_true", help="send it; without it the letter is only shown")
    portal_done = sub.add_parser("portal-done", help="record an application made on a portal, so the bot never writes to that employer")
    portal_done.add_argument("--candidate", required=True)
    portal_done.add_argument("--refnr", required=True)
    portal_done.add_argument("--url", help="address of the portal form")
    portal_done.add_argument("--contact", help="contact e-mail shown on the portal, to match the replies")
    create_admin = sub.add_parser("create-admin", help="create an administrator account for the web app (asks for the password)")
    create_admin.add_argument("--email", required=True)
    create_admin.add_argument("--name", required=True)
    web = sub.add_parser("web", help="start the web app (default: http://127.0.0.1:8000)")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8000)
    classify_replies = sub.add_parser("classify-replies", help="classify the replies received before reply types existed and suggest the outcomes (safe to run again)")
    classify_replies.add_argument("--fetch", action="store_true", help="read the replies again in the mailboxes (read-only) to classify them by their text")
    sub.add_parser("import-mail-passwords", help="encrypt the MAIL_PASSWORD_ values of .env into the database (once)")
    import_priority = sub.add_parser("import-priority", help="add employers from a YAML list to a candidate's priority list, as drafts to review in the web app")
    import_priority.add_argument("--candidate", required=True)
    import_priority.add_argument("--force", action="store_true", help="import even when someone already applied there")
    import_priority.add_argument("--approve", action="store_true", help="approve each letter that passes the checks, so it is sent without review (entries without e-mail stay to do by hand)")
    import_priority.add_argument("file", type=Path)
    backup = sub.add_parser("backup", help="copy data/bot.db to backups/bot-YYYY-MM-DD.db (safe while the bot runs) and keep the last 14")
    backup.add_argument("--dir", type=Path, help="backup folder (default: backups/ next to data/)")
    backup.add_argument("--keep", type=int, default=14, help="number of daily backups kept")
    check = sub.add_parser("check-mail", help="test the SMTP login of every candidate mailbox, sends nothing")
    check.add_argument("--candidate", help="only this candidate id")
    cv = sub.add_parser("cv", help="generate documents/<id>/01_Lebenslauf.pdf from the profile's cv section")
    cv.add_argument("--candidate", help="only this candidate id")
    args = parser.parse_args()
    if args.command == "search":
        return run_search(args)
    if args.command == "add-candidate":
        return run_add_candidate(args)
    if args.command == "drafts":
        return run_drafts(args)
    if args.command == "wake-check":
        return run_wake_check(args)
    if args.command == "sent":
        return run_sent(args)
    if args.command == "check-replies":
        return run_check_replies(args)
    if args.command == "pause":
        return run_pause(args)
    if args.command == "resume":
        return run_resume(args)
    if args.command == "migrate":
        return run_migrate(args)
    if args.command == "set-status":
        return run_set_status(args)
    if args.command == "portal-queue":
        return run_portal_queue(args)
    if args.command == "portal-prepare":
        return run_portal_prepare(args)
    if args.command == "portal-next":
        return run_portal_next(args)
    if args.command == "portal-hold":
        return run_portal_hold(args)
    if args.command == "portal-wait":
        return run_portal_wait(args)
    if args.command == "portal-skip":
        return run_portal_skip(args)
    if args.command == "portal-claims":
        return run_portal_claims(args)
    if args.command == "portal-email":
        return run_portal_email(args)
    if args.command == "portal-done":
        return run_portal_done(args)
    if args.command == "create-admin":
        return run_create_admin(args)
    if args.command == "web":
        return run_web(args)
    if args.command == "backup":
        return run_backup(args)
    if args.command == "classify-replies":
        return run_classify_replies(args)
    if args.command == "import-mail-passwords":
        return run_import_mail_passwords(args)
    if args.command == "import-priority":
        return run_import_priority(args)
    if args.command == "check-mail":
        return run_check_mail(args)
    if args.command == "auto":
        return run_auto_command(args)
    if args.command == "cv":
        return run_cv(args)
    if args.command == "prepare-letters":
        return run_prepare_letters(args)
    if args.command == "probe":
        for line in JobSearchClient().probe(OUTPUT_DIR):
            print(line)
        return 0
    return 1


def entry() -> int:
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        return main()
    except KeyboardInterrupt:
        print("\nAborted by user.")
        return 130
    except Exception as error:
        log(f"crash: {type(error).__name__}: {error}")
        raise


if __name__ == "__main__":
    sys.exit(entry())
