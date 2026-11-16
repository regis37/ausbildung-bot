import json
from datetime import date

from ausbildung_bot import storage


def test_status_is_merged_and_listed(temporary_storage):
    assert temporary_storage.status("c1", "r1") == {}
    temporary_storage.update_status("c1", "r1", state="sending", recipient="a@a.de")
    temporary_storage.update_status("c1", "r1", state="sent")
    assert temporary_storage.status("c1", "r1") == {"state": "sent", "recipient": "a@a.de"}
    temporary_storage.application_folder("c1", "r2").mkdir(parents=True)
    assert temporary_storage.statuses("c1") == {"r1": {"state": "sent", "recipient": "a@a.de"}}
    assert [f.name for f in temporary_storage.application_folders("c1")] == ["r1", "r2"]
    assert temporary_storage.statuses("unknown") == {}


def test_status_keeps_the_existing_file_format(temporary_storage, tmp_path):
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
    assert temporary_storage.seen_replies("c1") == {"<a>", "<b>"} and temporary_storage.seen_replies("c3") == set()


def test_history_is_stored_in_the_data_folder(temporary_storage, tmp_path):
    history = temporary_storage.history()
    history.record("c1", "r1", "Klinik", 70)
    history.save()
    assert temporary_storage.history().seen("c1", "r1")
    assert (tmp_path / "data" / "history.json").exists()


def test_candidates_are_read_from_the_profiles(temporary_storage, tmp_path):
    (tmp_path / "candidates").mkdir()
    (tmp_path / "candidates" / "doe-jane.yaml").write_text("name: Jane Doe\ndomain: nursing\n", encoding="utf-8")
    (tmp_path / "candidates" / "example.yaml").write_text("name: Example\ndomain: nursing\n", encoding="utf-8")
    assert [c.id for c in temporary_storage.candidates()] == ["doe-jane"]


def test_current_storage_can_be_replaced(temporary_storage, tmp_path):
    other = storage.FileStorage(tmp_path / "other")
    storage.use(other)
    assert storage.current() is other
