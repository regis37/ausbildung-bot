from datetime import date

from .files import FileStorage
from .sqlite import SqliteStorage


def migrate(source: FileStorage, target: SqliteStorage) -> dict[str, int]:
    counts = {"history": 0, "statuses": 0, "alerts": 0, "seen_replies": 0}
    history = target.history()
    entries = source.history().entries
    history.import_entries(entries)
    history.save()
    counts["history"] = len(entries)
    if source.letters_dir.exists():
        for candidate_dir in sorted(path for path in source.letters_dir.iterdir() if path.is_dir()):
            for refnr, status in source.statuses(candidate_dir.name).items():
                target.update_status(candidate_dir.name, refnr, **status)
                counts["statuses"] += 1
    if source.is_paused():
        target.pause(source.pause_note())
    if source.last_search():
        target.mark_searched(date.fromisoformat(source.last_search()))
    for candidate_id, day in source.all_alerts().items():
        target.mark_alert(candidate_id, date.fromisoformat(day))
        counts["alerts"] += 1
    for candidate_id, message_ids in source.all_seen_replies().items():
        target.save_seen_replies(candidate_id, set(message_ids))
        counts["seen_replies"] += len(message_ids)
    return counts
