import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import DOCUMENTS_DIR, Candidate
from .letters import LETTERS_DIR
from .mail import build_message, load_env, password_key, save_eml, upload_draft
from .pdf import display_name, merge_pdfs, render_letter

STATUS_FILE = "status.json"
NUMBERED_DOCUMENT = re.compile(r"^\d+[_\- ]")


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
        path = self.folder / STATUS_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    @property
    def recipient(self) -> list[str]:
        override = self.folder / "recipient.txt"
        if override.exists():
            return [line.strip() for line in override.read_text(encoding="utf-8").splitlines() if line.strip()]
        offer = self.offer
        return [offer.get("employer", "")] + [part.strip() for part in offer.get("address", "").split(",") if part.strip()]

    def save_status(self, **values) -> None:
        status = self.status | values
        (self.folder / STATUS_FILE).write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")


def parse_offer(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# ") and "title" not in data:
            data["title"] = line[2:].strip()
        match = re.match(r"^- ([A-Za-z ]+): (.*)$", line)
        if match:
            data[match.group(1).strip().lower()] = match.group(2).strip()
    return data


def split_letter(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    if lines and lines[0].lower().startswith("betreff:"):
        return lines[0].split(":", 1)[1].strip(), "\n".join(lines[1:]).strip()
    return "Bewerbung um einen Ausbildungsplatz", text.strip()


def candidate_documents(candidate: Candidate, documents_dir: Path = DOCUMENTS_DIR) -> list[Path]:
    folder = documents_dir / candidate.id
    return sorted(p for p in folder.glob("*.pdf") if NUMBERED_DOCUMENT.match(p.name))


def find_applications(candidates: list[Candidate], letters_dir: Path = LETTERS_DIR) -> list[Application]:
    found = []
    for candidate in candidates:
        for folder in sorted((letters_dir / candidate.id).glob("*")):
            if (folder / "letter.txt").exists() and not (folder / "skipped.txt").exists():
                found.append(Application(candidate, folder))
    return found


def safe_name(value: str) -> str:
    for source, target in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        value = value.replace(source, target)
    return re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_")[:40].rstrip("_")


def build_pdf(application: Application) -> Path:
    candidate = application.candidate
    offer = application.offer
    subject, body = split_letter(application.letter_path.read_text(encoding="utf-8"))
    recipient = application.recipient
    cover = render_letter(candidate.profile, recipient, subject, body, application.folder / "Anschreiben.pdf")
    output = application.folder / f"Bewerbung_{safe_name(display_name(candidate.profile))}_{safe_name(recipient[0])}.pdf"
    return merge_pdfs([cover, *candidate_documents(candidate)], output)


def salutation(letter_body: str) -> str:
    for line in letter_body.splitlines():
        if line.startswith("Sehr geehrte"):
            return line.strip()
    return "Sehr geehrte Damen und Herren,"


def email_body(application: Application, letter_body: str) -> str:
    title = re.sub(r"\s*\((m/w/d|w/m/d|m/w/x)\)", "", application.offer.get("title", "")).strip()
    return (
        f"{salutation(letter_body)}\n\n"
        f"anbei sende ich Ihnen meine Bewerbungsunterlagen für den Ausbildungsplatz „{title}“ "
        "als eine PDF-Datei (Anschreiben, Lebenslauf und Zeugnisse).\n\n"
        "Ich lebe derzeit noch in Kamerun und stehe Ihnen sehr gerne für ein Vorstellungsgespräch "
        "per Video zur Verfügung.\n\n"
        "Mit freundlichen Grüßen\n\n"
        f"{display_name(application.candidate.profile)}\n"
    )


def first_email(value: str) -> str | None:
    match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", value or "")
    return match.group(0) if match else None


def create_draft(application: Application, env: dict[str, str] | None = None) -> str:
    env = load_env() if env is None else env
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
    message = build_message(display_name(candidate.profile), sender, recipient, subject, email_body(application, body), attachment)
    password = env.get(password_key(candidate.id))
    now = datetime.now().isoformat(timespec="seconds")
    if password:
        folder = upload_draft(message, provider, sender, password)
        application.save_status(state="drafted", recipient=recipient, attachment=attachment.name, drafted_at=now, mailbox_folder=folder)
        return f"draft created in {sender} ({folder}) for {recipient}"
    eml = save_eml(message, application.folder / "draft.eml")
    application.save_status(state="eml", recipient=recipient, attachment=attachment.name, drafted_at=now)
    return f"no password in .env ({password_key(candidate.id)}): saved {eml.name} for {recipient}"
