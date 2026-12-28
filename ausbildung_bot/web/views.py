import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime

import yaml

from .. import storage
from ..config import CONFIG_DIR, Candidate
from ..core.reply_kinds import AUTOMATIC_KINDS, OUTCOMES
from ..services import settings as app_settings
from ..services.access import Ownership
from ..services.offer_choice import mailbox_group, sent_today
from ..services.priority import SENDING, PriorityList
from ..services.reply_log import ReplyLog, reply_kind
from ..services.sent import answer_wait, sent_applications, unfinished_sends
from ..storage import Storage

LOG_TAIL_LINES = 400
LOG_LINES_SHOWN = 30
DAILY_LIMIT = 10  # used when config/automation.yaml does not set one
MAILBOX_LIMIT = 30  # when config/automation.yaml does not set one


def _setting(key: str, default: int) -> int:
    """The value the bot applies: set in the app (Settings), else config/automation.yaml, else the default."""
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


KIND_LABELS = {"invitation": "Invitation", "rejection": "Rejection", "acknowledgement": "Acknowledgement", "out_of_office": "Out of office", "other": "To read"}
OUTCOME_LABELS = {"": "-", "interview": "interview", "rejected": "rejected", "offer": "offer", "accepted": "accepted", "withdrawn": "withdrawn"}
DOMAIN_LABELS = {"nursing": "Nursing", "metal": "Metalwork", "cooling": "Refrigeration and air conditioning", "cooking": "Cooking"}
READINESS_LABELS = {"mailbox address": "mailbox", "mailbox password": "app password", "documents": "documents", "letter template": "letter template", "active status": "active status"}
STATE_LABELS = {"sent": "sent", "error": "error", "skipped": "skipped", "dry_run": "dry run", "sending": "sending", "drafted": "draft", "eml": "draft"}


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


def wait_label(wait: datetime | None) -> dict | None:
    """The time shown under a disabled button, and the seconds after which the page loads again."""
    return {"time": short_when(wait.isoformat()), "seconds": int((wait - datetime.now()).total_seconds()) + 2} if wait else None


def candidate_summary(store: Storage, candidate: Candidate, ownership: Ownership | None, names: dict[int, str]) -> dict:
    statuses = store.statuses(candidate.id)
    sent = [status for status in statuses.values() if status.get("state") == "sent"]
    last = max((status.get("sent_at") or "" for status in sent), default="")
    today = date.today()
    priority = PriorityList.of(store)
    priority_states = Counter(target.state for target in priority.for_candidate(candidate.id)) if priority else Counter()
    unfinished = [row | {"started_label": when(row["started"]), "wait": wait_label(row["wait"])} for row in unfinished_sends(candidate)]
    group = mailbox_group(candidate)
    shared = len(group) > 1
    return {
        "shared_mailbox": shared,
        "mailbox_today": sum(sent_today(member, today) for member in group) if shared else 0,
        "mailbox_limit": mailbox_limit() if shared else 0,
        "mailbox_names": [member.name.split()[0] for member in group if member.id != candidate.id] if shared else [],
        "candidate": candidate,
        "domain": DOMAIN_LABELS.get(candidate.domain, candidate.domain),
        "start": candidate.earliest_start.strftime("%d.%m.%Y") if candidate.earliest_start else "",
        "auto_apply": bool(candidate.profile.get("auto_apply")),
        "owner": names.get(ownership.owner_id, "") if ownership and ownership.owner_id else "",
        "created_by": names.get(ownership.created_by, "") if ownership else "",
        "sent": len(sent),
        "today": sent_today(candidate, today),
        "daily_limit": daily_limit(),
        "replies": sum(1 for status in sent if status.get("reply_at") and reply_kind(status) not in AUTOMATIC_KINDS),
        "automatic_replies": sum(1 for status in sent if status.get("reply_at") and reply_kind(status) in AUTOMATIC_KINDS),
        "interviews": sum(1 for status in sent if status.get("outcome") == "interview"),
        "rejections": sum(1 for status in sent if status.get("outcome") == "rejected"),
        "offers": sum(1 for status in sent if status.get("outcome") in ("offer", "accepted")),
        "to_handle": sum(1 for status in sent if reply_kind(status) == "other" and not status.get("outcome")),
        "drafts": priority_states["draft"] + priority_states["error"],
        "manual": priority_states["manual"],
        "approved": priority_states["approved"],
        "priority_total": sum(priority_states[state] for state in priority_states if state != "removed"),
        "in_progress": [row for row in unfinished if row["wait"]],
        "interrupted": [row for row in unfinished if not row["wait"]],
        "priority_interrupted": sum(
            1 for target in priority.for_candidate(candidate.id)
            if target.state == SENDING and not answer_wait(statuses.get(target.refnr, {}))
        ) if priority else 0,
        "last_sent": when(last),
        "last_sent_short": short_when(last),
        "errors": sum(1 for status in statuses.values() if status.get("state") == "error"),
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
    drafts = [(summary["candidate"], summary["drafts"]) for summary in summaries if summary["drafts"]]
    if drafts:
        total = sum(count for _candidate, count in drafts)
        items.append(Todo(_("Drafts: {n}", n=total), _("Priority letters to review"),
                          " · ".join(f"{candidate.name.split()[0]} {count}" for candidate, count in drafts)
                          + ". " + _("Nothing is sent before you approve it."),
                          f"/candidates/{drafts[0][0].id}?tab=priority", "review"))
    for summary in summaries:
        if summary["manual"]:
            items.append(Todo(_("By hand"), _("{n} application(s) on an online portal", n=summary["manual"]),
                              _("{name} · PDF ready to upload.", name=summary["candidate"].name),
                              f"/candidates/{summary['candidate'].id}?tab=priority", "action"))
    to_handle = [(summary["candidate"], summary["to_handle"]) for summary in summaries if summary["to_handle"]]
    if to_handle:
        total = sum(count for _candidate, count in to_handle)
        items.append(Todo(_("Replies: {n}", n=total), _("Replies that need action"),
                          _("{names}: read them and choose the outcome.", names=" · ".join(candidate.name for candidate, _count in to_handle)),
                          f"/candidates/{to_handle[0][0].id}?tab=replies", "action"))
    for summary in summaries:
        for tab, count in (("applications", len(summary.get("interrupted", []))), ("priority", summary.get("priority_interrupted", 0))):
            if count:
                items.append(Todo(_("To check"), _("Interrupted sends: {n}", n=count),
                                  _("{name}: look in the Sent folder.", name=summary["candidate"].name),
                                  f"/candidates/{summary['candidate'].id}?tab={tab}", "bad"))
        gaps = missing.get(summary["candidate"].id) or []
        if gaps and summary["candidate"].status == "active":
            items.append(Todo(_("Blocking"), _("{name}: not ready to apply", name=summary["candidate"].name),
                              _("Missing: {what}.", what=", ".join(_(gap) for gap in gaps)), f"/candidates/{summary['candidate'].id}", "bad"))
    return items


ACTIVITY = [
    (re.compile(r"auto: (?P<cid>[\w-]+) \| priority \| (?P<what>.+?): sent to "), "Priority sent", "ok"),
    (re.compile(r"auto: (?P<cid>[\w-]+) \| (?P<what>.+?) \| [^:]+: sent to "), "Sent", "info"),
    (re.compile(r"(?:auto: )?(?P<cid>[\w-]+)?.*\bERROR\b(?P<what>.*)"), "Error", "bad"),
    (re.compile(r"replies: (?P<cid>[\w-]+): (?P<kind>\w+) from (?P<what>\S+)"), None, None),
    (re.compile(r"auto: searching new offers"), "Search", ""),
    (re.compile(r"import-priority: (?P<cid>[\w-]+): (?P<what>.+)"), "Priority list", "review"),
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
            if cid is None and label != "Search":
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
    states = Counter(status.get("state", "?") for status in store.statuses(candidate.id).values())
    reply_log = ReplyLog.of(store)
    replies = reply_log.for_candidate(candidate.id) if reply_log else []
    return {
        "rows": rows, "states": sorted(states.items()), "log": log_lines(store, candidate.id), "replies": replies,
        "outcomes": OUTCOMES, "outcome_labels": OUTCOME_LABELS, "kind_labels": KIND_LABELS, "state_labels": STATE_LABELS, "when": when,
    }


def run_status(store: Storage) -> dict:
    return {"paused": store.is_paused(), "last_search": store.last_search() or "never", "log": log_lines(store, limit=15), "now": datetime.now().strftime("%d.%m.%Y %H:%M")}
