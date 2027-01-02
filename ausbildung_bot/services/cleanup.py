"""Frees the disk: an application that was sent loses its PDFs and its e-mail copy, a rejected one loses its texts too, later."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .. import storage
from ..config import Candidate
from ..storage.history import TAKEN_STATUSES, History
from .applications import first_email, offer_details
from .portal import PORTAL
from .replies import APPLIED_STATES, sent_message_id

REJECTED = "rejected"
SENT_STATES = ("sent", PORTAL)
SENDING = "sending"  # a person still has to say whether this mail left: its files stay until then
KEEP_TEXTS = timedelta(days=14)  # time for a person to correct a reply wrongly read as a rejection


@dataclass
class CleanupResult:
    cleaned: int = 0
    freed: int = 0
    errors: list[str] = field(default_factory=list)


def _facts_to_keep(folder: Path, status: dict, today: date) -> dict:
    """What is still read once the files are gone: a later mail of the employer has to be recognised, also as somebody
    else's in a shared mailbox. The known Message-ID wins: after a clean-up that stopped half way, only the draft's may be left."""
    offer = offer_details(folder, status)
    rejected_since = (status.get("rejected_since") or today.isoformat()) if status.get("outcome") == REJECTED else None
    facts = {
        "offer": {name: offer[name] for name in ("title", "employer", "link") if offer.get(name)} or None,
        "sent_id": status.get("sent_id") or sent_message_id(folder) or None,
        "rejected_since": rejected_since,
    }
    return {name: value for name, value in facts.items() if value != status.get(name)}


def _texts_expired(status: dict, today: date) -> bool:
    return status.get("outcome") == REJECTED and today - date.fromisoformat(status["rejected_since"]) >= KEEP_TEXTS


def _heavy_files(folder: Path, status: dict) -> set[str]:
    """The PDFs can be built again from the letter and the candidate's documents."""
    names = {path.name for path in folder.iterdir() if path.suffix.lower() == ".pdf" or path.name == "upload"}
    if status.get("sent_id"):  # without it, the copy is the only trace that links a reply to our mail
        names |= {path.name for path in folder.glob("*.eml")}
    return names


def _mark_as_taken(history: History, candidate_id: str, refnr: str, status: dict) -> None:
    """The history is otherwise filled from the folders: without this, the bot could apply again to who said no."""
    history.refresh(candidate_id, refnr)
    entry = history.entries.get(History.key(candidate_id, refnr))
    if entry and entry.get("status") in TAKEN_STATUSES:
        return
    if entry is None:
        history.record(candidate_id, refnr, (status.get("offer") or {}).get("employer", ""), 0, email=first_email(status.get("recipient") or ""))
    history.set_status(candidate_id, refnr, "applied")
    history.save()


def _clean_up(candidate_id: str, folder: Path, history: History, today: date) -> int:
    """Returns the bytes freed. The status is read here, not once for all: a person may have just changed the outcome."""
    store, refnr = storage.current(), folder.name
    status = store.status(candidate_id, refnr)
    rejected = status.get("outcome") == REJECTED
    if status.get("state") == SENDING or status.get("state") not in (APPLIED_STATES if rejected else SENT_STATES):
        return 0
    facts = _facts_to_keep(folder, status, today)
    if facts and not store.update_existing_status(candidate_id, refnr, **facts):
        return 0  # the candidate was deleted meanwhile
    status |= facts
    if not _texts_expired(status, today):
        return store.delete_application_files(candidate_id, refnr, _heavy_files(folder, status))
    _mark_as_taken(history, candidate_id, refnr, status)
    return store.delete_application_files(candidate_id, refnr, {path.name for path in folder.iterdir()})


def delete_unneeded_files(candidate: Candidate, today: date) -> CleanupResult:
    """An application that cannot be cleaned up never holds back the next ones."""
    store = storage.current()
    history = store.history()
    result = CleanupResult()
    for folder in store.application_folders(candidate.id):
        try:
            freed = _clean_up(candidate.id, folder, history, today)
        except Exception as error:
            result.errors.append(f"{folder.name}: {type(error).__name__}: {error}")
            continue
        result.cleaned += freed > 0
        result.freed += freed
    return result
