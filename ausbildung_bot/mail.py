import imaplib
import re
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from .config import ROOT

ENV_FILE = ROOT / ".env"
IMAP_HOSTS = {
    "gmail": "imap.gmail.com",
    "yahoo": "imap.mail.yahoo.com",
    "outlook": "outlook.office365.com",
    "gmx": "imap.gmx.net",
    "web.de": "imap.web.de",
}
DRAFT_FOLDER_FALLBACKS = ("Drafts", "Draft", "[Gmail]/Drafts", "[Gmail]/Entw&APw-rfe", "Entw&APw-rfe")


def load_env(path: Path = ENV_FILE) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def password_key(candidate_id: str) -> str:
    return "MAIL_PASSWORD_" + re.sub(r"[^A-Z0-9]", "_", candidate_id.upper())


def build_message(sender_name: str, sender: str, recipient: str, subject: str, body: str, attachment: Path) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((sender_name, sender))
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid()
    message["X-Unsent"] = "1"
    message.set_content(body)
    message.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf", filename=attachment.name)
    return message


def save_eml(message: EmailMessage, path: Path) -> Path:
    path.write_bytes(bytes(message))
    return path


def _drafts_folder(connection: imaplib.IMAP4_SSL) -> str:
    status, folders = connection.list()
    if status == "OK":
        for raw in folders or []:
            line = raw.decode(errors="ignore")
            if "\\Drafts" in line:
                name = line.rsplit(' "/" ', 1)[-1].rsplit(' "." ', 1)[-1].strip()
                return name if name.startswith('"') else f'"{name}"'
        names = [raw.decode(errors="ignore") for raw in folders or []]
        for fallback in DRAFT_FOLDER_FALLBACKS:
            if any(name.endswith(f'"{fallback}"') or name.endswith(f" {fallback}") for name in names):
                return f'"{fallback}"'
    return '"Drafts"'


def upload_draft(message: EmailMessage, provider: str, address: str, password: str) -> str:
    host = IMAP_HOSTS.get(provider)
    if not host:
        raise ValueError(f"no IMAP host known for provider '{provider}'")
    connection = imaplib.IMAP4_SSL(host)
    try:
        connection.login(address, password)
        folder = _drafts_folder(connection)
        status, response = connection.append(folder, "(\\Draft)", imaplib.Time2Internaldate(time.time()), bytes(message))
        if status != "OK":
            raise RuntimeError(f"IMAP append failed: {response}")
        return folder.strip('"')
    finally:
        try:
            connection.logout()
        except Exception:
            pass
