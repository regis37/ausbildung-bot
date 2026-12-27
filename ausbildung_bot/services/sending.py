"""Sends one application by e-mail: an offer of the job board, or an approved employer of the priority list."""
import smtplib
from datetime import date, datetime

import anthropic

from .. import storage
from ..config import Candidate
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.templates import build_letter, build_mail, load_template
from ..integrations.jobboard import JobSearchClient
from ..integrations.mail import build_message, domain_receives_mail, password_key, save_eml, send_message
from ..integrations.pdf import display_name
from ..integrations.writer import ApiWriter, generate_letter
from ..storage.history import History
from .applications import Application, build_pdf, candidate_documents, first_email, message_body, parse_offer, split_letter
from .letters import SelectedOffer, prepare_letters
from .priority import ERROR, SENDING, SENT, PriorityList, Target


def make_writer(settings: dict, env: dict[str, str]):
    if settings["writer"] == "api":
        client = anthropic.Anthropic(api_key=env["ANTHROPIC_API_KEY"]) if env.get("ANTHROPIC_API_KEY") else anthropic.Anthropic()
        return ApiWriter(client, settings["model"], settings["effort"])
    return None


def _examples(candidate: Candidate, limit: int = 2) -> list[str]:
    store = storage.current()
    states = {refnr: status.get("state") for refnr, status in store.statuses(candidate.id).items()}
    folders = [
        store.application_folder(candidate.id, refnr) for refnr, state in states.items()
        if state in ("sent", "drafted", "eml") and (store.application_folder(candidate.id, refnr) / "letter.txt").exists()
    ]
    folders.sort(key=lambda f: (states[f.name] == "sent", (f / "letter.txt").stat().st_mtime), reverse=True)
    return [(f / "letter.txt").read_text(encoding="utf-8") for f in folders[:limit]]


def _skip(application: Application, history: History, status: str, reason: str) -> str:
    (application.folder / "skipped.txt").write_text(reason + "\n", encoding="utf-8")
    application.save_status(state="skipped", reason=reason)
    history.set_status(application.candidate.id, application.folder.name, status)
    return f"skipped: {reason}"


def apply_to(
    entry: dict,
    candidate: Candidate,
    history: History,
    writer,
    jobs: JobSearchClient,
    settings: dict,
    env: dict[str, str],
    dry_run: bool = False,
) -> tuple[bool, str]:
    start = date.fromisoformat(entry["start"]).strftime("%d.%m.%Y") if entry.get("start") else ""
    offer = SelectedOffer(candidate, entry["refnr"], entry.get("title", ""), entry.get("employer", ""), entry.get("city", ""), start, entry["email"])
    jobs.last_detail_status = ""
    prepare_letters([offer], jobs)
    application = Application(candidate, offer.folder)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    if "(description not available)" in offer_text:
        (offer.folder / "offer.md").unlink()
        if jobs.last_detail_status == "not_found":
            return False, _skip(application, history, "unavailable", "offer no longer online")
        raise RuntimeError("offer details could not be downloaded, tried again at the next run")
    if not parse_offer(offer.folder / "offer.md").get("employer"):
        return False, _skip(application, history, "skipped", "no employer name in the ad")

    if not application.letter_path.exists():
        if writer is None:
            details = parse_offer(offer.folder / "offer.md") | ({"start": start} if start else {})
            template = load_template(candidate)
            letter = build_letter(template, candidate, details, offer_text)
            mail = build_mail(template, candidate, details, offer_text)
            if mail and not letter.startswith(SKIP_PREFIX):
                (offer.folder / "email.txt").write_text(mail + "\n", encoding="utf-8")
        else:
            letter = generate_letter(writer, candidate, offer_text, candidate_documents(candidate), _examples(candidate))
        if letter.startswith(SKIP_PREFIX):
            return False, _skip(application, history, "skipped", letter[len(SKIP_PREFIX):].strip())
        problems = letter_problems(letter, candidate)
        if problems:
            (offer.folder / "letter_rejected.txt").write_text(letter + "\n", encoding="utf-8")
            return False, _skip(application, history, "letter_failed", "generated letter failed checks: " + "; ".join(problems))
        application.letter_path.write_text(letter + "\n", encoding="utf-8")

    recipient = first_email(entry["email"])
    sender = (candidate.mailbox or {}).get("address")
    provider = (candidate.mailbox or {}).get("provider") or ""
    attachment = build_pdf(application)
    subject, _ = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment, draft=dry_run)
    if dry_run:
        save_eml(message, offer.folder / "draft.eml")
        application.save_status(state="dry_run", recipient=recipient, attachment=attachment.name)
        return False, f"dry run: {offer.folder / 'draft.eml'} for {recipient}"

    # A DNS outage (None) does not stop the send; only a domain that clearly takes no mail does.
    if domain_receives_mail(recipient) is False:
        return False, _skip(application, history, "skipped", f"address {recipient}: the domain does not receive mail")

    now = datetime.now().isoformat(timespec="seconds")
    application.save_status(state="sending", recipient=recipient, attachment=attachment.name, sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "selected")
    history.save()
    try:
        send_message(message, provider, sender, env[password_key(candidate.id)])
    except smtplib.SMTPRecipientsRefused as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        return False, _skip(application, history, "skipped", f"address {recipient} refused by the mail server")
    except Exception as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        history.set_status(candidate.id, entry["refnr"], "new")
        raise
    save_eml(message, offer.folder / "sent.eml")
    application.save_status(state="sent", sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "applied")
    history.save()
    return True, f"sent to {recipient}"


def send_priority(target: Target, candidate: Candidate, history: History, priority: PriorityList, env: dict[str, str], dry_run: bool = False) -> tuple[bool, str]:
    """Sends an approved priority application. The text was reviewed by a person, so it is sent as it is."""
    application = Application(candidate, priority.folder(target))
    if not application.letter_path.exists():
        priority.set_state(target, ERROR, "the letter is missing")
        return False, "not sent: the letter is missing"
    recipient = target.email
    sender = (candidate.mailbox or {}).get("address")
    provider = (candidate.mailbox or {}).get("provider") or ""
    attachment = build_pdf(application)
    subject, _ = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment, draft=dry_run)
    if dry_run:
        save_eml(message, application.folder / "draft.eml")
        return False, f"dry run: {application.folder / 'draft.eml'} for {recipient}"

    if domain_receives_mail(recipient) is False:
        priority.set_state(target, ERROR, "the address's domain does not receive mail")
        return False, f"not sent: the domain of {recipient} does not receive mail"

    now = datetime.now().isoformat(timespec="seconds")
    application.save_status(state="sending", recipient=recipient, attachment=attachment.name, sent_at=now)
    priority.set_state(target, SENDING)
    try:
        send_message(message, provider, sender, env[password_key(candidate.id)])
    except Exception as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        refused = isinstance(error, smtplib.SMTPRecipientsRefused)
        priority.set_state(target, ERROR, "address refused by the mail server" if refused else f"{type(error).__name__}: {error}")
        if refused:
            return False, f"not sent: address {recipient} refused by the mail server"
        raise
    save_eml(message, application.folder / "sent.eml")
    application.save_status(state="sent", sent_at=now)
    priority.set_state(target, SENT)
    history.record(candidate.id, target.refnr, target.employer, 0, email=recipient, title=f"Initiativbewerbung {target.occupation}", priority=True)
    history.set_status(candidate.id, target.refnr, "applied")
    history.save()
    return True, f"sent to {recipient}"
