"""Priority list: employers chosen by hand, sent before the job-board offers once a person approved the draft."""
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..config import Candidate
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.messages import Message
from ..core.templates import build_letter, build_mail, load_template, template_path
from ..storage import SqliteStorage, Storage
from ..storage.history import History, employer_key
from .applications import first_email, parse_offer
from .portal_claims import OPEN, PortalClaims

DRAFT, APPROVED, SENDING, SENT, MANUAL, DONE_BY_HAND, ERROR, REMOVED = "draft", "approved", "sending", "sent", "manual", "done_by_hand", "error", "removed"
ACTIVE_STATES = (DRAFT, APPROVED, SENDING, MANUAL, ERROR)
STATE_LABELS = {
    DRAFT: "to review", APPROVED: "approved", SENDING: "sending interrupted",
    SENT: "sent", MANUAL: "on their website", DONE_BY_HAND: "done by hand", ERROR: "not sent", REMOVED: "withdrawn",
}
COLUMNS = "id, candidate, position, employer, occupation, email, link, address, salutation, about, personal, state, note, created_at, created_by, approved_at, approved_by, sent_at"
TEXT_LIMITS = {"employer": 150, "occupation": 80, "email": 150, "link": 500, "address": 200, "salutation": 120, "about": 1500, "personal": 1500}
SALUTATION = re.compile(r"^Sehr geehrte(?:r)? \S.*,$")
FOLDER_PREFIX = "prio-"


@dataclass(frozen=True)
class Target:
    id: int
    candidate: str
    position: int
    employer: str
    occupation: str
    email: str | None
    link: str
    address: str
    salutation: str
    about: str
    personal: str
    state: str
    note: str
    created_at: str
    created_by: int | None
    approved_at: str | None
    approved_by: int | None
    sent_at: str | None

    @property
    def refnr(self) -> str:
        return f"{FOLDER_PREFIX}{self.id}"

    @property
    def label(self) -> str:
        return STATE_LABELS.get(self.state, self.state)

    @property
    def editable(self) -> bool:
        return self.state in (DRAFT, APPROVED, MANUAL, ERROR)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def is_priority_folder(name: str) -> bool:
    return name.startswith(FOLDER_PREFIX)


def clean_fields(fields: dict) -> tuple[dict, list[str]]:
    values = {name: " ".join(str(fields.get(name) or "").split()) if name not in ("about", "personal") else str(fields.get(name) or "").strip() for name in TEXT_LIMITS}
    errors = [Message("the field {name} is too long", name=name) for name, limit in TEXT_LIMITS.items() if len(values[name]) > limit]
    if not values["employer"]:
        errors.append("the employer name is missing")
    if not values["occupation"]:
        errors.append("the training is missing")
    if values["email"]:
        email = first_email(values["email"])
        if email != values["email"]:
            errors.append("the e-mail address is not valid")
    if values["link"] and not re.match(r"https?://", values["link"]):
        errors.append("the link must start with http:// or https://")
    if values["salutation"] and not SALUTATION.match(values["salutation"]):
        errors.append("the salutation must look like “Sehr geehrte Frau Name,” or “Sehr geehrter Herr Name,” (with the comma)")
    if not values["email"] and not values["link"]:
        errors.append("give an e-mail address, or the link to their application page")
    return values, errors


class PriorityList:
    def __init__(self, store: SqliteStorage):
        self.store = store
        self.connection = store.connection

    @classmethod
    def of(cls, store: Storage) -> "PriorityList | None":
        return cls(store) if isinstance(store, SqliteStorage) else None

    def _rows(self, where: str, args: tuple) -> list[Target]:
        return [Target(*row) for row in self.connection.execute(f"SELECT {COLUMNS} FROM priority_targets WHERE {where} ORDER BY position, id", args)]

    def get(self, candidate_id: str, target_id: int) -> Target | None:
        found = self._rows("candidate = ? AND id = ?", (candidate_id, target_id))
        return found[0] if found else None

    def for_candidate(self, candidate_id: str, include_removed: bool = False) -> list[Target]:
        if include_removed:
            return self._rows("candidate = ?", (candidate_id,))
        return self._rows("candidate = ? AND state != ?", (candidate_id, REMOVED))

    def approved(self, candidate_id: str) -> list[Target]:
        return self._rows("candidate = ? AND state = ? AND email IS NOT NULL", (candidate_id, APPROVED))

    def reserved_emails(self) -> set[str]:
        rows = self.connection.execute(f"SELECT email FROM priority_targets WHERE email IS NOT NULL AND state IN ({','.join('?' * len(ACTIVE_STATES))})", ACTIVE_STATES)
        return {row[0].lower() for row in rows}

    def duplicates(self, values: dict, history: History, ignore_id: int | None = None) -> list[str]:
        """Warnings when someone already applied there, through the job board or the priority list."""
        warnings = []
        email = (values.get("email") or "").lower()
        if email and email in {taken_email.lower() for taken_email in history.taken_emails()}:
            warnings.append(Message("an application was already sent to {email}", email=email))
        key = employer_key(values.get("employer", ""))
        if key and key in history.taken_employers():
            warnings.append(Message("{employer} already received an application", employer=values["employer"]))
        for target in self._rows("state != ?", (REMOVED,)):
            if target.id == ignore_id:
                continue
            if (email and (target.email or "").lower() == email) or employer_key(target.employer) == key:
                warnings.append(Message(
                    "already on the priority list of {candidate} ({employer}, {state})",
                    candidate=target.candidate, employer=target.employer, state=Message(target.label),
                ))
        holder = PortalClaims(self.store).holder(values.get("employer", ""))
        if holder and not (holder.state == OPEN and holder.candidate == values.get("candidate")):
            warnings.append(Message("an application is in progress, or was just sent, on the portal of {employer}", employer=values["employer"]))
        return warnings

    def add(self, candidate: Candidate, values: dict, user_id: int | None) -> Target:
        position = self.connection.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM priority_targets WHERE candidate = ?", (candidate.id,)).fetchone()[0]
        state = DRAFT if values["email"] else MANUAL
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO priority_targets (candidate, position, employer, occupation, email, link, address, salutation, about, personal, state, note, created_at, created_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)",
                (candidate.id, position, values["employer"], values["occupation"], values["email"] or None, values["link"], values["address"],
                 values["salutation"], values["about"], values["personal"], state, _now(), user_id),
            )
        target = self.get(candidate.id, cursor.lastrowid)
        self.write_files(candidate, target)
        return target

    def update(self, candidate: Candidate, target: Target, values: dict) -> Target:
        state = target.state
        if state in (APPROVED, ERROR):
            state = DRAFT
        if state == DRAFT and not values["email"]:
            state = MANUAL
        elif state == MANUAL and values["email"]:
            state = DRAFT
        with self.connection:
            self.connection.execute(
                "UPDATE priority_targets SET employer = ?, occupation = ?, email = ?, link = ?, address = ?, salutation = ?, about = ?, personal = ?,"
                " state = ?, note = '', approved_at = NULL, approved_by = NULL WHERE id = ?",
                (values["employer"], values["occupation"], values["email"] or None, values["link"], values["address"], values["salutation"],
                 values["about"], values["personal"], state, target.id),
            )
        target = self.get(candidate.id, target.id)
        self.write_files(candidate, target, regenerate=True)
        return target

    def folder(self, target: Target) -> Path:
        return self.store.application_folder(target.candidate, target.refnr)

    def write_files(self, candidate: Candidate, target: Target, regenerate: bool = False) -> str:
        """Writes offer.md, then letter.txt and email.txt from the template. Returns why no letter was written, or ''."""
        folder = self.folder(target)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "offer.md").write_text(offer_text(candidate, target), encoding="utf-8")
        letter_file, mail_file = folder / "letter.txt", folder / "email.txt"
        if letter_file.exists() and not regenerate:
            return ""
        if not template_path(candidate, self.store.root / "templates").exists():
            self.set_note(target, "no letter template for this candidate")
            return "no letter template for this candidate"
        template = load_template(candidate, self.store.root / "templates")
        details = parse_offer(folder / "offer.md")
        letter = build_letter(template, candidate, details, target.about, spontaneous=True)
        if letter.startswith(SKIP_PREFIX):
            reason = letter[len(SKIP_PREFIX):].strip()
            self.set_note(target, reason)
            return reason
        letter_file.write_text(letter + "\n", encoding="utf-8")
        mail = build_mail(template, candidate, details, target.about, spontaneous=True)
        if mail:
            mail_file.write_text(mail + "\n", encoding="utf-8")
        elif mail_file.exists():
            mail_file.unlink()
        self.set_note(target, "")
        return ""

    def letter(self, target: Target) -> tuple[str, str]:
        folder = self.folder(target)

        def read(name: str) -> str:
            return (folder / name).read_text(encoding="utf-8").strip() if (folder / name).exists() else ""

        return read("letter.txt"), read("email.txt")

    def save_texts(self, candidate: Candidate, target: Target, letter: str, mail: str) -> list[str]:
        letter = letter.replace("\r\n", "\n").strip()
        mail = mail.replace("\r\n", "\n").strip()
        problems = letter_problems(letter, candidate)
        if len(letter) > 8000 or len(mail) > 3000:
            problems.append("the text is too long")
        if problems:
            return problems
        folder = self.folder(target)
        (folder / "letter.txt").write_text(letter + "\n", encoding="utf-8")
        if mail:
            (folder / "email.txt").write_text(mail + "\n", encoding="utf-8")
        elif (folder / "email.txt").exists():
            (folder / "email.txt").unlink()
        if target.state in (APPROVED, ERROR):
            self.set_state(target, DRAFT)
        return []

    def approve(self, candidate: Candidate, target: Target, user_id: int | None) -> list[str]:
        if target.state not in (DRAFT, ERROR):
            return [Message("approval not possible: {state}", state=Message(target.label))]
        if not target.email:
            return ["no e-mail address: apply on their website"]
        letter, _ = self.letter(target)
        problems = letter_problems(letter, candidate) if letter else ["no letter yet"]
        if problems:
            return problems
        with self.connection:
            self.connection.execute("UPDATE priority_targets SET state = ?, note = '', approved_at = ?, approved_by = ? WHERE id = ?", (APPROVED, _now(), user_id, target.id))
        return []

    def set_state(self, target: Target, state: str, note: str = "") -> None:
        sent_at = _now() if state in (SENT, DONE_BY_HAND) else None
        with self.connection:
            if state == DRAFT:
                self.connection.execute("UPDATE priority_targets SET state = ?, note = ?, approved_at = NULL, approved_by = NULL WHERE id = ?", (state, note, target.id))
            else:
                self.connection.execute("UPDATE priority_targets SET state = ?, note = ?, sent_at = COALESCE(?, sent_at) WHERE id = ?", (state, note, sent_at, target.id))

    def set_note(self, target: Target, note: str) -> None:
        with self.connection:
            self.connection.execute("UPDATE priority_targets SET note = ? WHERE id = ?", (note, target.id))

    def move(self, target: Target, step: int) -> None:
        targets = self.for_candidate(target.candidate)
        index = next(index for index, listed in enumerate(targets) if listed.id == target.id)
        other = index + step
        if not 0 <= other < len(targets):
            return
        order = [listed.id for listed in targets]
        order[index], order[other] = order[other], order[index]
        with self.connection:
            self.connection.executemany("UPDATE priority_targets SET position = ? WHERE id = ?", [(position, target_id) for position, target_id in enumerate(order, start=1)])


def offer_text(candidate: Candidate, target: Target) -> str:
    lines = [
        f"# Initiativbewerbung {target.occupation}",
        "",
        f"- Candidate: {candidate.name} ({candidate.id})",
        f"- Employer: {target.employer}",
        f"- Occupation: {target.occupation}",
        f"- Address: {target.address}",
        f"- Email: {target.email or '(apply on their website)'}",
        f"- Link: {target.link}",
        f"- Priority: {target.id}",
    ]
    if target.salutation:
        lines.append(f"- Salutation: {target.salutation}")
    if target.personal:
        lines.append(f"- Personal: {' '.join(target.personal.split())}")
    lines += ["", "## About the employer", "", target.about or "(no description)", ""]
    return "\n".join(lines)
