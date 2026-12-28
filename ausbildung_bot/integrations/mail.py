import email
import html
import imaplib
import re
import smtplib
import socket
import ssl
import time
from email import policy
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

import dns.exception
import dns.resolver

from ..config import ROOT

HEADER_POLICY = policy.default.clone(max_line_length=998)
ENV_FILE = ROOT / ".env"
IMAP_HOSTS = {
    "gmail": "imap.gmail.com",
    "yahoo": "imap.mail.yahoo.com",
    "outlook": "outlook.office365.com",
    "gmx": "imap.gmx.net",
    "web.de": "imap.web.de",
}
SMTP_HOSTS = {
    "gmail": ("smtp.gmail.com", 465, True),
    "yahoo": ("smtp.mail.yahoo.com", 465, True),
    "outlook": ("smtp.office365.com", 587, False),
    "gmx": ("mail.gmx.net", 465, True),
    "web.de": ("smtp.web.de", 587, False),
}
DRAFT_FOLDER_FALLBACKS = ("Drafts", "Draft", "[Gmail]/Drafts", "[Gmail]/Entw&APw-rfe", "Entw&APw-rfe")


def domain_receives_mail(address: str, timeout: float = 10) -> bool | None:
    """Whether the address's domain takes mail: an MX record, or else an A/AAAA record (RFC 5321).
    False when the domain does not exist or has neither (or a "null MX"); None when DNS gives no clear answer."""
    domain = address.rsplit("@", 1)[-1].strip().rstrip(".")
    resolver = dns.resolver.Resolver()
    resolver.lifetime = timeout
    try:
        answer = resolver.resolve(domain, "MX")
        return any(str(record.exchange) != "." for record in answer)
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        pass
    except dns.exception.DNSException:
        return None
    for record_type in ("A", "AAAA"):
        try:
            resolver.resolve(domain, record_type)
            return True
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            continue
        except dns.exception.DNSException:
            return None
    return False


def load_env(path: Path | None = None) -> dict[str, str]:
    path = path or ENV_FILE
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


def build_message(sender_name: str, sender: str, recipient: str, subject: str, body: str, attachment: Path, draft: bool = True) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((sender_name, sender))
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1])
    if draft:
        message["X-Unsent"] = "1"
    message.set_content(body)
    message.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf", filename=attachment.name)
    message.policy = HEADER_POLICY
    return message


def build_text_message(sender: str, recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1])
    message.set_content(body)
    message.policy = HEADER_POLICY
    return message


def _part_text(part) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def html_to_text(markup: str) -> str:
    markup = re.sub(r"(?is)<(head|style|script)\b.*?</\1>", "", markup)
    markup = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h[1-6]|table|blockquote)>", "\n", markup)
    text = html.unescape(re.sub(r"<[^>]+>", "", markup)).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def readable_text(message: email.message.EmailMessage) -> str:
    """The body of an e-mail as plain, decoded text (the HTML part turned into text when there is no plain part)."""
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = _part_text(part)
    return html_to_text(text) if part.get_content_type() == "text/html" else text.strip()


def _files(message: email.message.EmailMessage) -> list[tuple[str, bytes, str]]:
    """The attached files of an e-mail, without the inline images of its HTML layout."""
    files = []
    for part in message.walk():
        name = part.get_filename()
        if not name or part.is_multipart() or (part.get_content_maintype() == "image" and part.get("Content-ID")):
            continue
        files.append((name, part.get_payload(decode=True) or b"", part.get_content_type()))
    return files


def build_forward(sender: str, recipient: str, subject: str, intro: str, original: bytes) -> EmailMessage:
    """Forward an employer's reply so any webmail shows it: its decoded text in the body, its files attached as files,
    and the untouched original as an .eml file (not as an embedded message, which Yahoo shows undecoded)."""
    parsed = email.message_from_bytes(original, policy=policy.default)
    header = [f"Subject: {parsed.get('Subject', '')}", f"From: {parsed.get('From', '')}", f"Date: {parsed.get('Date', '')}"]
    body = "\n".join([intro, "", "-" * 25 + " Original message " + "-" * 25, *header, "", readable_text(parsed) or "(no text: see the attached original)"])
    message = build_text_message(sender, recipient, subject, body)
    message.policy = policy.default
    for name, data, content_type in _files(parsed):
        maintype, _, subtype = content_type.partition("/")
        message.add_attachment(data, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=name)
    message.add_attachment(original, maintype="application", subtype="octet-stream", filename="original-message.eml")
    message.policy = HEADER_POLICY
    return message


def check_login(provider: str, address: str, password: str) -> None:
    server = SMTP_HOSTS.get(provider)
    if not server:
        raise ValueError(f"no SMTP host known for provider '{provider}'")
    host, port, implicit_tls = server
    context = ssl.create_default_context()
    if implicit_tls:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=60) as smtp:
            smtp.login(address, password)
    else:
        with smtplib.SMTP(host, port, timeout=60) as smtp:
            smtp.starttls(context=context)
            smtp.login(address, password)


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


def _decoded(value: str | None) -> str:
    return str(make_header(decode_header(value or ""))).strip()


def _remove_matching_drafts(connection: imaplib.IMAP4_SSL, folder: str, recipient: str, subject: str) -> int:
    connection.select(folder)
    status, data = connection.search(None, "TO", f'"{recipient}"')
    if status != "OK" or not data or not data[0]:
        return 0
    removed = 0
    for number in data[0].split():
        status, parts = connection.fetch(number, "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
        if status != "OK" or not parts or not isinstance(parts[0], tuple):
            continue
        header = email.message_from_bytes(parts[0][1])
        if _decoded(header["Subject"]) == subject:
            connection.store(number, "+FLAGS", "\\Deleted")
            removed += 1
    if removed:
        connection.expunge()
    return removed


def upload_draft(message: EmailMessage, provider: str, address: str, password: str, replace: bool = False) -> tuple[str, int]:
    host = IMAP_HOSTS.get(provider)
    if not host:
        raise ValueError(f"no IMAP host known for provider '{provider}'")
    connection = imaplib.IMAP4_SSL(host)
    try:
        connection.login(address, password)
        folder = _drafts_folder(connection)
        removed = _remove_matching_drafts(connection, folder, message["To"], _decoded(message["Subject"])) if replace else 0
        status, response = connection.append(folder, "(\\Draft)", imaplib.Time2Internaldate(time.time()), bytes(message))
        if status != "OK":
            raise RuntimeError(f"IMAP append failed: {response}")
        return folder.strip('"'), removed
    finally:
        try:
            connection.logout()
        except Exception:
            pass


class DeliveryUnknown(Exception):
    """The connection broke while the mail was being handed over: it may have left."""


def send_message(message: EmailMessage, provider: str, address: str, password: str) -> None:
    """DeliveryUnknown when nobody can tell whether the mail left; any other error means it did not."""
    server = SMTP_HOSTS.get(provider)
    if not server:
        raise ValueError(f"no SMTP host known for provider '{provider}'")
    host, port, implicit_tls = server
    context = ssl.create_default_context()
    accepted = False
    try:
        with _connect(host, port, implicit_tls, context) as smtp:
            if not implicit_tls:
                smtp.starttls(context=context)
            smtp.login(address, password)
            _hand_over(smtp, message)
            accepted = True
    except smtplib.SMTPException:
        if not accepted:  # an error while saying goodbye changes nothing: the server has the mail
            raise


def _hand_over(smtp: smtplib.SMTP, message: EmailMessage) -> None:
    try:
        smtp.send_message(message)
    except (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused, smtplib.SMTPNotSupportedError):
        raise  # the server clearly said no
    except OSError as error:  # timeout or lost connection, SMTPServerDisconnected included
        raise DeliveryUnknown(f"the mail may have left, check the Sent folder ({type(error).__name__}: {error})") from error


def _connect(host: str, port: int, implicit_tls: bool, context: ssl.SSLContext, attempts: int = 2, pause_seconds: float = 10) -> smtplib.SMTP:
    for attempt in range(1, attempts + 1):
        try:
            if implicit_tls:
                return smtplib.SMTP_SSL(host, port, context=context, timeout=60)
            return smtplib.SMTP(host, port, timeout=60)
        except (socket.gaierror, ConnectionRefusedError, ConnectionResetError):
            if attempt == attempts:
                raise
            time.sleep(pause_seconds)
