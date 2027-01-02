from datetime import date
from pathlib import Path

import pytest

from ausbildung_bot import storage
from ausbildung_bot.config import Candidate, SearchQuery
from ausbildung_bot.core.letter_checks import letter_problems
from ausbildung_bot.integrations.mail import DeliveryUnknown
from ausbildung_bot.services import offer_choice, replies, sending
from ausbildung_bot.storage.history import History
from ausbildung_bot.worker import auto, run_log, run_settings

TODAY = date(2026, 10, 25)
SETTINGS = run_settings.DEFAULTS
WRITER = object()


def JOBS():
    from types import SimpleNamespace
    return SimpleNamespace(last_detail_status="ok")
OFFER = """# Ausbildung Pflegefachfrau (m/w/d)

- Employer: Klinik Muster
- Address: Hauptstr. 1, 12345 Musterstadt
- Email: ausbildung@klinik-muster.de
- Reference: {refnr}

## Description

Wir bieten eine Personalwohnung.
"""
LETTER = "Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab 01.09.2027\n\nSehr geehrte Damen und Herren,\n\n" + (
    "ich bewerbe mich mit großem Interesse um einen Ausbildungsplatz in Ihrem Haus. " * 25
) + "\n\nMit freundlichen Grüßen\n\nMaria Anna Test"


def make_candidate(**extra) -> Candidate:
    profile = {"name": "Maria Test", "full_name": "Maria Anna Test", "auto_apply": True, "mailbox": {"provider": "gmail", "address": "maria@example.org"}} | extra
    return Candidate("test-maria", "Maria Test", "nursing", "active", "B2", None, [SearchQuery("x")], mailbox=profile["mailbox"], profile=profile)


def make_history(tmp_path: Path, *entries: dict) -> History:
    history = History(tmp_path / "history.json")
    for entry in entries:
        values = {"employer": "Klinik Muster", "score": 70, "email": "ausbildung@klinik-muster.de", "start": "2027-09-01", "published": "2026-10-20"} | entry
        history.record(values.pop("candidate", "test-maria"), values.pop("refnr"), values.pop("employer"), values.pop("score"), **values)
    return history


def test_pick_offers_filters_and_sorts(tmp_path):
    history = make_history(
        tmp_path,
        {"refnr": "best", "score": 90, "employer": "A", "email": "a@a.de"},
        {"refnr": "same-employer", "score": 85, "employer": "a ", "email": "b@a.de"},
        {"refnr": "low", "score": 45, "employer": "B", "email": "b@b.de"},
        {"refnr": "no-email", "employer": "C", "email": None},
        {"refnr": "too-soon", "employer": "D", "email": "d@d.de", "start": "2026-12-01"},
        {"refnr": "old", "employer": "E", "email": "e@e.de", "published": "2026-07-01"},
        {"refnr": "taken", "employer": "F", "email": "f@f.de", "candidate": "other"},
        {"refnr": "taken-employer", "employer": "F", "email": "g@f.de"},
        {"refnr": "ok", "score": 65, "employer": "G", "email": "g@g.de"},
    )
    history.set_status("other", "taken", "applied")
    picked = offer_choice.pick_offers(history, make_candidate(), SETTINGS, TODAY)
    assert [entry["refnr"] for entry in picked] == ["best", "ok"]


def test_pick_offers_respects_earliest_start(tmp_path):
    history = make_history(tmp_path, {"refnr": "r1", "start": "2027-04-01"})
    candidate = make_candidate()
    candidate.earliest_start = date(2027, 8, 1)
    assert offer_choice.pick_offers(history, candidate, SETTINGS, TODAY) == []


def test_sync_history_and_sent_today(tmp_path):
    letters = tmp_path / "letters"
    for refnr, status in (("sent-1", {"state": "sent", "sent_at": "2026-10-25T08:00:00"}), ("draft-1", {"state": "drafted"})):
        folder = letters / "test-maria" / refnr
        folder.mkdir(parents=True)
        (folder / "offer.md").write_text(OFFER.format(refnr=refnr), encoding="utf-8")
        storage.current().update_status("test-maria", refnr, **status)
    history = History(tmp_path / "history.json")
    candidate = make_candidate()
    auto.sync_history(history, [candidate])
    assert history.entries["test-maria:sent-1"]["status"] == "applied"
    assert history.entries["test-maria:draft-1"]["status"] == "selected"
    assert history.taken_emails() == {"ausbildung@klinik-muster.de"}
    assert offer_choice.sent_today(candidate, TODAY) == 1
    assert offer_choice.sent_today(candidate, date(2026, 10, 26)) == 0


def test_letter_problems():
    candidate = make_candidate()
    assert letter_problems(LETTER, candidate) == []
    problems = letter_problems("Sehr geehrte [Name],\n\nkurz.\n\nMax", candidate)
    assert any("Betreff" in problem for problem in problems)
    assert any("placeholder" in problem for problem in problems)
    assert any("full name" in problem for problem in problems)


def setup_apply(tmp_path, monkeypatch, letter: str):
    letters = tmp_path / "letters"

    def fake_prepare(offers, client):
        for offer in offers:
            offer.folder.mkdir(parents=True, exist_ok=True)
            (offer.folder / "offer.md").write_text(OFFER.format(refnr=offer.refnr), encoding="utf-8")

    def fake_pdf(application):
        path = application.folder / "Bewerbung.pdf"
        path.write_bytes(b"%PDF-1.4")
        return path

    sent = []
    monkeypatch.setattr(sending, "prepare_letters", fake_prepare)
    monkeypatch.setattr(sending, "build_pdf", fake_pdf)
    monkeypatch.setattr(sending, "candidate_documents", lambda candidate: [])
    monkeypatch.setattr(sending, "generate_letter", lambda *args, **kwargs: letter)
    monkeypatch.setattr(sending, "send_message", lambda message, *args: sent.append(message))
    history = make_history(tmp_path, {"refnr": "r1"})
    return history, sent, letters / "test-maria" / "r1"


def test_apply_sends_and_records(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)
    env = {"MAIL_PASSWORD_TEST_MARIA": "secret"}
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, env)
    assert ok and message == "sent to ausbildung@klinik-muster.de"
    assert len(sent) == 1 and sent[0]["X-Unsent"] is None
    assert storage.current().status("test-maria", "r1")["state"] == "sent"
    assert (folder / "sent.eml").exists() and storage.current().status("test-maria", "r1")["sent_id"] == sent[0]["Message-ID"]
    assert history.entries["test-maria:r1"]["status"] == "applied"


def test_an_error_after_the_send_never_leads_to_a_second_one(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    save_status = sending.Application.save_status

    def disk_full(application, **values):
        if values.get("state") == "sent":
            raise OSError("disk full")
        save_status(application, **values)

    monkeypatch.setattr(sending.Application, "save_status", disk_full)
    with pytest.raises(OSError):
        sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    assert len(sent) == 1
    assert storage.current().status("test-maria", "r1")["state"] == "sending"
    assert offer_choice.pick_offers(history, make_candidate(), SETTINGS, TODAY) == []


def test_an_offer_whose_delivery_is_unknown_is_never_sent_again(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def lost(*args):
        raise DeliveryUnknown("the mail may have left")

    monkeypatch.setattr(sending, "send_message", lost)
    candidate, today = make_candidate(), date.today()
    with pytest.raises(DeliveryUnknown):
        sending.apply_to(history.entries["test-maria:r1"], candidate, history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    status = storage.current().status("test-maria", "r1")
    assert status["state"] == "sending" and "may have left" in status["error"]
    assert offer_choice.sent_today(candidate, today) == 1
    auto.sync_history(history, [candidate])
    assert offer_choice.pick_offers(history, candidate, SETTINGS, TODAY) == []


def test_without_a_copy_nothing_is_sent(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def disk_full(message, path):
        raise OSError("disk full")

    monkeypatch.setattr(sending, "save_eml", disk_full)
    with pytest.raises(OSError):
        sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    assert sent == [] and storage.current().status("test-maria", "r1").get("state") != "sending"
    assert history.entries["test-maria:r1"]["status"] == "new"


def test_a_reply_to_an_interrupted_send_is_matched(tmp_path, monkeypatch):
    history, _, folder = setup_apply(tmp_path, monkeypatch, LETTER)
    messages = []

    def lost(message, *args):
        messages.append(message)
        raise DeliveryUnknown("the mail may have left")

    monkeypatch.setattr(sending, "send_message", lost)
    with pytest.raises(DeliveryUnknown):
        sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    known = replies.applications(make_candidate())
    assert [application.sent_id for application in known] == [messages[0]["Message-ID"]]
    assert replies.match_application("ausbildung@klinik-muster.de", "Rückfrage", "me@example.org", known) == (True, known[0])
    assert replies.match_application("anna@elsewhere.de", "Rückfrage", "me@example.org", known, references=messages[0]["Message-ID"]) == (True, known[0])


def test_a_failed_send_leaves_no_copy(tmp_path, monkeypatch):
    history, _, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def refused(*args):
        raise ValueError("refused")

    monkeypatch.setattr(sending, "send_message", refused)
    with pytest.raises(ValueError):
        sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    status = storage.current().status("test-maria", "r1")
    assert not (folder / "sent.eml").exists() and status["state"] == "error" and status["sent_id"] is None


def test_two_candidates_of_one_mailbox_are_spaced_out_too(tmp_path, monkeypatch):
    first, second, elsewhere = make_candidate(), make_candidate(), make_candidate(mailbox={"provider": "gmail", "address": "own@example.org"})
    second.id, elsewhere.id = "test-nora", "test-lea"
    history = make_history(tmp_path, *(
        {"refnr": f"r-{candidate.id}", "candidate": candidate.id, "employer": candidate.id, "email": f"{candidate.id}@x.de"}
        for candidate in (first, elsewhere, second)
    ))
    steps = []
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (steps.append(entry["candidate"]) or True, "sent"))
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: steps.append("pause"))
    monkeypatch.setattr(auto, "runtime_env", lambda: dict.fromkeys(["MAIL_PASSWORD_TEST_MARIA", "MAIL_PASSWORD_TEST_NORA", "MAIL_PASSWORD_TEST_LEA"], "x"))
    monkeypatch.setattr(auto, "make_writer", lambda *args: WRITER)
    monkeypatch.setattr(auto, "alert_reasons", lambda *args: [])
    auto.run_auto([first, elsewhere, second], history, today=TODAY)
    assert steps == ["test-maria", "test-lea", "pause", "test-nora"]


def test_apply_skips_a_domain_that_receives_no_mail(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)
    monkeypatch.setattr(sending, "domain_receives_mail", lambda address: False)
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "secret"})
    assert not ok and "does not receive mail" in message
    assert sent == [] and history.entries["test-maria:r1"]["status"] == "skipped"


def test_apply_sends_when_dns_gives_no_clear_answer(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)
    monkeypatch.setattr(sending, "domain_receives_mail", lambda address: None)
    ok, _ = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "secret"})
    assert ok and len(sent) == 1


def test_apply_dry_run_sends_nothing(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {}, dry_run=True)
    assert not ok and message.startswith("dry run")
    assert sent == [] and (folder / "draft.eml").exists()
    assert history.entries["test-maria:r1"]["status"] == "new"


def test_apply_skips_when_model_declines(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, "SKIP: work permit required")
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {})
    assert not ok and message == "skipped: work permit required"
    assert sent == [] and (folder / "skipped.txt").exists()
    assert history.entries["test-maria:r1"]["status"] == "skipped"


def test_apply_rejects_bad_letter(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, "Hallo, ich will [Beruf] werden.")
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {})
    assert not ok and "failed checks" in message
    assert sent == [] and not (folder / "letter.txt").exists() and (folder / "letter_rejected.txt").exists()
    assert history.entries["test-maria:r1"]["status"] == "letter_failed"


class FakeMessages:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        from types import SimpleNamespace
        self.calls.append(kwargs)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=LETTER)])


def test_generate_letter_uses_fallbacks_only_where_supported():
    from types import SimpleNamespace

    from ausbildung_bot.integrations.writer import ApiWriter, generate_letter
    plain, beta = FakeMessages(), FakeMessages()
    client = SimpleNamespace(messages=plain, beta=SimpleNamespace(messages=beta))
    assert generate_letter(ApiWriter(client, "claude-haiku-5-5"), make_candidate(), "ad", [], []) == LETTER.strip()
    generate_letter(ApiWriter(client, "claude-opus-5-5"), make_candidate(), "ad", [], [])
    assert len(plain.calls) == 1 and "fallbacks" not in plain.calls[0]
    assert beta.calls[0]["fallbacks"] == "default"


TEMPLATE = {
    "subject": "Bewerbung um einen Ausbildungsplatz {occupation} ab {start}",
    "occupations": [{"match": "Pflegefach", "text": "zur Pflegefachfrau"}],
    "paragraphs": [
        "mit großem Interesse bewerbe ich mich um einen Ausbildungsplatz {occupation} zum {start}. " + "Ich bringe Erfahrung aus meinem Praktikum mit. " * 20,
        [
            {"first": [{"match": "Klinik", "text": "Ihr Haus spricht mich an."}], "default": "Ihre Ausbildung spricht mich an."},
            {"all": [{"match": "Personalwohnung", "text": "Die Wohnung hilft mir."}, {"match": "Sprachkurs", "text": "Der Kurs hilft mir."}], "max": 2},
        ],
        "Ein Beginn zum {start} ist möglich.",
    ],
}


def test_template_letter(tmp_path):
    from ausbildung_bot.core.templates import build_letter
    candidate = make_candidate()
    ad = OFFER.format(refnr="r1") + "\nAnsprechpartnerin: Frau Dr. Anna Weber, Tel. 123"
    letter = build_letter(TEMPLATE, candidate, {"title": "Ausbildung Pflegefachfrau (m/w/d)", "start": "01.09.2027"}, ad)
    assert letter.startswith("Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab 01.09.2027\n\nSehr geehrte Frau Dr. Weber,")
    assert "Ihr Haus spricht mich an. Die Wohnung hilft mir." in letter
    assert "Der Kurs" not in letter and letter.endswith("Maria Anna Test")
    assert letter_problems(letter, candidate) == []


def test_template_letter_skips_other_occupation():
    from ausbildung_bot.core.templates import build_letter
    letter = build_letter(TEMPLATE, make_candidate(), {"title": "Ausbildung Koch", "start": "01.09.2027"}, "Wir kochen.")
    assert letter.startswith("SKIP:")


def test_salutation_falls_back_when_unsure():
    from ausbildung_bot.core.templates import salutation
    assert salutation("Ansprechpartner: Herr Born") == "Sehr geehrter Herr Born,"
    assert salutation("Frau Martina Retzlaff\nPersonalabteilung") =="Sehr geehrte Frau Retzlaff,"
    assert salutation("Ansprechpartnerin hierfür ist Frau Petra Bernhardt") == "Sehr geehrte Damen und Herren,"
    assert salutation("z.H. Katrin Schmidt") == "Sehr geehrte Damen und Herren,"


def test_apply_with_template(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, "unused")
    monkeypatch.setattr(sending, "load_template", lambda candidate: TEMPLATE)
    entry = history.entries["test-maria:r1"] | {"title": "Ausbildung Pflegefachfrau"}
    ok, message = sending.apply_to(entry, make_candidate(), history, None, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    assert ok, message
    assert (folder / "letter.txt").read_text(encoding="utf-8").startswith("Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab 01.09.2027")


def test_one_run_sends_at_most_max_per_run_with_pauses(tmp_path, monkeypatch):
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(8)))
    sent, pauses = [], []
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (sent.append(entry["refnr"]) or True, "sent"))
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: pauses.append(seconds))
    settings = SETTINGS | {"daily_limit": 10, "max_per_run": 4, "pause_between_sends_seconds": [60, 180]}
    problems = auto.process_candidate(make_candidate(), history, WRITER, JOBS(), settings, {"MAIL_PASSWORD_TEST_MARIA": "x"}, False, TODAY)
    assert problems == [] and len(sent) == 4
    assert len(pauses) == 3 and all(60 <= pause <= 180 for pause in pauses)


def test_a_refused_mailbox_stops_the_run_after_one_try(tmp_path, monkeypatch):
    import smtplib
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(8)))
    tried = []

    def refused(entry, *args):
        tried.append(entry["refnr"])
        raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "apply_to", refused)
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    problems = auto.process_candidate(make_candidate(), history, WRITER, JOBS(), SETTINGS | {"max_per_run": 4}, {"MAIL_PASSWORD_TEST_MARIA": "x"}, False, TODAY)
    assert len(tried) == 1 and len(problems) == 1
    assert "the mailbox refused the connection" in (tmp_path / "auto.log").read_text(encoding="utf-8")


def test_other_errors_still_try_the_next_offer(tmp_path, monkeypatch):
    history = make_history(tmp_path, *({"refnr": f"r{number}", "employer": f"E{number}", "email": f"e{number}@x.de"} for number in range(3)))
    tried = []

    def bad_offer(entry, *args):
        tried.append(entry["refnr"])
        raise ValueError("broken ad")

    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "apply_to", bad_offer)
    auto.process_candidate(make_candidate(), history, WRITER, JOBS(), SETTINGS | {"max_per_run": 4}, {"MAIL_PASSWORD_TEST_MARIA": "x"}, False, TODAY)
    assert len(tried) == 3


def test_occupation_from_job_board_label_when_title_is_generic():
    from ausbildung_bot.core.templates import build_letter
    offer = {"title": "Azubi 2027 gesucht: Werde Teil unseres Teams!", "employer": "Residenz", "occupation": "Pflegefachmann/-frau (Ausbildung)", "start": "01.09.2027"}
    letter = build_letter(TEMPLATE, make_candidate(), offer, "Wir freuen uns auf Sie.")
    assert letter.startswith("Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau")


def test_offer_without_employer_name_is_skipped(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def prepare(offers, jobs):
        for offer in offers:
            offer.folder.mkdir(parents=True, exist_ok=True)
            (offer.folder / "offer.md").write_text("# Ausbildung\n\n- Employer: \n- Address: 04860 Torgau\n\n## Description\n\nText\n", encoding="utf-8")

    monkeypatch.setattr(sending, "prepare_letters", prepare)
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    assert not ok and message == "skipped: no employer name in the ad" and sent == []
