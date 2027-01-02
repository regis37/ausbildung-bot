import json
from datetime import date

import pytest

from ausbildung_bot import storage


def test_status_is_merged_and_listed(temporary_storage):
    assert temporary_storage.status("c1", "r1") == {}
    temporary_storage.update_status("c1", "r1", state="sending", recipient="a@a.de")
    temporary_storage.update_status("c1", "r1", state="sent")
    assert temporary_storage.status("c1", "r1") == {"state": "sent", "recipient": "a@a.de"}
    for refnr in ("r1", "r2"):
        temporary_storage.application_folder("c1", refnr).mkdir(parents=True, exist_ok=True)
    assert temporary_storage.statuses("c1") == {"r1": {"state": "sent", "recipient": "a@a.de"}}
    assert [folder.name for folder in temporary_storage.application_folders("c1")] == ["r1", "r2"]
    assert temporary_storage.statuses("unknown") == {}


def test_status_keeps_the_existing_file_format(temporary_storage, tmp_path):
    if not isinstance(temporary_storage, storage.FileStorage):
        pytest.skip("files only")
    temporary_storage.update_status("c1", "r1", state="sent", employer="Müller")
    raw = (tmp_path / "letters" / "c1" / "r1" / "status.json").read_text(encoding="utf-8")
    assert json.loads(raw) == {"state": "sent", "employer": "Müller"} and "Müller" in raw


def test_pause_and_resume(temporary_storage):
    assert not temporary_storage.is_paused()
    temporary_storage.pause("paused today")
    assert temporary_storage.is_paused()
    temporary_storage.resume()
    assert not temporary_storage.is_paused()


def test_run_state(temporary_storage):
    assert temporary_storage.last_search() is None
    temporary_storage.mark_searched(date(2026, 11, 16))
    assert temporary_storage.last_search() == "2026-11-16"
    temporary_storage.mark_alert("c1", date(2026, 11, 16))
    temporary_storage.mark_alert("c2", date(2026, 11, 15))
    assert temporary_storage.alert_day("c1") == "2026-11-16" and temporary_storage.alert_day("c3") is None
    temporary_storage.save_seen_replies("c1", {"<b>", "<a>"})
    temporary_storage.save_seen_replies("c2", {"<c>"})
    temporary_storage.save_seen_replies("c1", {"<a>"})
    assert temporary_storage.seen_replies("c1") == {"<a>"} and temporary_storage.seen_replies("c3") == set()


def test_history_survives_a_reload(temporary_storage):
    history = temporary_storage.history()
    history.record("c1", "r1", "Klinik", 70, email="a@a.de")
    history.record("c1", "r2", "Praxis", 60)
    history.set_status("c1", "r2", "applied")
    history.save()
    reloaded = temporary_storage.history()
    assert reloaded.seen("c1", "r1") and reloaded.entries["c1:r1"]["email"] == "a@a.de"
    assert reloaded.entries["c1:r2"]["status"] == "applied" and reloaded.taken_employers() == {"praxis"}
    reloaded.set_status("c1", "r1", "skipped")
    reloaded.record("c1", "r3", "Heim", 50)
    reloaded.save()
    assert list(temporary_storage.history().entries) == ["c1:r1", "c1:r2", "c1:r3"]


def test_candidates_are_read_from_the_profiles(temporary_storage, tmp_path):
    (tmp_path / "candidates").mkdir()
    (tmp_path / "candidates" / "doe-jane.yaml").write_text("name: Jane Doe\ndomain: nursing\n", encoding="utf-8")
    (tmp_path / "candidates" / "example.yaml").write_text("name: Example\ndomain: nursing\n", encoding="utf-8")
    assert [candidate.id for candidate in temporary_storage.candidates()] == ["doe-jane"]


def test_current_storage_can_be_replaced(temporary_storage, tmp_path):
    other = storage.FileStorage(tmp_path / "other")
    storage.use(other)
    assert storage.current() is other


def test_sqlite_is_used_once_the_database_exists(tmp_path):
    project = tmp_path / "project"
    assert isinstance(storage.open_storage(project), storage.FileStorage)
    storage.SqliteStorage(project).close()
    opened = storage.open_storage(project)
    assert isinstance(opened, storage.SqliteStorage)
    opened.close()


def test_migration_copies_every_state(tmp_path):
    files = storage.FileStorage(tmp_path / "files")
    history = files.history()
    history.record("c1", "r1", "Klinik", 70, email="a@a.de")
    history.set_status("c1", "r1", "applied")
    history.save()
    files.update_status("c1", "r1", state="sent", sent_at="2026-11-16T08:00:00")
    files.update_status("c2", "r9", state="skipped")
    files.pause("paused 2026-11-16 10:00")
    files.mark_searched(date(2026, 11, 16))
    files.mark_alert("c1", date(2026, 11, 15))
    files.save_seen_replies("c1", {"<m1>", "<m2>"})

    target = storage.SqliteStorage(tmp_path / "files")
    counts = storage.migrate(files, target)
    assert counts == {"history": 1, "statuses": 2, "alerts": 1, "seen_replies": 2}
    assert target.history().entries == history.entries
    assert target.status("c1", "r1") == {"state": "sent", "sent_at": "2026-11-16T08:00:00"}
    assert target.statuses("c2") == {"r9": {"state": "skipped"}}
    assert target.is_paused() and target.last_search() == "2026-11-16"
    assert target.alert_day("c1") == "2026-11-15" and target.seen_replies("c1") == {"<m1>", "<m2>"}
    target.close()


def test_a_status_change_touches_only_its_own_values(temporary_storage):
    store = temporary_storage
    assert store.update_existing_status("anna", "r1", state="sent") is False and store.statuses("anna") == {}
    store.update_status("anna", "r1", state="sent", error="ü \"x\"", sent_at=None)
    assert store.update_existing_status("anna", "r1", offer={"employer": "Müller"}, error=None) is True
    assert store.status("anna", "r1") == {"state": "sent", "error": None, "sent_at": None, "offer": {"employer": "Müller"}}


def test_two_connections_do_not_undo_each_other(tmp_path, monkeypatch):
    from ausbildung_bot.storage import SqliteStorage
    web, worker = SqliteStorage(tmp_path / "shared"), SqliteStorage(tmp_path / "shared")
    web.update_status("anna", "r1", state="sent")
    read = worker.status("anna", "r1")
    monkeypatch.setattr(worker, "status", lambda *arguments: read)  # what the worker read before the web app wrote
    web.update_status("anna", "r1", outcome="interview")
    worker.update_status("anna", "r1", sent_id="<x@y>")
    assert web.status("anna", "r1") == {"state": "sent", "outcome": "interview", "sent_id": "<x@y>"}
    web.close()
    worker.close()
