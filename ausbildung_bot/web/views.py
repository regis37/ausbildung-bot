from collections import Counter
from datetime import datetime

from ..config import Candidate
from ..reply_kinds import AUTOMATIC_KINDS, OUTCOMES
from ..sent import sent_applications
from ..services.access import Ownership
from ..services.reply_log import ReplyLog, reply_kind
from ..storage import Storage

LOG_TAIL_LINES = 400
LOG_LINES_SHOWN = 30


def when(value: str | None) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return value


def candidate_summary(store: Storage, candidate: Candidate, ownership: Ownership | None, names: dict[int, str]) -> dict:
    statuses = store.statuses(candidate.id)
    sent = [s for s in statuses.values() if s.get("state") == "sent"]
    last = max((s.get("sent_at") or "" for s in sent), default="")
    return {
        "candidate": candidate,
        "auto_apply": bool(candidate.profile.get("auto_apply")),
        "owner": names.get(ownership.owner_id, "") if ownership and ownership.owner_id else "",
        "created_by": names.get(ownership.created_by, "") if ownership else "",
        "sent": len(sent),
        "replies": sum(1 for s in sent if s.get("reply_at") and reply_kind(s) not in AUTOMATIC_KINDS),
        "interviews": sum(1 for s in sent if s.get("outcome") == "interview"),
        "rejections": sum(1 for s in sent if s.get("outcome") == "rejected"),
        "offers": sum(1 for s in sent if s.get("outcome") in ("offer", "accepted")),
        "last_sent": when(last),
        "errors": sum(1 for s in statuses.values() if s.get("state") == "error"),
    }


def log_lines(store: Storage, needle: str = "", limit: int = LOG_LINES_SHOWN) -> list[str]:
    path = store.data_dir / "auto.log"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL_LINES:]
    if needle:
        lines = [line for line in lines if needle in line]
    return lines[-limit:]


def candidate_detail(store: Storage, candidate: Candidate) -> dict:
    rows = sorted(sent_applications(candidate), key=lambda row: row["sent"], reverse=True)
    for row in rows:
        row["sent_label"] = when(row["sent"])
        row["reply_label"] = when(row["reply"])
    states = Counter(s.get("state", "?") for s in store.statuses(candidate.id).values())
    reply_log = ReplyLog.of(store)
    replies = reply_log.for_candidate(candidate.id) if reply_log else []
    return {"rows": rows, "states": sorted(states.items()), "log": log_lines(store, candidate.id), "replies": replies, "outcomes": OUTCOMES, "when": when}


def run_status(store: Storage) -> dict:
    return {"paused": store.is_paused(), "last_search": store.last_search() or "never", "log": log_lines(store, limit=15), "now": datetime.now().strftime("%d.%m.%Y %H:%M")}
