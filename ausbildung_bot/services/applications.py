import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import storage
from ..config import DOCUMENTS_DIR, Candidate
from ..integrations.mail import build_message, password_key, save_eml, upload_draft
from ..integrations.pdf import contact_lines, display_name, merge_pdfs, render_letter
from .secrets import runtime_env

NUMBERED_DOCUMENT = re.compile(r"^\d+[a-z]?[_\- ]", re.IGNORECASE)


@dataclass
class Application:
    candidate: Candidate
    folder: Path

    @property
    def offer(self) -> dict[str, str]:
        return parse_offer(self.folder / "offer.md")

    @property
    def letter_path(self) -> Path:
        return self.folder / "letter.txt"

    @property
    def status(self) -> dict:
        return storage.current().status(self.candidate.id, self.folder.name)

    @property
    def recipient(self) -> list[str]:
        override = self.folder / "recipient.txt"
        if override.exists():
            return [line.strip() for line in override.read_text(encoding="utf-8").splitlines() if line.strip()]
        offer = self.offer
        return [offer.get("employer", "")] + address_lines(offer.get("address", ""))

    def save_status(self, **values) -> None:
        storage.current().update_status(self.candidate.id, self.folder.name, **values)


def parse_offer(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# ") and "title" not in data:
            data["title"] = line[2:].strip()
        match = re.match(r"^- ([A-Za-z ]+): (.*)$", line)
        if match:
            data[match.group(1).strip().lower()] = match.group(2).strip()
    return data


def offer_details(folder: Path, status: dict) -> dict[str, str]:
    """The offer as written in offer.md, or what the status keeps of it once the files of a rejected application are deleted."""
    offer_file = folder / "offer.md"
    return parse_offer(offer_file) if offer_file.exists() else status.get("offer") or {}


def split_letter(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    if lines and lines[0].lower().startswith("betreff:"):
        return lines[0].split(":", 1)[1].strip(), "\n".join(lines[1:]).strip()
    return "Bewerbung um einen Ausbildungsplatz", text.strip()


def candidate_documents(candidate: Candidate, documents_dir: Path = DOCUMENTS_DIR) -> list[Path]:
    folder = documents_dir / candidate.id
    return sorted(path for path in folder.glob("*.pdf") if NUMBERED_DOCUMENT.match(path.name))


def find_applications(candidates: list[Candidate]) -> list[Application]:
    found = []
    for candidate in candidates:
        for folder in storage.current().application_folders(candidate.id):
            if (folder / "letter.txt").exists() and not (folder / "skipped.txt").exists():
                found.append(Application(candidate, folder))
    return found


def safe_name(value: str) -> str:
    for source, target in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        value = value.replace(source, target)
    return re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_")[:40].rstrip("_")


def clear_old_pdfs(folder: Path) -> None:
    for old in folder.glob("Bewerbung_*.pdf"):
        try:
            old.unlink()
        except OSError:
            pass


def build_pdf(application: Application) -> Path:
    candidate = application.candidate
    subject, body = split_letter(application.letter_path.read_text(encoding="utf-8"))
    recipient = application.recipient
    clear_old_pdfs(application.folder)
    cover = render_letter(candidate.profile, recipient, subject, body, application.folder / "Anschreiben.pdf")
    name = "_".join(filter(None, ["Bewerbung", safe_name(display_name(candidate.profile)), safe_name(recipient[0])]))
    output = application.folder / f"{name}.pdf"
    return merge_pdfs([cover, *candidate_documents(candidate)], output)


def address_lines(address: str) -> list[str]:
    parts = [part.strip() for part in address.split(",") if part.strip()]
    city = next((index for index, part in enumerate(parts) if re.match(r"\d{5}\b", part)), None)
    return parts if city is None else parts[: city + 1]


def email_body(letter_body: str, profile: dict | None = None) -> str:
    signature = contact_lines(profile)[1:] if profile else []
    return "\n".join([letter_body.strip(), *signature]) + "\n"


def message_body(application: Application) -> str:
    """The e-mail text: the short email.txt when the template has one, otherwise the whole letter."""
    mail = application.folder / "email.txt"
    if mail.exists():
        return email_body(mail.read_text(encoding="utf-8"), application.candidate.profile)
    _, body = split_letter(application.letter_path.read_text(encoding="utf-8"))
    return email_body(body, application.candidate.profile)


def first_email(value: str) -> str | None:
    match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", value or "")
    return match.group(0) if match else None


def create_draft(application: Application, env: dict[str, str] | None = None, replace: bool = False) -> str:
    env = runtime_env() if env is None else env
    candidate = application.candidate
    recipient = first_email(application.offer.get("email", ""))
    if not recipient:
        application.save_status(state="no_email")
        return "skipped: no e-mail address in the offer"
    sender = (candidate.mailbox or {}).get("address")
    provider = (candidate.mailbox or {}).get("provider") or ""
    if not sender:
        return "skipped: no mailbox address in the candidate profile"
    attachment = build_pdf(application)
    subject, body = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment)
    password = env.get(password_key(candidate.id))
    now = datetime.now().isoformat(timespec="seconds")
    sent_id = str(message["Message-ID"])
    if password:
        folder, removed = upload_draft(message, provider, sender, password, replace=replace)
        application.save_status(state="drafted", recipient=recipient, attachment=attachment.name, drafted_at=now, mailbox_folder=folder, sent_id=sent_id)
        replaced = f", replaced {removed} old draft(s)" if removed else ""
        return f"draft created in {sender} ({folder}) for {recipient}{replaced}"
    eml = save_eml(message, application.folder / "draft.eml")
    application.save_status(state="eml", recipient=recipient, attachment=attachment.name, drafted_at=now, sent_id=sent_id)
    return f"no password in .env ({password_key(candidate.id)}): saved {eml.name} for {recipient}"
