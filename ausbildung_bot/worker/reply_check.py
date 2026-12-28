"""Reads the employers' replies and delivers each of them once: forward and notification."""
from datetime import date

from .. import storage
from ..config import Candidate
from ..core.reply_kinds import AUTOMATIC_KINDS
from ..integrations.mail import build_forward, build_text_message, password_key, send_message
from ..services.offer_choice import mailbox_group
from ..services.replies import applications as reply_applications
from ..services.replies import fetch_replies, forward_intro, notification, record_reply, sync_sent_drafts
from ..services.reply_log import ReplyLog
from .run_log import log


def check_replies(candidates: list[Candidate], settings: dict, env: dict[str, str], today: date) -> None:
    store = storage.current()
    reply_log = ReplyLog.of(store)
    for candidate in candidates:
        mailbox = candidate.mailbox or {}
        password = env.get(password_key(candidate.id))
        if not mailbox.get("address") or not password:
            continue
        try:
            for folder in sync_sent_drafts(candidate, password):
                log(f"replies: {candidate.id}: draft {folder.name} found in the Sent folder, marked as sent")
        except Exception as error:
            log(f"replies: {candidate.id}: Sent folder not checked ({type(error).__name__}: {error})")
        known_ids = store.seen_replies(candidate.id)
        try:
            others = [other for other in mailbox_group(candidate) if other.id != candidate.id]
            foreign_ids = tuple(application.sent_id for other in others for application in reply_applications(other) if application.sent_id)
            replies = fetch_replies(candidate, password, reply_applications(candidate), known_ids, today, shared=bool(others), foreign_ids=foreign_ids)
        except Exception as error:
            log(f"replies: {candidate.id}: {type(error).__name__}: {error}")
            continue
        alert_to = env.get("ALERT_TO") or settings.get("alert_to")
        forward_to = candidate.profile.get("forward_to")
        for reply in replies:
            record_reply(candidate.id, reply)
            if reply_log:
                refnr = reply.application.folder.name if reply.application else None
                reply_log.record(candidate.id, reply.message_id, refnr, reply.received, reply.sender, reply.subject, reply.kind, reply.snippet)
            log(f"replies: {candidate.id}: {reply.kind or 'reply'} from {reply.sender} ({reply.subject})")
            delivered = True
            if reply.kind not in AUTOMATIC_KINDS:  # acknowledgements and absences stay in the app only
                if forward_to and reply.raw:
                    subject, body = forward_intro(candidate, reply)
                    message = build_forward(mailbox["address"], forward_to, subject, body, reply.raw)
                    delivered &= _deliver(reply_log, candidate, reply, "forwarded_at", message, password, f"forwarded to {forward_to}")
                forwarded_to_alert = bool(forward_to and reply.raw and alert_to and forward_to.strip().lower() == alert_to.strip().lower())
                if forwarded_to_alert:
                    # the forward already reached that address, with the reply type in its subject: a second mail is noise
                    if reply_log and delivered and not getattr(reply_log.get(candidate.id, reply.message_id), "notified_at", None):
                        reply_log.mark(candidate.id, reply.message_id, "notified_at")
                elif alert_to:
                    subject, body = notification(candidate, reply)
                    message = build_text_message(mailbox["address"], alert_to, subject, body)
                    delivered &= _deliver(reply_log, candidate, reply, "notified_at", message, password, "notification")
            if delivered:
                known_ids.add(reply.message_id)
        store.save_seen_replies(candidate.id, known_ids)


def _deliver(reply_log: ReplyLog | None, candidate: Candidate, reply, column: str, message, password: str, label: str) -> bool:
    logged = reply_log.get(candidate.id, reply.message_id) if reply_log else None
    if logged and getattr(logged, column):
        return True
    mailbox = candidate.mailbox or {}
    try:
        send_message(message, mailbox.get("provider") or "", mailbox["address"], password)
    except Exception as error:
        log(f"replies: {candidate.id}: {label} not sent ({type(error).__name__}: {error}), retried next run")
        return False
    if reply_log:
        reply_log.mark(candidate.id, reply.message_id, column)
    if column == "forwarded_at":
        log(f"replies: {candidate.id}: {label}")
    return True
