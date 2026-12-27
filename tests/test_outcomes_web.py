from argparse import Namespace

import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.__main__ import run_classify_replies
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
