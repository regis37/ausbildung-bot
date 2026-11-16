import email
import imaplib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email import policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from .applications import STATUS_FILE
from .config import DATA_DIR, Candidate
from .letters import LETTERS_DIR
from .mail import IMAP_HOSTS

REPLIES_FILE = DATA_DIR / "replies.json"
APPLIED_STATES = ("sent", "drafted", "eml")
FREE_MAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.de", "yahoo.fr", "web.de", "gmx.de", "gmx.net", "t-online.de",
    "outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.de", "freenet.de", "aol.com", "icloud.com", "mail.de",
}
REPLY_SUBJECT = re.compile(r"\bBewerbung|Vorstellungsgespräch|Einladung zum|Ihre Unterlagen|Absage|Zusage|Eingangsbestätigung", re.IGNORECASE)
MAX_LOOKBACK_DAYS = 60


@dataclass
class Application:
    folder: Path
    email: str
    employer: str
    applied: str


@dataclass
class Reply:
    message_id: str
    sender: str
    subject: str
    received: str
    snippet: str
    application: Application | None


def _status(folder: Path) -> dict:
    path = folder / STATUS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower()


def _base_domain(address: str) -> str:
    return ".".join(_domain(address).split(".")[-2:])


def applications(candidate: Candidate, letters_dir: Path = LETTERS_DIR) -> list[Application]:
    found = []
    for folder in (letters_dir / candidate.id).glob("*"):
        status = _status(folder)
        if status.get("state") in APPLIED_STATES and status.get("recipient"):
            employer = ""
            if (folder / "offer.md").exists():
                employer = next((line[12:].strip() for line in (folder / "offer.md").read_text(encoding="utf-8").splitlines() if line.startswith("- Employer:")), "")
            found.append(Application(folder, status["recipient"].lower(), employer, status.get("sent_at") or status.get("drafted_at") or ""))
    return found


def match_application(sender: str, subject: str, own_address: str, known: list[Application]) -> tuple[bool, Application | None]:
    sender = sender.lower()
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
    return bool(REPLY_SUBJECT.search(subject or "")), None


def _snippet(message: email.message.EmailMessage, limit: int = 700) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeDecodeError):
        return ""
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def fetch_replies(candidate: Candidate, password: str, known: list[Application], seen: set[str], today: date) -> list[Reply]:
    mailbox = candidate.mailbox or {}
    address, host = mailbox.get("address", ""), IMAP_HOSTS.get(mailbox.get("provider") or "")
    if not known or not address or not host:
        return []
    first = min((a.applied[:10] for a in known if a.applied), default=today.isoformat())
    since = max(date.fromisoformat(first), today - timedelta(days=MAX_LOOKBACK_DAYS))
    connection = imaplib.IMAP4_SSL(host)
    replies = []
    try:
        connection.login(address, password)
        connection.select("INBOX", readonly=True)
        status, data = connection.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        numbers = data[0].split() if status == "OK" and data and data[0] else []
        for number in numbers:
            status, parts = connection.fetch(number, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID DATE)])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            header = email.message_from_bytes(parts[0][1], policy=policy.default)
            message_id = str(header.get("Message-ID", "")).strip() or f"{address}:{number.decode()}"
            if message_id in seen:
                continue
            sender = parseaddr(str(header.get("From", "")))[1]
            subject = str(header.get("Subject", ""))
            is_reply, application = match_application(sender, subject, address, known)
            if not is_reply:
                continue
            status, parts = connection.fetch(number, "(BODY.PEEK[])")
            body = email.message_from_bytes(parts[0][1], policy=policy.default) if status == "OK" and parts and isinstance(parts[0], tuple) else header
            try:
                received = parsedate_to_datetime(str(header.get("Date"))).replace(tzinfo=None).isoformat(timespec="minutes")
            except (TypeError, ValueError):
                received = datetime.now().isoformat(timespec="minutes")
            replies.append(Reply(message_id, sender, subject, received, _snippet(body), application))
    finally:
        try:
            connection.logout()
        except Exception:
            pass
    return replies


def load_seen(path: Path = REPLIES_FILE) -> dict[str, list[str]]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_seen(seen: dict[str, list[str]], path: Path = REPLIES_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(seen, indent=2, ensure_ascii=False), encoding="utf-8")


def record_reply(reply: Reply) -> None:
    if reply.application is None:
        return
    path = reply.application.folder / STATUS_FILE
    status = _status(reply.application.folder)
    if status.get("reply_at"):
        return
    status.update(reply_at=reply.received, reply_from=reply.sender, reply_subject=reply.subject)
    path.write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")


def notification(candidate: Candidate, reply: Reply) -> tuple[str, str]:
    about = f"{reply.application.employer} ({reply.application.email})" if reply.application else "unknown (matched by subject)"
    subject = f"ausbildung-bot: {candidate.name} received a reply from {reply.sender}"
    body = "\n".join([
        f"{candidate.name} received an e-mail that looks like a reply to an application.",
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


def _sent_folder(connection: imaplib.IMAP4_SSL) -> str | None:
    status, folders = connection.list()
    for raw in folders or [] if status == "OK" else []:
        line = raw.decode(errors="ignore")
        if "\\Sent" in line:
            name = line.rsplit(' "/" ', 1)[-1].rsplit(' "." ', 1)[-1].strip()
            return name if name.startswith('"') else f'"{name}"'
    return None


def sync_sent_drafts(candidate: Candidate, password: str, letters_dir: Path = LETTERS_DIR) -> list[Path]:
    mailbox = candidate.mailbox or {}
    address, host = mailbox.get("address", ""), IMAP_HOSTS.get(mailbox.get("provider") or "")
    drafts = [f for f in (letters_dir / candidate.id).glob("*") if _status(f).get("state") in ("drafted", "eml") and _status(f).get("recipient")]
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
            status = _status(draft)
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
            status.update(state="sent", sent_at=sent_at)
            (draft / STATUS_FILE).write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")
            updated.append(draft)
    finally:
        try:
            connection.logout()
        except Exception:
            pass
    return updated
