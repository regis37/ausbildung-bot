import smtplib
from datetime import date

import pytest
import yaml
from fastapi.testclient import TestClient
from test_auto import JOBS, SETTINGS, TEMPLATE, TODAY, WRITER, make_candidate, make_history

from ausbildung_bot import storage
from ausbildung_bot.core.templates import build_letter, build_mail
from ausbildung_bot.integrations.mail import DeliveryUnknown
from ausbildung_bot.services import offer_choice, sending
from ausbildung_bot.services.access import Access
from ausbildung_bot.services.portal_claims import DONE, PortalClaims
from ausbildung_bot.services.priority import APPROVED, DRAFT, ERROR, MANUAL, SENDING, SENT, PriorityList, clean_fields
from ausbildung_bot.services.secrets import KEY_FILE_VARIABLE
from ausbildung_bot.services.users import Users
from ausbildung_bot.web import create_app
from ausbildung_bot.web.routes import login_limiter
from ausbildung_bot.worker import auto, run_log

FILLER = "Ich bringe Erfahrung aus meinem Praktikum in der Pflege mit und arbeite gerne im Team. " * 12
PRIORITY_TEMPLATE = TEMPLATE | {
    "email": "anbei sende ich Ihnen meine Bewerbung um einen Ausbildungsplatz {occupation} ab {start}.",
    "spontaneous": {
        "subject": "Initiativbewerbung um einen Ausbildungsplatz {occupation} ab {start}",
        "paragraphs": [
            "hiermit bewerbe ich mich initiativ um einen Ausbildungsplatz {occupation} bei {employer} zum {start}.",
            [{"first": [{"match": "Senioren", "text": "Die Arbeit mit älteren Menschen liegt mir am Herzen."}], "default": "Ihre Ausbildung spricht mich an."}],
            "{personal}",
            FILLER,
        ],
    },
}
ENTRY = {"employer": "Haus Sonne", "occupation": "Pflegefachfrau", "email": "info@haus-sonne.de", "link": "https://haus-sonne.de", "address": "Weg 1, 90762 Fürth",
         "salutation": "Sehr geehrte Frau Sommer,", "about": "Seniorenheim mit Demenzbereich", "personal": "Ihr Demenzbereich interessiert mich besonders."}
ENV = {"MAIL_PASSWORD_TEST_MARIA": "x"}


def maria():
    candidate = make_candidate()
    candidate.earliest_start = date(2027, 4, 1)
    return candidate


@pytest.fixture
def priorities(temporary_storage, tmp_path, monkeypatch):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the priority list needs SQLite")
    templates = temporary_storage.root / "templates"
    templates.mkdir(parents=True, exist_ok=True)
    (templates / "test-maria.yaml").write_text(yaml.safe_dump(PRIORITY_TEMPLATE, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(sending, "build_pdf", fake_pdf)
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    return PriorityList(temporary_storage)


def fake_pdf(application):
    path = application.folder / "Bewerbung.pdf"
    path.write_bytes(b"%PDF-1.4")
    return path


def add(priorities, **changes):
    values, errors = clean_fields(ENTRY | changes)
    assert errors == []
    return priorities.add(maria(), values, None)


def test_clean_fields_rejects_bad_input():
    values, errors = clean_fields({"employer": " Haus   Sonne ", "occupation": "Pflegefachfrau", "email": "info@haus-sonne.de"})
    assert values["employer"] == "Haus Sonne" and errors == []
    _, errors = clean_fields({"employer": "", "occupation": "", "email": "not an address", "link": "javascript:alert(1)", "salutation": "Hallo"})
    assert len(errors) == 5
    _, errors = clean_fields({"employer": "A", "occupation": "B"})
    assert errors == ["give an e-mail address, or the link to their application page"]


def test_spontaneous_letter_and_short_mail():
    candidate = maria()
    offer = {"title": "Initiativbewerbung Pflegefachfrau", "employer": "Haus Sonne", "salutation": "Sehr geehrte Frau Sommer,", "personal": "Ihr Demenzbereich interessiert mich."}
    letter = build_letter(PRIORITY_TEMPLATE, candidate, offer, "Seniorenheim", spontaneous=True)
    assert letter.startswith("Betreff: Initiativbewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab ")
    assert "Sehr geehrte Frau Sommer," in letter and "bei Haus Sonne" in letter and "älteren Menschen" in letter and "Ihr Demenzbereich interessiert mich." in letter
    mail = build_mail(PRIORITY_TEMPLATE, candidate, offer, "Seniorenheim", spontaneous=True)
    assert mail.startswith("Sehr geehrte Frau Sommer,\n\nanbei sende ich") and mail.endswith("Mit freundlichen Grüßen\nMaria Anna Test")
    assert build_letter(TEMPLATE, candidate, offer, "", spontaneous=True).startswith("SKIP:")
    assert build_mail(TEMPLATE, candidate, offer, "") is None


def test_added_employer_becomes_a_draft_with_a_letter(priorities):
    target = add(priorities)
    assert target.state == DRAFT and target.refnr == f"prio-{target.id}"
    letter, mail = priorities.letter(target)
    assert "Sehr geehrte Frau Sommer," in letter and "Demenzbereich" in letter
    assert mail.startswith("Sehr geehrte Frau Sommer,")
    manual = add(priorities, employer="Klinik Portal", email="", link="https://klinik.de/karriere")
    assert manual.state == MANUAL


def test_template_without_spontaneous_section_leaves_a_note(priorities):
    (priorities.store.root / "templates" / "test-maria.yaml").write_text(yaml.safe_dump(TEMPLATE, allow_unicode=True), encoding="utf-8")
    target = add(priorities)
    assert "no 'spontaneous' section" in priorities.get("test-maria", target.id).note
    assert priorities.approve(maria(), priorities.get("test-maria", target.id), None) == ["no letter yet"]


def test_editing_an_approved_letter_needs_a_new_approval(priorities):
    candidate = maria()
    target = add(priorities)
    assert priorities.approve(candidate, target, None) == []
    target = priorities.get("test-maria", target.id)
    assert target.state == APPROVED
    letter, mail = priorities.letter(target)
    assert priorities.save_texts(candidate, target, letter.replace("Haus Sonne", "dem Haus Sonne"), mail) == []
    assert priorities.get("test-maria", target.id).state == DRAFT
    assert "words" in " ".join(priorities.save_texts(candidate, target, "Betreff: x\n\nSehr geehrte Damen und Herren,\n\nkurz.\n\nMit freundlichen Grüßen\n\nMaria Anna Test", ""))


def test_approved_priority_is_sent_first_then_the_job_board(priorities, tmp_path, monkeypatch):
    candidate = maria()
    first, second, draft = add(priorities), add(priorities, employer="Haus Mond", email="info@haus-mond.de"), add(priorities, employer="Haus Stern", email="info@haus-stern.de")
    for target in (second, first):
        priorities.approve(candidate, target, None)
    priorities.move(priorities.get("test-maria", second.id), -1)
    same_address = {"refnr": "same", "employer": "Haus Stern Ad", "email": "info@haus-stern.de", "score": 99}
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(5)), same_address)
    sent, applied = [], []
    monkeypatch.setattr(sending, "send_message", lambda message, *args: sent.append(message))
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (applied.append(entry["refnr"]) or True, "sent"))
    problems = auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS | {"max_per_run": 4}, ENV, False, TODAY)
    assert problems == []
    assert [message["To"] for message in sent] == ["info@haus-mond.de", "info@haus-sonne.de"]
    assert sent[1]["Subject"].startswith("Initiativbewerbung") and "anbei sende ich" in sent[1].get_body().get_content()
    assert len(applied) == 2 and "same" not in applied
    assert priorities.get("test-maria", first.id).state == SENT and priorities.get("test-maria", draft.id).state == DRAFT
    status = storage.current().status("test-maria", first.refnr)
    assert status["state"] == "sent" and status["recipient"] == "info@haus-sonne.de"
    assert history.entries[f"test-maria:{first.refnr}"]["status"] == "applied"
    assert "info@haus-sonne.de" in history.taken_emails()


def test_daily_limit_counts_priority_sends(priorities, tmp_path, monkeypatch):
    candidate = maria()
    for number in range(3):
        priorities.approve(candidate, add(priorities, employer=f"Haus {number}", email=f"h{number}@x.de"), None)
    monkeypatch.setattr(sending, "send_message", lambda message, *args: None)
    history = make_history(tmp_path, {"refnr": "r1"})
    auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS | {"daily_limit": 2, "max_per_run": 4}, ENV, False, TODAY)
    states = [target.state for target in priorities.for_candidate("test-maria")]
    assert states == [SENT, SENT, APPROVED]
    assert offer_choice.sent_today(candidate, date.today()) == 2


def test_failed_priority_send_is_not_retried_blindly(priorities, tmp_path, monkeypatch):
    candidate = maria()
    refused, broken = add(priorities), add(priorities, employer="Haus Mond", email="info@haus-mond.de")
    for target in (refused, broken):
        priorities.approve(candidate, target, None)

    def send(message, *args):
        if message["To"] == "info@haus-sonne.de":
            raise smtplib.SMTPRecipientsRefused({"info@haus-sonne.de": (550, b"no such user")})
        raise OSError("network down")

    monkeypatch.setattr(sending, "send_message", send)
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "none"))
    problems = auto.process_candidate(candidate, make_history(tmp_path), WRITER, JOBS(), SETTINGS, ENV, False, TODAY)
    assert len(problems) == 1 and "network down" in problems[0]
    assert priorities.get("test-maria", refused.id).state == ERROR and "refused" in priorities.get("test-maria", refused.id).note
    assert priorities.get("test-maria", broken.id).state == ERROR
    assert priorities.approved("test-maria") == []
    assert storage.current().status("test-maria", broken.refnr)["state"] == "error"


def test_priority_to_a_domain_without_mail_is_not_sent(priorities, tmp_path, monkeypatch):
    candidate = maria()
    target = add(priorities)
    priorities.approve(candidate, target, None)
    monkeypatch.setattr(sending, "domain_receives_mail", lambda address: False)
    monkeypatch.setattr(sending, "send_message", lambda *args: pytest.fail("sent to a domain without mail"))
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "none"))
    auto.process_candidate(candidate, make_history(tmp_path), WRITER, JOBS(), SETTINGS, ENV, False, TODAY)
    target = priorities.get("test-maria", target.id)
    assert target.state == ERROR and "does not receive mail" in target.note


def test_interrupted_sending_stays_out_of_the_queue(priorities):
    target = add(priorities)
    priorities.approve(maria(), target, None)
    priorities.set_state(priorities.get("test-maria", target.id), SENDING)
    assert priorities.approved("test-maria") == []
    assert priorities.reserved_emails() == {"info@haus-sonne.de"}


def test_dry_run_sends_nothing(priorities, tmp_path, monkeypatch):
    candidate = maria()
    target = add(priorities)
    priorities.approve(candidate, target, None)
    monkeypatch.setattr(sending, "send_message", lambda *args: pytest.fail("sent during a dry run"))
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "dry run: x"))
    auto.process_candidate(candidate, make_history(tmp_path), WRITER, JOBS(), SETTINGS, {}, True, TODAY)
    assert priorities.get("test-maria", target.id).state == APPROVED
    assert (priorities.folder(target) / "draft.eml").exists()


def test_an_unknown_delivery_waits_for_a_person(priorities, tmp_path, monkeypatch):
    candidate, target = maria(), add(priorities)
    priorities.approve(candidate, target, None)

    def lost(*args):
        raise DeliveryUnknown("the mail may have left") from smtplib.SMTPServerDisconnected("closed")

    monkeypatch.setattr(sending, "send_message", lost)
    monkeypatch.setattr(auto, "apply_to", lambda *args: pytest.fail("the mailbox dropped the connection: nothing more in this run"))
    problems = auto.process_candidate(candidate, make_history(tmp_path, {"refnr": "r1"}), WRITER, JOBS(), SETTINGS, ENV, False, TODAY)
    assert len(problems) == 1 and "may have left" in problems[0]
    assert priorities.get("test-maria", target.id).state == SENDING and priorities.approved("test-maria") == []


@pytest.mark.parametrize("dry_run", [True, False])
def test_only_a_real_run_withdraws_an_approved_letter(priorities, tmp_path, monkeypatch, dry_run):
    candidate, other = maria(), make_candidate()
    other.id = "test-nora"
    monkeypatch.setattr(auto, "mailbox_group", lambda member: [candidate, other])
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "none"))
    taken = add(priorities)
    portal = add(priorities, employer="Haus Mond", email="info@haus-mond.de")
    lost = add(priorities, employer="Haus Stern", email="info@haus-stern.de")
    for target in (taken, portal, lost):
        priorities.approve(candidate, target, None)
    (priorities.folder(lost) / "letter.txt").unlink()
    claims = PortalClaims(priorities.store)
    claims.claim("p1", "test-lea", "x", "Haus Mond")
    claims.set_state("test-lea", "x", DONE)
    history = make_history(tmp_path, {"refnr": "n1", "candidate": "test-nora", "employer": "Haus Sonne"})
    history.set_status("test-nora", "n1", "applied")
    auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS, ENV, dry_run, TODAY)
    states = {priorities.get("test-maria", target.id).state for target in (taken, portal, lost)}
    assert states == {APPROVED if dry_run else ERROR}


def test_her_own_application_is_not_taken_for_another_candidates(priorities, tmp_path, monkeypatch):
    candidate, other = maria(), make_candidate()
    other.id = "test-nora"
    monkeypatch.setattr(auto, "mailbox_group", lambda member: [candidate, other])
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "none"))
    sent = []
    monkeypatch.setattr(sending, "send_message", lambda message, *args: sent.append(message["To"]))
    priorities.approve(candidate, add(priorities), None)
    history = make_history(tmp_path, {"refnr": "own", "employer": "Haus Sonne", "email": "jobs@haus-sonne.de"})
    history.set_status("test-maria", "own", "applied")
    auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS, ENV, False, TODAY)
    assert sent == ["info@haus-sonne.de"]


def test_a_letter_already_sent_cannot_be_approved(priorities):
    target = add(priorities)
    priorities.set_state(target, SENT)
    assert priorities.approve(maria(), priorities.get("test-maria", target.id), None) == ["approval not possible: sent"]


def test_duplicates_are_reported(priorities, tmp_path):
    add(priorities)
    history = make_history(tmp_path, {"refnr": "r1", "employer": "Klinik Muster", "email": "jobs@klinik.de"})
    history.set_status("test-maria", "r1", "applied")
    warnings = priorities.duplicates({"employer": "Klinik Muster", "email": "info@haus-sonne.de"}, history)
    assert any("Klinik Muster already received" in warning for warning in warnings) and any("priority list" in warning for warning in warnings)


# Web app

PASSWORD = "correct-horse-battery"


@pytest.fixture
def web(priorities, tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_FILE_VARIABLE, raising=False)
    monkeypatch.setattr("ausbildung_bot.integrations.mail.ENV_FILE", tmp_path / ".env")
    login_limiter.hits.clear()
    store = priorities.store
    (store.candidates_dir).mkdir(parents=True, exist_ok=True)
    profile = {"id": "test-maria", "name": "Maria Test", "full_name": "Maria Anna Test", "domain": "nursing", "status": "active", "german_level": "B2", "earliest_start": "2027-04-01",
               "mailbox": {"provider": "gmail", "address": "maria@example.org"}}
    (store.candidates_dir / "test-maria.yaml").write_text(yaml.safe_dump(profile, allow_unicode=True), encoding="utf-8")
    users = Users(store.connection)
    return create_app(), users, priorities


def login(app, users, email):
    users.create(email, email.split("@")[0], PASSWORD, status="active")
    client = TestClient(app, follow_redirects=False)
    client.post("/login", data={"email": email, "password": PASSWORD})
    csrf = client.get("/candidates/new").text.split('name="csrf" value="')[1].split('"')[0]
    return client, csrf


def test_review_and_approve_in_the_app(web):
    app, users, priorities = web
    owner, csrf = login(app, users, "owner@example.org")
    Access(priorities.connection).set_owner("test-maria", users.by_email("owner@example.org").id, users.by_email("owner@example.org"))
    response = owner.post("/candidates/test-maria/priority", data=ENTRY | {"csrf": csrf})
    assert response.status_code == 303
    target = priorities.for_candidate("test-maria")[0]
    page = owner.get(f"/candidates/test-maria/priority/{target.id}").text
    assert "Sehr geehrte Frau Sommer," in page and "Save and approve" in page
    assert "Haus Sonne" in owner.get("/candidates/test-maria").text
    letter, mail = priorities.letter(target)
    assert owner.post(f"/candidates/test-maria/priority/{target.id}/texts", data={"letter": letter, "mail": mail, "action": "approve", "csrf": "forged"}).status_code == 403
    response = owner.post(f"/candidates/test-maria/priority/{target.id}/texts", data={"letter": letter, "mail": mail, "action": "approve", "csrf": csrf})
    assert response.status_code == 303 and priorities.get("test-maria", target.id).state == APPROVED
    assert owner.post(f"/candidates/test-maria/priority/{target.id}/state", data={"state": "draft", "csrf": csrf}).status_code == 303
    assert priorities.get("test-maria", target.id).state == DRAFT
    assert owner.post(f"/candidates/test-maria/priority/{target.id}/state", data={"state": "sent", "csrf": csrf}).status_code == 400


def test_other_members_cannot_see_the_priority_list(web):
    app, users, priorities = web
    target = add(priorities)
    stranger, csrf = login(app, users, "stranger@example.org")
    assert stranger.get(f"/candidates/test-maria/priority/{target.id}").status_code == 404
    assert stranger.post(f"/candidates/test-maria/priority/{target.id}/state", data={"state": "removed", "csrf": csrf}).status_code == 404
    assert stranger.get(f"/candidates/test-maria/priority/{target.id}/pdf").status_code == 404


def test_at_most_five_priority_applications_a_day(priorities, tmp_path, monkeypatch):
    candidate = maria()
    for number in range(7):
        priorities.approve(candidate, add(priorities, employer=f"Heim {number}", email=f"heim{number}@x.de"), None)
    sent, applied = [], []
    monkeypatch.setattr(sending, "send_message", lambda message, *args: sent.append(message["To"]))
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (applied.append(entry["refnr"]) or True, "sent"))
    monkeypatch.setattr(offer_choice, "sent_today", lambda candidate, today: len(sent) + len(applied))
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(8)))
    settings = SETTINGS | {"daily_limit": 10, "max_per_run": 4, "max_priority_per_day": 5}
    from datetime import date as real_date
    today = real_date.today()
    auto.process_candidate(candidate, history, WRITER, JOBS(), settings, ENV, False, today)
    auto.process_candidate(candidate, history, WRITER, JOBS(), settings, ENV, False, today)
    assert len(sent) == 5 and len(applied) == 3
    assert len(priorities.approved("test-maria")) == 2


def test_import_can_approve_without_review(priorities, tmp_path, monkeypatch):
    from argparse import Namespace

    from ausbildung_bot import __main__ as cli
    profile = {"id": "test-maria", "name": "Maria Test", "full_name": "Maria Anna Test", "domain": "nursing", "status": "active", "german_level": "B2",
               "earliest_start": "2027-04-01", "mailbox": {"provider": "gmail", "address": "maria@example.org"}}
    priorities.store.candidates_dir.mkdir(parents=True, exist_ok=True)
    (priorities.store.candidates_dir / "test-maria.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
    monkeypatch.setattr(cli, "log", lambda message: None)
    listing = tmp_path / "list.yaml"
    listing.write_text(yaml.safe_dump([ENTRY, ENTRY | {"employer": "Portal Klinik", "email": "", "link": "https://portal.de"}], allow_unicode=True), encoding="utf-8")
    assert cli.run_import_priority(Namespace(candidate="test-maria", file=listing, force=False, approve=True)) == 0
    states = {target.employer: target.state for target in priorities.for_candidate("test-maria")}
    assert states == {"Haus Sonne": APPROVED, "Portal Klinik": MANUAL}


def test_shared_mailbox_has_one_daily_cap_and_no_shared_employer(priorities, tmp_path, monkeypatch):
    candidate = maria()
    other = make_candidate()
    other.id = "test-nora"
    monkeypatch.setattr(auto, "mailbox_group", lambda member: [candidate, other])
    target = add(priorities)
    priorities.approve(candidate, target, None)
    history = make_history(tmp_path, {"refnr": "n1", "candidate": "test-nora", "employer": "Haus Sonne Ad", "email": "info@haus-sonne.de"})
    history.set_status("test-nora", "n1", "applied")
    sent = []
    monkeypatch.setattr(sending, "send_message", lambda message, *args: sent.append(message["To"]))
    monkeypatch.setattr(auto, "apply_to", lambda *args: (False, "none"))
    auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS, ENV, False, TODAY)
    assert sent == []
    target = priorities.get("test-maria", target.id)
    assert target.state == ERROR and "same mailbox" in target.note
    monkeypatch.setattr(offer_choice, "sent_today", lambda member, today: 15)
    log = []
    monkeypatch.setattr(auto, "log", lambda message, *args: log.append(message))
    assert auto.process_candidate(candidate, history, WRITER, JOBS(), SETTINGS | {"daily_limit": 20}, ENV, False, TODAY) == []
    assert any("shared mailbox reached" in line for line in log)


def test_each_candidate_of_a_shared_mailbox_gets_an_equal_share(priorities, tmp_path, monkeypatch):
    candidate = maria()
    others = [make_candidate(), make_candidate()]
    others[0].id, others[1].id = "test-nora", "test-lea"
    monkeypatch.setattr(auto, "mailbox_group", lambda member: [*others, candidate])
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(8)))
    sent, log = [], []
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (sent.append(entry["refnr"]) or True, "sent"))
    monkeypatch.setattr(auto, "log", lambda message, *args: log.append(message))
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    settings = SETTINGS | {"daily_limit": 20, "max_per_run": 6, "max_per_mailbox_per_day": 10}
    auto.process_candidate(candidate, history, WRITER, JOBS(), settings, ENV, False, TODAY)
    assert len(sent) == 4  # ceil(10 / 3), not the 6 of a run
    monkeypatch.setattr(offer_choice, "sent_today", lambda member, today: 4 if member.id == candidate.id else 0)
    sent.clear()
    assert auto.process_candidate(candidate, history, WRITER, JOBS(), settings, ENV, False, TODAY) == []
    assert sent == [] and any("own share of the shared mailbox reached" in line for line in log)


def test_a_candidate_who_does_not_send_takes_no_share_of_the_shared_mailbox(priorities, tmp_path, monkeypatch):
    candidate = maria()
    sender, idle = make_candidate(), make_candidate()
    sender.id, idle.id = "test-nora", "test-lea"
    sender.profile, idle.profile = {"auto_apply": True}, {"auto_apply": False}
    monkeypatch.setattr(auto, "mailbox_group", lambda member: [sender, idle, candidate])
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(8)))
    sent = []
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (sent.append(entry["refnr"]) or True, "sent"))
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    settings = SETTINGS | {"daily_limit": 20, "max_per_run": 6, "max_per_mailbox_per_day": 10}
    auto.process_candidate(candidate, history, WRITER, JOBS(), settings, ENV, False, TODAY)
    assert len(sent) == 5  # 10 shared by the two who send, not ceil(10 / 3)
