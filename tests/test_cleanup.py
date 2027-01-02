"""Sent and rejected applications lose the files they no longer need, and everything else keeps working without them."""
from argparse import Namespace
from datetime import date, timedelta

import pytest
from test_auto import make_candidate

from ausbildung_bot import __main__, storage
from ausbildung_bot.services import cleanup, profiles
from ausbildung_bot.services.cleanup import delete_unneeded_files
from ausbildung_bot.services.replies import applications, match_application
from ausbildung_bot.services.sent import sent_applications
from ausbildung_bot.worker import file_cleanup, run_log

TODAY = date(2027, 1, 2)
LONG_AGO = "2026-12-01"


def make_application(refnr: str, **status) -> None:
    store = storage.current()
    folder = store.application_folder("test-maria", refnr)
    (folder / "upload").mkdir(parents=True)
    (folder / "offer.md").write_text(f"# Pflege {refnr}\n\n- Employer: Klinik {refnr}\n- Link: https://example.org/{refnr}\n", encoding="utf-8")
    (folder / "letter.txt").write_text("Betreff: Bewerbung\n\nText\n", encoding="utf-8")
    (folder / "sent.eml").write_bytes(f"Message-ID: <{refnr}@example.org>\r\n\r\nbody".encode())
    (folder / "Bewerbung_Maria.pdf").write_bytes(b"%PDF" * 100)
    (folder / "upload" / "Bewerbung_Maria.pdf").write_bytes(b"%PDF" * 100)
    store.update_status("test-maria", refnr, **({"state": "sent", "sent_at": "2026-11-01T08:00:00", "recipient": f"jobs@{refnr}.de"} | status))


def document_names(refnr: str) -> list[str]:
    folder = storage.current().application_folder("test-maria", refnr)
    return sorted(path.name for path in folder.glob("*") if path.name != "status.json")


def clean_up(today: date = TODAY) -> cleanup.CleanupResult:
    return delete_unneeded_files(make_candidate(), today)


def test_a_sent_application_keeps_its_texts_and_an_old_rejection_nothing():
    make_application("rejected", outcome="rejected", rejected_since=LONG_AGO)
    make_application("portal", outcome="rejected", state="portal", rejected_since=LONG_AGO)
    sent = {"waiting": {}, "interview": {"outcome": "interview"}, "website": {"state": "portal"}, "recent": {"outcome": "rejected"}}
    untouched = {"unsettled": {"outcome": "rejected", "state": "sending"}, "draft": {"state": "drafted"}, "failed": {"state": "error"}}
    for refnr, status in (sent | untouched).items():
        make_application(refnr, **status)
    result = clean_up()
    assert result.cleaned == 6 and result.freed > 4800 and result.errors == []
    assert document_names("rejected") == document_names("portal") == []
    assert all(document_names(refnr) == ["letter.txt", "offer.md"] for refnr in sent)
    assert all(len(document_names(refnr)) == 5 for refnr in untouched)
    assert clean_up().cleaned == 0


def test_the_texts_of_a_rejection_stay_two_weeks_and_a_correction_saves_them():
    store = storage.current()
    for refnr in ("r1", "r2"):
        make_application(refnr, outcome="rejected", reply_at="2026-10-01T08:00")
    clean_up()
    store.update_status("test-maria", "r2", outcome="interview")
    clean_up(TODAY + timedelta(days=13))
    assert document_names("r1") == document_names("r2") == ["letter.txt", "offer.md"]
    store.update_status("test-maria", "r2", outcome="rejected")
    clean_up(TODAY + timedelta(days=14))
    assert document_names("r1") == [] and document_names("r2") == ["letter.txt", "offer.md"]


def test_a_mail_copy_without_a_readable_id_is_kept():
    make_application("r1")
    (storage.current().application_folder("test-maria", "r1") / "sent.eml").write_bytes(b"Subject: Bewerbung\r\n\r\nbody")
    clean_up()
    assert document_names("r1") == ["letter.txt", "offer.md", "sent.eml"]


@pytest.mark.parametrize("status", [{}, {"outcome": "rejected", "rejected_since": LONG_AGO}])
def test_the_sent_list_and_the_reply_matching_work_without_the_files(status):
    make_application("r1", **status)
    candidate = make_candidate()
    before = sent_applications(candidate), [(known.employer, known.sent_id) for known in applications(candidate)]
    clean_up()
    known = applications(candidate)
    assert (sent_applications(candidate), [(application.employer, application.sent_id) for application in known]) == before
    assert before[1] == [("Klinik r1", "<r1@example.org>")]
    assert match_application("noreply@portal.de", "Ihre Nachricht", "maria@example.org", known, "<r1@example.org>") == (True, known[0])


def test_a_clean_up_that_stopped_half_way_keeps_the_facts():
    make_application("r1", offer={"employer": "Klinik r1"}, sent_id="<r1@example.org>")
    folder = storage.current().application_folder("test-maria", "r1")
    (folder / "offer.md").unlink()
    (folder / "sent.eml").rename(folder / "draft.eml")
    (folder / "draft.eml").write_bytes(b"Message-ID: <draft@example.org>\r\n\r\nbody")
    assert applications(make_candidate())[0].sent_id == "<r1@example.org>"
    assert clean_up().cleaned == 1
    status = storage.current().status("test-maria", "r1")
    assert status["offer"] == {"employer": "Klinik r1"} and status["sent_id"] == "<r1@example.org>"


@pytest.mark.parametrize("known_offer", [True, False])
def test_an_employer_that_said_no_is_never_written_to_again(known_offer):
    store = storage.current()
    if known_offer:
        history = store.history()
        history.record("test-maria", "r1", "Klinik r1", 80, email="jobs@r1.de")
        history.save()
    make_application("r1", outcome="rejected", rejected_since=LONG_AGO)
    clean_up()
    entry = store.history().entries["test-maria:r1"]
    assert entry["status"] == "applied" and entry["employer"] == "Klinik r1" and entry["email"] == "jobs@r1.de"
    assert entry["score"] == (80 if known_offer else 0)


def test_an_application_that_fails_does_not_hold_back_the_others(tmp_path, monkeypatch):
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    for refnr in ("r1", "r2"):
        make_application(refnr)
    delete = storage.current().delete_application_files

    def refuse_first(candidate_id, refnr, names):
        if refnr == "r1":
            raise PermissionError("in use")
        return delete(candidate_id, refnr, names)

    monkeypatch.setattr(storage.current(), "delete_application_files", refuse_first)
    file_cleanup.clean_up_files([make_candidate()], TODAY)
    assert len(document_names("r1")) == 5 and document_names("r2") == ["letter.txt", "offer.md"]
    lines = (tmp_path / "auto.log").read_text(encoding="utf-8")
    assert "files of 1 sent or rejected" in lines and "1 application(s) not cleaned up" in lines and "r1: PermissionError" in lines


def test_an_outcome_changed_during_the_clean_up_counts(monkeypatch):
    for refnr in ("r1", "r2"):
        make_application(refnr, outcome="rejected", rejected_since=LONG_AGO)
    store = storage.current()
    delete = store.delete_application_files

    def someone_corrects_r2(candidate_id, refnr, names):
        store.update_status("test-maria", "r2", outcome="interview")
        return delete(candidate_id, refnr, names)

    monkeypatch.setattr(store, "delete_application_files", someone_corrects_r2)
    clean_up()
    assert document_names("r1") == [] and document_names("r2") == ["letter.txt", "offer.md"]


def test_a_candidate_deleted_during_the_clean_up_leaves_nothing_behind(monkeypatch):
    store = storage.current()
    if not isinstance(store, storage.SqliteStorage):
        pytest.skip("candidates are deleted in the app, which needs SQLite")
    make_application("r1", outcome="rejected", rejected_since=LONG_AGO)
    facts_to_keep = cleanup._facts_to_keep

    def deleted_meanwhile(folder, status, today):
        facts = facts_to_keep(folder, status, today)
        profiles.delete_candidate(store, "test-maria")
        return facts

    monkeypatch.setattr(cleanup, "_facts_to_keep", deleted_meanwhile)
    clean_up()
    assert store.statuses("test-maria") == {} and store.history().entries == {}


@pytest.mark.parametrize("dry_run", [True, False])
def test_each_run_cleans_up_except_a_dry_run(tmp_path, monkeypatch, dry_run):
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(type(storage.current()), "candidates", lambda store: [make_candidate()])
    for name in ("check_replies", "update_sent_lists"):
        monkeypatch.setattr(__main__, name, lambda *arguments: None)
    make_application("r1")
    storage.current().pause("test")
    __main__.auto_once(Namespace(candidate=None, dry_run=dry_run, no_search=True))
    assert len(document_names("r1")) == (5 if dry_run else 2)
