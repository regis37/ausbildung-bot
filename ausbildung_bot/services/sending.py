"""Sends one application by e-mail: an offer of the job board, or an approved employer of the priority list."""
import smtplib
from dataclasses import dataclass
from datetime import date, datetime
from email.message import EmailMessage

import anthropic

from .. import storage
from ..config import Candidate
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.templates import build_letter, build_mail, load_template
from ..integrations.jobboard import JobSearchClient
from ..integrations.mail import DeliveryUnknown, build_message, domain_receives_mail, password_key, save_eml, send_message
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
    folders.sort(key=lambda folder: (states[folder.name] == "sent", (folder / "letter.txt").stat().st_mtime), reverse=True)
    return [(folder / "letter.txt").read_text(encoding="utf-8") for folder in folders[:limit]]


def _skip(application: Application, history: History, status: str, reason: str) -> str:
    (application.folder / "skipped.txt").write_text(reason + "\n", encoding="utf-8")
    application.save_status(state="skipped", reason=reason)
    history.set_status(application.candidate.id, application.folder.name, status)
    return f"skipped: {reason}"


def _error_text(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


@dataclass
class Mail:
    """The e-mail of one application, and what is recorded about it."""
    application: Application
    recipient: str
    message: EmailMessage
    attachment: str
    sent_at: str = ""

    @classmethod
    def build(cls, application: Application, recipient: str, draft: bool) -> "Mail":
        candidate = application.candidate
        attachment = build_pdf(application)
        subject, _ = split_letter(application.letter_path.read_text(encoding="utf-8"))
        sender = (candidate.mailbox or {}).get("address")
        message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment, draft=draft)
        return cls(application, recipient, message, attachment.name)

    def save_draft(self) -> str:
        path = self.application.folder / "draft.eml"
        save_eml(self.message, path)
        return f"dry run: {path} for {self.recipient}"

    def mark_sending(self) -> None:
        """Before the send: if the server stops now, nobody knows whether the mail left, so it must never be sent again.
        The copy is saved first: its Message-ID is what links a reply or a bounce to this application."""
        save_eml(self.message, self.application.folder / "sent.eml")
        self.sent_at = datetime.now().isoformat(timespec="seconds")
        self.application.save_status(state="sending", recipient=self.recipient, attachment=self.attachment, sent_at=self.sent_at, sent_id=str(self.message["Message-ID"]))

    def send(self, env: dict[str, str]) -> None:
        candidate = self.application.candidate
        mailbox = candidate.mailbox or {}
        try:
            send_message(self.message, mailbox.get("provider") or "", mailbox.get("address"), env[password_key(candidate.id)])
        except DeliveryUnknown as error:  # the state stays "sending": it counts as sent today and is never sent again
            self.application.save_status(error=_error_text(error))
            raise
        except Exception as error:
            (self.application.folder / "sent.eml").unlink(missing_ok=True)
            self.application.save_status(state="error", error=_error_text(error), sent_at=None, sent_id=None)
            raise

    def mark_sent(self) -> None:
        """Kept out of send(): an error here must not make the callers believe the mail did not leave."""
        self.application.save_status(state="sent", sent_at=self.sent_at)


def _unusable_offer(application: Application, offer_text: str, jobs: JobSearchClient) -> tuple[str, str] | None:
    """The history status and the reason when nothing can be sent for this offer."""
    offer_file = application.folder / "offer.md"
    if "(description not available)" in offer_text:
        offer_file.unlink()
        if jobs.last_detail_status == "not_found":
            return "unavailable", "offer no longer online"
        raise RuntimeError("offer details could not be downloaded, tried again at the next run")
    if not parse_offer(offer_file).get("employer"):
        return "skipped", "no employer name in the ad"
    return None


def _write_letter(application: Application, offer_text: str, start: str, writer) -> tuple[str, str] | None:
    """Writes letter.txt, from the template or with the API. Returns the history status and the reason when there is no good letter."""
    candidate, folder = application.candidate, application.folder
    if writer is None:
        details = parse_offer(folder / "offer.md") | ({"start": start} if start else {})
        template = load_template(candidate)
        letter = build_letter(template, candidate, details, offer_text)
        mail = build_mail(template, candidate, details, offer_text)
        if mail and not letter.startswith(SKIP_PREFIX):
            (folder / "email.txt").write_text(mail + "\n", encoding="utf-8")
    else:
        letter = generate_letter(writer, candidate, offer_text, candidate_documents(candidate), _examples(candidate))
    if letter.startswith(SKIP_PREFIX):
        return "skipped", letter[len(SKIP_PREFIX):].strip()
    problems = letter_problems(letter, candidate)
    if problems:
        (folder / "letter_rejected.txt").write_text(letter + "\n", encoding="utf-8")
        return "letter_failed", "generated letter failed checks: " + "; ".join(problems)
    application.letter_path.write_text(letter + "\n", encoding="utf-8")
    return None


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
    refnr = entry["refnr"]
    start = date.fromisoformat(entry["start"]).strftime("%d.%m.%Y") if entry.get("start") else ""
    offer = SelectedOffer(candidate, refnr, entry.get("title", ""), entry.get("employer", ""), entry.get("city", ""), start, entry["email"])
    jobs.last_detail_status = ""
    prepare_letters([offer], jobs)
    application = Application(candidate, offer.folder)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    left_out = _unusable_offer(application, offer_text, jobs)
    if not left_out and not application.letter_path.exists():
        left_out = _write_letter(application, offer_text, start, writer)
    if left_out:
        return False, _skip(application, history, *left_out)

    recipient = first_email(entry["email"])
    mail = Mail.build(application, recipient, draft=dry_run)
    if dry_run:
        message = mail.save_draft()
        application.save_status(state="dry_run", recipient=recipient, attachment=mail.attachment)
        return False, message
    # A DNS outage (None) does not stop the send; only a domain that clearly takes no mail does.
    if domain_receives_mail(recipient) is False:
        return False, _skip(application, history, "skipped", f"address {recipient}: the domain does not receive mail")

    mail.mark_sending()
    history.set_status(candidate.id, refnr, "selected")
    history.save()
    try:
        mail.send(env)
    except smtplib.SMTPRecipientsRefused:
        return False, _skip(application, history, "skipped", f"address {recipient} refused by the mail server")
    except DeliveryUnknown:
        raise
    except Exception:
        history.set_status(candidate.id, refnr, "new")
        raise
    mail.mark_sent()
    history.set_status(candidate.id, refnr, "applied")
    history.save()
    return True, f"sent to {recipient}"


def send_priority(target: Target, candidate: Candidate, history: History, priority: PriorityList, env: dict[str, str], dry_run: bool = False) -> tuple[bool, str]:
    """Sends an approved priority application. The text was reviewed by a person, so it is sent as it is."""
    application = Application(candidate, priority.folder(target))
    if not application.letter_path.exists():
        if not dry_run:
            priority.set_state(target, ERROR, "the letter is missing")
        return False, "not sent: the letter is missing"
    recipient = target.email
    mail = Mail.build(application, recipient, draft=dry_run)
    if dry_run:
        return False, mail.save_draft()
    if domain_receives_mail(recipient) is False:
        priority.set_state(target, ERROR, "the address's domain does not receive mail")
        return False, f"not sent: the domain of {recipient} does not receive mail"

    mail.mark_sending()
    priority.set_state(target, SENDING)
    try:
        mail.send(env)
    except smtplib.SMTPRecipientsRefused:
        priority.set_state(target, ERROR, "address refused by the mail server")
        return False, f"not sent: address {recipient} refused by the mail server"
    except DeliveryUnknown:
        raise  # stays "sending": the app asks a person to look in the Sent folder
    except Exception as error:
        priority.set_state(target, ERROR, _error_text(error))
        raise
    mail.mark_sent()
    priority.set_state(target, SENT)
    history.record(candidate.id, target.refnr, target.employer, 0, email=recipient, title=f"Initiativbewerbung {target.occupation}", priority=True)
    history.set_status(candidate.id, target.refnr, "applied")
    history.save()
    return True, f"sent to {recipient}"
