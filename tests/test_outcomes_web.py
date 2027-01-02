from argparse import Namespace
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.__main__ import run_classify_replies
from ausbildung_bot.services.priority import DRAFT, SENDING, PriorityList, clean_fields
from ausbildung_bot.services.reply_log import ReplyLog
from ausbildung_bot.services.users import Users
from ausbildung_bot.web import create_app
from ausbildung_bot.web.routes import login_limiter
from ausbildung_bot.worker import run_log


@pytest.fixture
def setup(temporary_storage, tmp_path, monkeypatch):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    (tmp_path / "candidates").mkdir()
    (tmp_path / "candidates" / "doe-jane.yaml").write_text("name: Jane Doe\ndomain: nursing\n", encoding="utf-8")
    for refnr, subject in (("r1", "Automatische Antwort: Bewerbung"), ("r2", "Einladung zum Vorstellungsgespräch"), ("r3", "Absage"), ("r4", None)):
        temporary_storage.application_folder("doe-jane", refnr).mkdir(parents=True)
        status = {"state": "sent", "sent_at": f"2026-11-0{refnr[1]}T08:00:00", "recipient": f"{refnr}@klinik.de"}
        if subject:
            status |= {"reply_at": "2026-11-10T09:00", "reply_from": f"{refnr}@klinik.de", "reply_subject": subject}
        temporary_storage.update_status("doe-jane", refnr, **status)
    login_limiter.hits.clear()
    return temporary_storage


def test_backfill_classifies_old_replies_once(setup):
    assert run_classify_replies(Namespace(fetch=False)) == 0
    assert run_classify_replies(Namespace(fetch=False)) == 0
    statuses = setup.statuses("doe-jane")
    assert [statuses[refnr].get("reply_kind") for refnr in ("r1", "r2", "r3", "r4")] == ["acknowledgement", "invitation", "rejection", None]
    assert [statuses[refnr].get("outcome") for refnr in ("r1", "r2", "r3")] == [None, "interview", "rejected"]
    logged = ReplyLog(setup).for_candidate("doe-jane")
    assert len(logged) == 3 and all(not reply.forwarded_at.startswith("20") for reply in logged)


def test_outcome_can_be_changed_by_hand_and_counts(setup):
    run_classify_replies(Namespace(fetch=False))
    Users(setup.connection).create("admin@example.org", "Admin", "correct-horse-battery", role="admin", status="active")
    client = TestClient(create_app(), follow_redirects=False)
    client.post("/login", data={"email": "admin@example.org", "password": "correct-horse-battery"})
    page = client.get("/candidates/doe-jane?tab=applications").text
    csrf = page.split('name="csrf" value="')[1].split('"')[0]
    assert '<div class="label">Real replies</div><div class="value">2</div>' in page and '<div class="label">Interviews</div><div class="value">1</div>' in page
    assert '<span class="kind invitation">Invitation</span>' in page
    assert client.post("/candidates/doe-jane/applications/r2/outcome", data={"outcome": "offer", "csrf": csrf}).status_code == 303
    assert setup.status("doe-jane", "r2")["outcome"] == "offer" and setup.status("doe-jane", "r2")["outcome_by"] == "Admin"
    assert client.post("/candidates/doe-jane/applications/r2/outcome", data={"outcome": "hired!", "csrf": csrf}).status_code == 400
    assert client.post("/candidates/doe-jane/applications/nope/outcome", data={"outcome": "offer", "csrf": csrf}).status_code == 400
    assert client.post("/candidates/doe-jane/applications/r2/outcome", data={"outcome": "offer", "csrf": "forged"}).status_code == 403
    run_classify_replies(Namespace(fetch=False))
    assert setup.status("doe-jane", "r2")["outcome"] == "offer"
    assert "1 offer" in client.get("/candidates/doe-jane").text


def test_fetch_reclassifies_from_the_reply_text(setup, monkeypatch):
    run_classify_replies(Namespace(fetch=False))
    setup.update_status("doe-jane", "r1", reply_subject="AW: Bewerbung")
    monkeypatch.setattr("ausbildung_bot.__main__.runtime_env", lambda: {"MAIL_PASSWORD_DOE_JANE": "x"})
    monkeypatch.setattr("ausbildung_bot.services.replies.read_texts", lambda candidate, password, wanted: {"r1": ("Gerne laden wir Sie zu einem Videogespräch ein.", "Gerne laden wir Sie zu einem Videogespräch ein.", False)})
    from ausbildung_bot.services import profiles
    profiles.save_profile(setup, "doe-jane", {"name": "Jane Doe", "domain": "nursing", "mailbox": {"provider": "gmail", "address": "jane@gmail.com"}})
    run_classify_replies(Namespace(fetch=True))
    status = setup.status("doe-jane", "r1")
    assert status["reply_kind"] == "invitation" and status["outcome"] == "interview"
    logged = ReplyLog(setup).get("doe-jane", "status:r1")
    assert logged.kind == "invitation" and "Videogespräch" in logged.snippet


@pytest.mark.parametrize(("mail_left", "state", "history_status"), [("yes", "sent", "applied"), ("no", "error", "new")])
def test_a_person_settles_an_interrupted_send(setup, mail_left, state, history_status):
    history = setup.history()
    for refnr, started in (("r8", "2026-11-08T08:00:00"), ("r9", datetime.now().isoformat(timespec="seconds"))):
        folder = setup.application_folder("doe-jane", refnr)
        folder.mkdir(parents=True)
        (folder / "offer.md").write_text(f"# Pflege\n\n- Employer: Klinik {refnr}\n", encoding="utf-8")
        (folder / "sent.eml").write_text("Message-ID: <x@y>\n\n", encoding="utf-8")
        setup.update_status("doe-jane", refnr, state="sending", sent_at=started, recipient=f"{refnr}@klinik.de", error="may have left", sent_id="<x@y>")
        history.record("doe-jane", refnr, f"Klinik {refnr}", 60, email=f"{refnr}@klinik.de")
        history.set_status("doe-jane", refnr, "selected")
    history.save()
    Users(setup.connection).create("admin@example.org", "Admin", "correct-horse-battery", role="admin", status="active")
    client = TestClient(create_app(), follow_redirects=False)
    client.post("/login", data={"email": "admin@example.org", "password": "correct-horse-battery"})
    assert "Interrupted sends: 1" in client.get("/").text
    page = client.get("/candidates/doe-jane?tab=applications").text
    csrf = page.split('name="csrf" value="')[1].split('"')[0]
    interrupted, in_progress = page.split("Interrupted sends: 1")[1].split("Sends in progress: 1")
    assert "Klinik r8" in interrupted and " disabled>" not in interrupted
    assert "Klinik r9" in in_progress and in_progress.count(" disabled>Yes, it was sent") == 1 and "You can answer from" in in_progress
    address = "/candidates/doe-jane/applications/{}/interrupted"
    early = client.post(address.format("r9"), data={"mail_left": "no", "csrf": csrf})
    assert early.headers["location"].endswith("notice=send_waiting") and setup.status("doe-jane", "r9")["state"] == "sending"
    assert client.post(address.format("nope"), data={"mail_left": "no", "csrf": csrf}).status_code == 400
    assert client.post(address.format("r8"), data={"mail_left": "maybe", "csrf": csrf}).status_code == 400
    assert client.post(address.format("r8"), data={"mail_left": mail_left, "csrf": "forged"}).status_code == 403
    answered = client.post(address.format("r8"), data={"mail_left": mail_left, "csrf": csrf})
    assert "Noted: " in client.get(answered.headers["location"]).text
    status = setup.status("doe-jane", "r8")
    assert status["state"] == state and bool(status["sent_at"]) == (mail_left == "yes")
    assert (setup.application_folder("doe-jane", "r8") / "sent.eml").exists() == (mail_left == "yes") == bool(status["sent_id"])
    assert setup.history().entries["doe-jane:r8"]["status"] == history_status
    assert "Interrupted sends" not in client.get("/").text
    second_click = client.post(address.format("r8"), data={"mail_left": "no", "csrf": csrf})
    assert "already has its answer" in client.get(second_click.headers["location"]).text
    assert setup.status("doe-jane", "r8")["state"] == state


@pytest.mark.parametrize("minutes", [1, 20])
def test_an_interrupted_priority_letter_is_on_the_dashboard(setup, minutes):
    priorities, candidate = PriorityList(setup), setup.candidates()[0]
    target = priorities.add(candidate, clean_fields({"employer": "Haus Sonne", "occupation": "Pflegefachfrau", "email": "info@haus-sonne.de"})[0], None)
    priorities.set_state(target, SENDING)
    started = datetime.now() - timedelta(minutes=minutes)
    setup.update_status("doe-jane", target.refnr, state="sending", sent_at=started.isoformat(timespec="seconds"), recipient="info@haus-sonne.de")
    Users(setup.connection).create("admin@example.org", "Admin", "correct-horse-battery", role="admin", status="active")
    client = TestClient(create_app(), follow_redirects=False)
    client.post("/login", data={"email": "admin@example.org", "password": "correct-horse-battery"})
    assert ("Interrupted sends: 1" in client.get("/").text) == (minutes == 20)
    address = f"/candidates/doe-jane/priority/{target.id}"
    page = client.get(address).text
    assert (" disabled>Not sent: back to draft" in page) == ("You can answer from" in page) == (minutes == 1)
    csrf = page.split('name="csrf" value="')[1].split('"')[0]
    for _click in range(2):
        assert client.post(f"{address}/state", data={"state": "draft", "csrf": csrf}).status_code == 303
    assert priorities.get("doe-jane", target.id).state == (SENDING if minutes == 1 else DRAFT)
