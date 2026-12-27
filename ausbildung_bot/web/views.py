import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime

import yaml

from .. import storage
from ..config import CONFIG_DIR, Candidate
from ..services import settings as app_settings
from ..core.reply_kinds import AUTOMATIC_KINDS, OUTCOMES
from ..services.sent import sent_applications
from ..services.access import Ownership
from ..services.priority import PriorityList
from ..services.reply_log import ReplyLog, reply_kind
from ..storage import Storage

LOG_TAIL_LINES = 400
LOG_LINES_SHOWN = 30
DAILY_LIMIT = 10  # used when config/automation.yaml does not set one, as in auto.py
MAILBOX_LIMIT = 30  # same default as auto.py


def _setting(key: str, default: int) -> int:
    """The value the bot applies: set in the app (Réglages), else config/automation.yaml, else the default."""
    try:
        connection = getattr(storage.current(), "connection", None)
        return int(app_settings.effective(connection, CONFIG_DIR / "automation.yaml").get(key) or default)
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        return default


def daily_limit() -> int:
    """The daily limit per candidate the bot really applies, read from config/automation.yaml."""
    return _setting("daily_limit", DAILY_LIMIT)


def mailbox_limit() -> int:
    """The daily total of a mailbox shared by several candidates."""
    return _setting("max_per_mailbox_per_day", MAILBOX_LIMIT)


def _sent_on(store: Storage, candidate_id: str, day: str) -> int:
    return sum(1 for s in store.statuses(candidate_id).values() if s.get("state") in ("sent", "sending") and str(s.get("sent_at", "")).startswith(day))


def mailbox_group(store: Storage, candidate: Candidate) -> list[Candidate]:
    """The candidates sending from the same mailbox address as this one (only itself when the mailbox is its own)."""
    address = ((candidate.mailbox or {}).get("address") or "").strip().lower()
    if not address:
        return [candidate]
    group = [c for c in store.candidates() if ((c.mailbox or {}).get("address") or "").strip().lower() == address]
    return group if any(c.id == candidate.id for c in group) else [candidate, *group]
KIND_LABELS = {"invitation": "Invitation", "rejection": "Refus", "acknowledgement": "Accusé de réception", "out_of_office": "Absence", "other": "À lire"}
OUTCOME_LABELS = {"": "-", "interview": "entretien", "rejected": "refusée", "offer": "offre", "accepted": "acceptée", "withdrawn": "retirée"}
DOMAIN_LABELS = {"nursing": "Soins", "metal": "Métallurgie", "cooling": "Froid et climatisation", "cooking": "Cuisine"}
READINESS_LABELS = {"mailbox address": "boîte mail", "mailbox password": "mot de passe d'application", "documents": "documents", "letter template": "lettre-type", "active status": "statut actif"}
STATE_LABELS = {"sent": "envoyée", "error": "erreur", "skipped": "écartée", "dry_run": "essai", "sending": "en cours", "drafted": "brouillon", "eml": "brouillon"}


def when(value: str | None) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return value


def short_when(value: str | None) -> str:
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    return moment.strftime("%H:%M") if moment.date() == date.today() else moment.strftime("%d.%m, %H:%M")


def candidate_summary(store: Storage, candidate: Candidate, ownership: Ownership | None, names: dict[int, str]) -> dict:
    statuses = store.statuses(candidate.id)
    sent = [s for s in statuses.values() if s.get("state") == "sent"]
    last = max((s.get("sent_at") or "" for s in sent), default="")
    today = date.today().isoformat()
    priority = PriorityList.of(store)
    priority_states = Counter(t.state for t in priority.for_candidate(candidate.id)) if priority else Counter()
    group = mailbox_group(store, candidate)
    shared = len(group) > 1
    return {
        "shared_mailbox": shared,
        "mailbox_today": sum(_sent_on(store, c.id, today) for c in group) if shared else 0,
        "mailbox_limit": mailbox_limit() if shared else 0,
        "mailbox_names": [c.name.split()[0] for c in group if c.id != candidate.id] if shared else [],
        "candidate": candidate,
        "domain": DOMAIN_LABELS.get(candidate.domain, candidate.domain),
        "start": candidate.earliest_start.strftime("%d.%m.%Y") if candidate.earliest_start else "",
        "auto_apply": bool(candidate.profile.get("auto_apply")),
        "owner": names.get(ownership.owner_id, "") if ownership and ownership.owner_id else "",
        "created_by": names.get(ownership.created_by, "") if ownership else "",
        "sent": len(sent),
        "today": sum(1 for s in statuses.values() if s.get("state") in ("sent", "sending") and str(s.get("sent_at", "")).startswith(today)),
        "daily_limit": daily_limit(),
        "replies": sum(1 for s in sent if s.get("reply_at") and reply_kind(s) not in AUTOMATIC_KINDS),
        "automatic_replies": sum(1 for s in sent if s.get("reply_at") and reply_kind(s) in AUTOMATIC_KINDS),
        "interviews": sum(1 for s in sent if s.get("outcome") == "interview"),
        "rejections": sum(1 for s in sent if s.get("outcome") == "rejected"),
        "offers": sum(1 for s in sent if s.get("outcome") in ("offer", "accepted")),
        "to_handle": sum(1 for s in sent if reply_kind(s) == "other" and not s.get("outcome")),
        "drafts": priority_states["draft"] + priority_states["error"],
        "manual": priority_states["manual"],
        "approved": priority_states["approved"],
        "priority_total": sum(priority_states[s] for s in priority_states if s != "removed"),
        "last_sent": when(last),
        "last_sent_short": short_when(last),
        "errors": sum(1 for s in statuses.values() if s.get("state") == "error"),
    }


@dataclass
class Todo:
    label: str
    title: str
    text: str
    href: str
    tone: str


def todos(summaries: list[dict], missing: dict[str, list[str]], _=lambda text, **values: text.format(**values) if values else text) -> list[Todo]:
    items = []
    drafts = [(s["candidate"], s["drafts"]) for s in summaries if s["drafts"]]
    if drafts:
        total = sum(n for _c, n in drafts)
        items.append(Todo(_("{n} brouillon(s)", n=total), _("Lettres prioritaires à relire"),
                          " · ".join(f"{c.name.split()[0]} {n}" for c, n in drafts) + ". " + _("Rien ne part avant ton approbation."),
                          f"/candidates/{drafts[0][0].id}?tab=priority", "review"))
    for s in summaries:
        if s["manual"]:
            items.append(Todo(_("À la main"), _("{n} candidature(s) sur un portail en ligne", n=s["manual"]),
                              _("{name} · PDF prêt à téléverser.", name=s["candidate"].name), f"/candidates/{s['candidate'].id}?tab=priority", "action"))
    to_handle = [(s["candidate"], s["to_handle"]) for s in summaries if s["to_handle"]]
    if to_handle:
        total = sum(n for _c, n in to_handle)
        items.append(Todo(_("{n} réponse(s)", n=total), _("Réponses qui demandent une action"),
                          _("{names} : lis-les et choisis l'issue.", names=" · ".join(c.name for c, _n in to_handle)),
                          f"/candidates/{to_handle[0][0].id}?tab=replies", "action"))
    for s in summaries:
        gaps = missing.get(s["candidate"].id) or []
        if gaps and s["candidate"].status == "active":
            items.append(Todo(_("Bloquant"), _("{name} : pas prête à postuler", name=s["candidate"].name),
                              _("Manque : {what}.", what=", ".join(_(gap) for gap in gaps)), f"/candidates/{s['candidate'].id}", "bad"))
    return items


ACTIVITY = [
    (re.compile(r"auto: (?P<cid>[\w-]+) \| priority \| (?P<what>.+?): sent to "), "Prioritaire envoyée", "ok"),
    (re.compile(r"auto: (?P<cid>[\w-]+) \| (?P<what>.+?) \| [^:]+: sent to "), "Envoyée", "info"),
    (re.compile(r"(?:auto: )?(?P<cid>[\w-]+)?.*\bERROR\b(?P<what>.*)"), "Erreur", "bad"),
    (re.compile(r"replies: (?P<cid>[\w-]+): (?P<kind>\w+) from (?P<what>\S+)"), None, None),
    (re.compile(r"auto: searching new offers"), "Recherche", ""),
    (re.compile(r"import-priority: (?P<cid>[\w-]+): (?P<what>.+)"), "Liste prioritaire", "review"),
]
KIND_TONES = {"invitation": "ok", "rejection": "bad", "other": "action"}


def activity(store: Storage, names: dict[str, str], visible: set[str], limit: int = 8) -> list[dict]:
    path = store.data_dir / "auto.log"
    if not path.exists():
        return []
    items = []
    for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL_LINES:]):
        stamp, _, message = line[:19], line[19:20], line[20:]
        for pattern, label, tone in ACTIVITY:
            match = pattern.search(message)
            if not match:
                continue
            fields = match.groupdict()
            cid = fields.get("cid")
            if cid and cid not in visible:
                break
            if cid is None and label != "Recherche":
                break
            if label is None:
                kind = fields["kind"]
                label, tone = KIND_LABELS.get(kind, kind), KIND_TONES.get(kind, "")
            what = (fields.get("what") or "").strip(" :")
            items.append({"time": short_when(stamp.replace(" ", "T")), "label": label, "tone": tone, "who": names.get(cid, ""), "what": what})
            break
        if len(items) >= limit:
            break
    return items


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
        row["kind_label"] = KIND_LABELS.get(row["reply_kind"], row["reply_kind"])
    states = Counter(s.get("state", "?") for s in store.statuses(candidate.id).values())
    reply_log = ReplyLog.of(store)
    replies = reply_log.for_candidate(candidate.id) if reply_log else []
    return {
        "rows": rows, "states": sorted(states.items()), "log": log_lines(store, candidate.id), "replies": replies,
        "outcomes": OUTCOMES, "outcome_labels": OUTCOME_LABELS, "kind_labels": KIND_LABELS, "state_labels": STATE_LABELS, "when": when,
    }


def run_status(store: Storage) -> dict:
    return {"paused": store.is_paused(), "last_search": store.last_search() or "jamais", "log": log_lines(store, limit=15), "now": datetime.now().strftime("%d.%m.%Y %H:%M")}
