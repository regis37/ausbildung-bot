import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from ..candidates import FEDERAL_STATES, LANGUAGE_LEVELS, MAIL_PROVIDERS, NewCandidate, to_yaml_data
from ..storage import SqliteStorage

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.IGNORECASE)
MAX_TEXT = 200
MAX_ADDRESS = 400
MAX_KEYWORDS = 30
NUMBERED_PDF = re.compile(r"^\d+[a-z]?[_\- ].*\.pdf$", re.IGNORECASE)
CANDIDATE_TABLES = ("history", "application_status", "alerts", "seen_replies", "replies", "priority_targets")


@dataclass
class ProfileForm:
    first_name: str = ""
    last_name: str = ""
    full_name: str = ""
    domain: str = ""
    german_level: str = "B1"
    earliest_start: str = ""
    status: str = "active"
    phone: str = ""
    address: str = ""
    city: str = ""
    mailbox_provider: str = ""
    mailbox_address: str = ""
    forward_to: str = ""
    preferred_regions: tuple[str, ...] = ()
    excluded_regions: tuple[str, ...] = ()
    excluded_keywords: str = ""

    @classmethod
    def from_profile(cls, profile: dict) -> "ProfileForm":
        contact = profile.get("contact") or {}
        mailbox = profile.get("mailbox") or {}
        start = profile.get("earliest_start")
        return cls(
            full_name=profile.get("full_name") or "",
            domain=profile.get("domain") or "",
            german_level=profile.get("german_level") or "B1",
            earliest_start=start.isoformat() if isinstance(start, date) else str(start or ""),
            status=profile.get("status") or "active",
            phone=str(contact.get("phone") or ""),
            address=contact.get("address") or "",
            city=contact.get("city") or "",
            mailbox_provider=mailbox.get("provider") or "",
            mailbox_address=mailbox.get("address") or "",
            forward_to=profile.get("forward_to") or "",
            preferred_regions=tuple(profile.get("preferred_regions") or ()),
            excluded_regions=tuple(profile.get("excluded_regions") or ()),
            excluded_keywords=", ".join(profile.get("excluded_keywords") or ()),
        )

    def keywords(self) -> list[str]:
        return [k.strip() for k in self.excluded_keywords.split(",") if k.strip()][:MAX_KEYWORDS]

    def start_date(self) -> date | None:
        return date.fromisoformat(self.earliest_start) if self.earliest_start else None


def validate(form: ProfileForm, domains: list[str], creating: bool) -> list[str]:
    errors = []
    if creating and (not form.first_name.strip() or not form.last_name.strip()):
        errors.append("le prénom et le nom sont obligatoires")
    if form.domain not in domains:
        errors.append("choisis un domaine")
    if form.german_level not in LANGUAGE_LEVELS:
        errors.append("choisis un niveau d'allemand")
    if form.status not in ("active", "inactive"):
        errors.append("statut invalide")
    if form.mailbox_provider and form.mailbox_provider not in MAIL_PROVIDERS:
        errors.append("fournisseur de boîte mail inconnu")
    for label, value in (("adresse de la boîte mail", form.mailbox_address), ("adresse de transfert", form.forward_to)):
        if value and not EMAIL.fullmatch(value.strip()):
            errors.append(f"{label} invalide")
    try:
        start = form.start_date()
    except ValueError:
        errors.append("date de début invalide")
    else:
        if start and start <= date.today():
            errors.append("la date de début doit être dans le futur (le visa prend environ 5 mois)")
    for value in (form.first_name, form.last_name, form.full_name, form.phone, form.city, form.excluded_keywords):
        if len(value) > MAX_TEXT:
            errors.append("un champ est trop long")
            break
    if len(form.address) > MAX_ADDRESS:
        errors.append("l'adresse est trop longue")
    if any(region not in FEDERAL_STATES for region in form.preferred_regions + form.excluded_regions):
        errors.append("Land inconnu")
    return errors


def _clean(mapping: dict) -> dict:
    return {key: value for key, value in mapping.items() if value not in (None, "", [], {})}


def apply_form(profile: dict, form: ProfileForm) -> dict:
    updated = dict(profile)
    start = form.start_date()
    updated.update({
        "domain": form.domain,
        "german_level": form.german_level,
        "earliest_start": start.isoformat() if start else None,
        "status": form.status,
        "preferred_regions": list(form.preferred_regions),
        "excluded_regions": list(form.excluded_regions),
        "excluded_keywords": form.keywords(),
    })
    if form.full_name.strip():
        updated["full_name"] = form.full_name.strip()
    else:
        updated.pop("full_name", None)
    contact = dict(profile.get("contact") or {}) | {"phone": form.phone.strip(), "address": form.address.strip().replace("\r\n", "\n"), "city": form.city.strip()}
    updated["contact"] = _clean(contact)
    mailbox = dict(profile.get("mailbox") or {}) | {"provider": form.mailbox_provider or None, "address": form.mailbox_address.strip() or None}
    updated["mailbox"] = mailbox
    if form.forward_to.strip():
        updated["forward_to"] = form.forward_to.strip()
    else:
        updated.pop("forward_to", None)
    return _clean(updated) | {"mailbox": mailbox, "preferred_regions": updated["preferred_regions"], "excluded_regions": updated["excluded_regions"], "excluded_keywords": updated["excluded_keywords"]}


def changed_fields(before: dict, after: dict) -> list[str]:
    return sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))


def profile_path(store: SqliteStorage, candidate_id: str) -> Path:
    return store.candidates_dir / f"{candidate_id}.yaml"


def documents_dir(store: SqliteStorage, candidate_id: str) -> Path:
    return store.root / "documents" / candidate_id


def template_file(store: SqliteStorage, candidate_id: str) -> Path:
    return store.root / "templates" / f"{candidate_id}.yaml"


def read_profile(store: SqliteStorage, candidate_id: str) -> dict:
    return yaml.safe_load(profile_path(store, candidate_id).read_text(encoding="utf-8")) or {}


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def save_profile(store: SqliteStorage, candidate_id: str, profile: dict) -> None:
    write_atomic(profile_path(store, candidate_id), yaml.safe_dump(profile, sort_keys=False, allow_unicode=True))


def new_candidate_id(form: ProfileForm) -> str:
    return NewCandidate(form.first_name.strip(), form.last_name.strip(), form.domain, form.german_level).id


def create_profile(store: SqliteStorage, form: ProfileForm) -> str:
    new = NewCandidate(form.first_name.strip(), form.last_name.strip(), form.domain, form.german_level)
    candidate_id = new.id
    if not candidate_id or profile_path(store, candidate_id).exists():
        raise ValueError(f"une candidate avec l'identifiant '{candidate_id}' existe déjà")
    profile = apply_form(to_yaml_data(new) | {"auto_apply": False}, form)
    save_profile(store, candidate_id, profile)
    documents_dir(store, candidate_id).mkdir(parents=True, exist_ok=True)
    return candidate_id


def set_auto_apply(store: SqliteStorage, candidate_id: str, enabled: bool) -> None:
    save_profile(store, candidate_id, read_profile(store, candidate_id) | {"auto_apply": enabled})


def readiness(store: SqliteStorage, candidate_id: str, profile: dict, has_password: bool) -> dict[str, bool]:
    mailbox = profile.get("mailbox") or {}
    folder = documents_dir(store, candidate_id)
    documents = [p for p in folder.glob("*.pdf") if NUMBERED_PDF.match(p.name)] if folder.exists() else []
    return {
        "mailbox address": bool(mailbox.get("address") and mailbox.get("provider")),
        "mailbox password": has_password,
        "documents": bool(documents),
        "letter template": template_file(store, candidate_id).exists(),
        "active status": profile.get("status", "active") == "active",
    }


def delete_candidate(store: SqliteStorage, candidate_id: str) -> None:
    with store.connection:
        for table in CANDIDATE_TABLES:
            store.connection.execute(f"DELETE FROM {table} WHERE candidate = ?", (candidate_id,))
        store.connection.execute("DELETE FROM candidate_access WHERE candidate_id = ?", (candidate_id,))
        store.connection.execute("DELETE FROM mailbox_secrets WHERE candidate_id = ?", (candidate_id,))
    for folder in (documents_dir(store, candidate_id), store.letters_dir / candidate_id):
        if folder.exists():
            shutil.rmtree(folder)
    template_file(store, candidate_id).unlink(missing_ok=True)
    profile_path(store, candidate_id).unlink(missing_ok=True)
