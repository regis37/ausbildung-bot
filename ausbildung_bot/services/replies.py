import email
import imaplib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email import policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from .. import storage
from ..config import Candidate
from ..core.reply_kinds import classify, classify_long, is_automatic_header
from ..integrations.mail import IMAP_HOSTS

APPLIED_STATES = ("sent", "sending", "drafted", "eml", "portal")  # "sending": interrupted, the mail may have left
FREE_MAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.de", "yahoo.fr", "web.de", "gmx.de", "gmx.net", "t-online.de",
    "outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.de", "freenet.de", "aol.com", "icloud.com", "mail.de",
}
REPLY_SUBJECT = re.compile(r"\bBewerbung|Vorstellungsgespräch|Einladung zum|Ihre Unterlagen|Absage|Zusage|Eingangsbestätigung", re.IGNORECASE)
MAX_LOOKBACK_DAYS = 60
LONG_TEXT = 4000  # characters read to classify a reply; only the first 700 are stored
QUOTE_START = re.compile(r"^\s*(?:-{2,}\s*(?:Ursprüngliche Nachricht|Original Message)|Von:|From:|Am .{5,80} schrieb|On .{5,80} wrote)", re.IGNORECASE | re.MULTILINE)


@dataclass
class Application:
    folder: Path
    email: str
    employer: str
    applied: str
    sent_id: str = ""


@dataclass
class Reply:
    message_id: str
    sender: str
    subject: str
    received: str
    snippet: str
    application: Application | None
    kind: str = ""
    raw: bytes = field(default=b"", repr=False)


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower()


def _base_domain(address: str) -> str:
    return ".".join(_domain(address).split(".")[-2:])


def sent_message_id(folder: Path) -> str:
    """The Message-ID of the e-mail we sent, read from the headers of sent.eml (or the draft) only."""
    for name in ("sent.eml", "draft.eml"):
        path = folder / name
        if not path.exists():
            continue
        with path.open("rb") as file:
            for line in file:
                if not line.strip():
                    break
                if line.lower().startswith(b"message-id:"):
                    return line.split(b":", 1)[1].strip().decode("ascii", "ignore")
    return ""


def applications(candidate: Candidate) -> list[Application]:
    store = storage.current()
    found = []
    for refnr, status in store.statuses(candidate.id).items():
        if status.get("state") in APPLIED_STATES and status.get("recipient"):
            folder = store.application_folder(candidate.id, refnr)
            employer = ""
            if (folder / "offer.md").exists():
                employer = next((line[12:].strip() for line in (folder / "offer.md").read_text(encoding="utf-8").splitlines() if line.startswith("- Employer:")), "")
            found.append(Application(folder, status["recipient"].lower(), employer, status.get("sent_at") or status.get("drafted_at") or "", sent_message_id(folder)))
    return found


def by_reference(text: str, known: list[Application]) -> Application | None:
    """The application whose sent Message-ID appears in text (In-Reply-To, References, or a bounce quoting our mail)."""
    for application in known:
        if application.sent_id and application.sent_id in text:
            return application
    return None


def match_application(sender: str, subject: str, own_address: str, known: list[Application], references: str = "", shared: bool = False, foreign_ids: tuple[str, ...] = ()) -> tuple[bool, Application | None]:
    """foreign_ids: Message-IDs sent from the same mailbox for other candidates. A reply to one of them is theirs."""
    sender = sender.lower()
    referenced = by_reference(references, known)
    if referenced:
        return True, referenced
    if references and any(sent_id and sent_id in references for sent_id in foreign_ids):
        return False, None
    if not sender or sender == own_address.lower():
        return False, None
    for application in known:
        if application.email == sender:
            return True, application
    domain = _domain(sender)
    if domain not in FREE_MAIL_DOMAINS:
        for application in known:
            if _base_domain(application.email) == _base_domain(sender):
                return True, application
    # In a mailbox shared by several candidates, a reply that names no application of this candidate may be another's:
    # it is only kept when the full message, read later, quotes our mail or names her.
    return bool(REPLY_SUBJECT.search(subject or "")), None


HIDDEN_HTML = re.compile(r"<(style|script|head)\b.*?</\1\s*>|<!--.*?-->", re.IGNORECASE | re.DOTALL)
META_CHARSET = re.compile(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9_-]+)", re.IGNORECASE)


def _undeclared(payload: bytes) -> str:
    """A part without a charset in its header (some Outlook HTML mails name it only in a <meta> tag): read as ASCII,
    every umlaut becomes \ufffd and "Leider müssen" is not recognised."""
    meta = META_CHARSET.search(payload[:4000])
    for charset in ([meta.group(1).decode()] if meta else []) + ["utf-8", "cp1252"]:
        try:
            return payload.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
    return payload.decode("utf-8", "replace")


def _snippet(message: email.message.EmailMessage, limit: int = 700) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content() if part.get_content_charset() else _undeclared(part.get_payload(decode=True) or b"")
    except (LookupError, UnicodeDecodeError):
        return ""
    if part.get_content_type() == "text/html":
        # rexx mails start with a <style> block: its CSS filled the 700-character snippet and hid « Leider » (21.12.2026).
        text = HIDDEN_HTML.sub(" ", text)
        text = re.sub(r"<[^>]+>", " ", text)
    quoted = QUOTE_START.search(text)
    if quoted and quoted.start() > 0:
        text = text[: quoted.start()]
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def names_candidate(candidate: Candidate, text: str) -> bool:
    surname = (candidate.profile.get("full_name") or candidate.name).split()[-1]
    return len(surname) > 2 and re.search(rf"\b{re.escape(surname)}\b", text, re.IGNORECASE) is not None


def fetch_replies(candidate: Candidate, password: str, known: list[Application], seen: set[str], today: date, shared: bool = False, foreign_ids: tuple[str, ...] = ()) -> list[Reply]:
    mailbox = candidate.mailbox or {}
    address, host = mailbox.get("address", ""), IMAP_HOSTS.get(mailbox.get("provider") or "")
    if not known or not address or not host:
        return []
    first = min((application.applied[:10] for application in known if application.applied), default=today.isoformat())
    since = max(date.fromisoformat(first), today - timedelta(days=MAX_LOOKBACK_DAYS))
    connection = imaplib.IMAP4_SSL(host)
    replies = []
    try:
        connection.login(address, password)
        # The spam folder too: a bounce of 17.12.2026 (Jonas, charleston.de) was only there.
        for folder in ["INBOX", *filter(None, [_spam_folder(connection)])]:
            replies += _read_folder(connection, folder, candidate, address, known, seen, since, shared, foreign_ids)
    finally:
        try:
            connection.logout()
        except Exception:
            pass
    return replies


def _read_folder(connection, folder: str, candidate: Candidate, address: str, known: list[Application], seen: set[str], since: date, shared: bool, foreign_ids: tuple[str, ...]) -> list[Reply]:
    in_spam = folder != "INBOX"
    replies = []
    status, _ = connection.select(folder, readonly=True)
    if status != "OK":
        return []
    status, data = connection.search(None, "SINCE", since.strftime("%d-%b-%Y"))
    numbers = data[0].split() if status == "OK" and data and data[0] else []
    for number in numbers:
        status, parts = connection.fetch(number, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID DATE IN-REPLY-TO REFERENCES)])")
        if status != "OK" or not parts or not isinstance(parts[0], tuple):
            continue
        header = email.message_from_bytes(parts[0][1], policy=policy.default)
        fallback_id = f"{address}:{folder}:{number.decode()}" if in_spam else f"{address}:{number.decode()}"
        message_id = str(header.get("Message-ID", "")).strip() or fallback_id
        if message_id in seen:
            continue
        sender = parseaddr(str(header.get("From", "")))[1]
        subject = str(header.get("Subject", ""))
        references = f"{header.get('In-Reply-To', '')} {header.get('References', '')}"
        is_reply, application = match_application(sender, subject, address, known, references, foreign_ids=foreign_ids)
        if not is_reply:
            continue
        # Matched only because the sender's domain is the same (another person of a big employer such as Asklepios):
        # in a shared mailbox that may be another candidate's employer, so the reply must name this candidate.
        by_domain_only = application is not None and application.email != sender.lower() and by_reference(references, known) is None
        status, parts = connection.fetch(number, "(BODY.PEEK[])")
        raw = parts[0][1] if status == "OK" and parts and isinstance(parts[0], tuple) else b""
        body = email.message_from_bytes(raw, policy=policy.default) if raw else header
        text = f"{subject} {_snippet(body, LONG_TEXT)}"
        named = names_candidate(candidate, text) if shared else True
        # A bounce from postmaster@ names no one, but it quotes the address we wrote to (charleston.de, 17.12.2026).
        if shared and by_domain_only and not named and application.email not in text.lower():
            application = None
        if application is None:
            application = by_reference(raw.decode("utf-8", "ignore"), known)
        if shared and application is None and not named:
            continue
        if in_spam and application is None:  # a subject with « Bewerbung » alone is not enough in the spam folder
            continue
        try:
            # In local time like sent_at: Google's bounces are dated -0800, Outlook's replies +0000.
            received = parsedate_to_datetime(str(header.get("Date"))).astimezone().replace(tzinfo=None).isoformat(timespec="minutes")
        except (TypeError, ValueError):
            received = datetime.now().isoformat(timespec="minutes")
        snippet = _snippet(body)
        kind = classify_long(subject, snippet, _snippet(body, LONG_TEXT), is_automatic_header(body))
        replies.append(Reply(message_id, sender, subject, received, snippet, application, kind, raw))
    return replies


SPAM_NAME = re.compile(r"spam|junk|bulk", re.IGNORECASE)


def _spam_folder(connection: imaplib.IMAP4_SSL) -> str | None:
    """Gmail: [Gmail]/Spam (flag \\Junk), Yahoo: Bulk."""
    status, folders = connection.list()
    lines = [raw.decode(errors="ignore") for raw in (folders or [] if status == "OK" else [])]
    for line in sorted(lines, key=lambda line: "\\Junk" not in line):
        name = line.rsplit(' "/" ', 1)[-1].rsplit(' "." ', 1)[-1].strip()
        if "\\Junk" in line or SPAM_NAME.search(name.strip('"')):
            return name if name.startswith('"') else f'"{name}"'
    return None


def read_texts(candidate: Candidate, password: str, wanted: list[tuple[str, str, str]]) -> dict[str, tuple[str, str, bool]]:
    mailbox = candidate.mailbox or {}
    address, host = mailbox.get("address", ""), IMAP_HOSTS.get(mailbox.get("provider") or "")
    if not wanted or not address or not host:
        return {}
    found = {}
    connection = imaplib.IMAP4_SSL(host)
    try:
        connection.login(address, password)
        connection.select("INBOX", readonly=True)
        for key, sender, received in wanted:
            day = date.fromisoformat(received[:10])
            status, data = connection.search(None, "FROM", f'"{sender}"', "SINCE", day.strftime("%d-%b-%Y"), "BEFORE", (day + timedelta(days=1)).strftime("%d-%b-%Y"))
            numbers = data[0].split() if status == "OK" and data and data[0] else []
            if not numbers:
                continue
            status, parts = connection.fetch(numbers[0], "(BODY.PEEK[])")
            if status == "OK" and parts and isinstance(parts[0], tuple):
                message = email.message_from_bytes(parts[0][1], policy=policy.default)
                found[key] = (_snippet(message), _snippet(message, LONG_TEXT), is_automatic_header(message))
    finally:
        try:
            connection.logout()
        except Exception:
            pass
    return found


def record_reply(candidate_id: str, reply: Reply) -> None:
    if reply.application is None:
        return
    from .reply_log import status_values

    store = storage.current()
    refnr = reply.application.folder.name
    values = status_values(store.status(candidate_id, refnr), reply.received, reply.sender, reply.subject, reply.kind or classify(reply.subject, reply.snippet))
    if values:
        store.update_status(candidate_id, refnr, **values)


KIND_LABELS = {"invitation": "Invitation", "rejection": "Rejection", "acknowledgement": "Acknowledgement", "out_of_office": "Out of office", "other": "Reply"}


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind or "other", "Reply")


def notification(candidate: Candidate, reply: Reply) -> tuple[str, str]:
    about = f"{reply.application.employer} ({reply.application.email})" if reply.application else "unknown (matched by subject)"
    subject = f"ausbildung-bot: {kind_label(reply.kind)} for {candidate.name} from {reply.sender}"
    body = "\n".join([
        f"{candidate.name} received an e-mail that looks like a reply to an application ({kind_label(reply.kind).lower()}).",
        "",
        f"From: {reply.sender}",
        f"Date: {reply.received.replace('T', ' ')}",
        f"Subject: {reply.subject}",
        f"Application: {about}",
        "",
        reply.snippet,
        "",
        f"Read and answer it in {candidate.name}'s mailbox ({(candidate.mailbox or {}).get('address', '')}).",
    ])
    return subject, body


def forward_intro(candidate: Candidate, reply: Reply) -> tuple[str, str]:
    about = f"{reply.application.employer} ({reply.application.email})" if reply.application else "matched by its subject"
    subject = f"[{kind_label(reply.kind)}] {candidate.name}: {reply.subject}"
    body = "\n".join([
        f"Reply received by {candidate.name} ({(candidate.mailbox or {}).get('address', '')}), forwarded by ausbildung-bot.",
        "",
        f"From: {reply.sender}",
        f"Date: {reply.received.replace('T', ' ')}",
        f"Application: {about}",
        f"Type: {kind_label(reply.kind)}",
        "",
        "The employer's e-mail is below; its files and the full original (.eml) are attached. Answer from the candidate's mailbox so the employer sees the right sender.",
    ])
    return subject, body


def _sent_folder(connection: imaplib.IMAP4_SSL) -> str | None:
    status, folders = connection.list()
    for raw in folders or [] if status == "OK" else []:
        line = raw.decode(errors="ignore")
        if "\\Sent" in line:
            name = line.rsplit(' "/" ', 1)[-1].rsplit(' "." ', 1)[-1].strip()
            return name if name.startswith('"') else f'"{name}"'
    return None


def sync_sent_drafts(candidate: Candidate, password: str) -> list[Path]:
    store = storage.current()
    mailbox = candidate.mailbox or {}
    address, host = mailbox.get("address", ""), IMAP_HOSTS.get(mailbox.get("provider") or "")
    drafts = [
        store.application_folder(candidate.id, refnr)
        for refnr, status in store.statuses(candidate.id).items()
        if status.get("state") in ("drafted", "eml") and status.get("recipient")
    ]
    if not drafts or not address or not host:
        return []
    updated = []
    connection = imaplib.IMAP4_SSL(host)
    try:
        connection.login(address, password)
        folder = _sent_folder(connection)
        if not folder:
            return []
        connection.select(folder, readonly=True)
        for draft in drafts:
            status = store.status(candidate.id, draft.name)
            result, data = connection.search(None, "TO", f'"{status["recipient"]}"')
            numbers = data[0].split() if result == "OK" and data and data[0] else []
            if not numbers:
                continue
            result, parts = connection.fetch(numbers[0], "(BODY.PEEK[HEADER.FIELDS (DATE)])")
            sent_at = status.get("drafted_at", "")
            if result == "OK" and parts and isinstance(parts[0], tuple):
                try:
                    header = email.message_from_bytes(parts[0][1], policy=policy.default)
                    sent_at = parsedate_to_datetime(str(header.get("Date"))).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
                except (TypeError, ValueError):
                    pass
            store.update_status(candidate.id, draft.name, state="sent", sent_at=sent_at)
            updated.append(draft)
    finally:
        try:
            connection.logout()
        except Exception:
            pass
    return updated
