from datetime import datetime

import pytest
from test_auto import OFFER, SETTINGS, TEMPLATE, TODAY, make_candidate, make_history

from ausbildung_bot.services import offer_choice, portal
from ausbildung_bot.services.replies import applications as reply_applications
from ausbildung_bot.services.replies import match_application

SCORING = {"contact": {"email_found": 15, "no_email": -10}}
NO_EMAIL = {"email": None, "title": "Ausbildung Pflegefachfrau"}


def test_queue_keeps_offers_without_email_one_per_employer(tmp_path):
    history = make_history(
        tmp_path,
        {"refnr": "best", "score": 70, "employer": "A"} | NO_EMAIL,
        {"refnr": "same-employer", "score": 65, "employer": "a "} | NO_EMAIL,
        {"refnr": "with-email", "score": 90, "employer": "B"},
        {"refnr": "low-but-ok", "score": 30, "employer": "C"} | NO_EMAIL,  # 30 + 25 for the missing e-mail reaches 50
        {"refnr": "too-low", "score": 20, "employer": "D"} | NO_EMAIL,
        {"refnr": "too-soon", "employer": "E", "start": "2026-12-01"} | NO_EMAIL,
        {"refnr": "taken", "employer": "F", "candidate": "other"} | NO_EMAIL,
        {"refnr": "taken-employer", "employer": "F"} | NO_EMAIL,
    )
    history.set_status("other", "taken", "applied")
    picked = portal.queue(history, make_candidate(), SETTINGS, SCORING, TODAY)
    assert [entry["refnr"] for entry in picked] == ["best", "low-but-ok"]


def test_queue_skips_offers_recorded_without_details(tmp_path):
    history = make_history(tmp_path, {"refnr": "bare", "score": 100, "employer": "A"} | NO_EMAIL)
    history.entries["test-maria:bare"] = {"candidate": "test-maria", "refnr": "bare", "employer": "A", "score": 100, "status": "new"}
    assert portal.queue(history, make_candidate(), SETTINGS, SCORING, TODAY) == []


def test_similar_contacted_flags_another_home_of_the_same_organisation():
    contacted = ["CAB Caritas Augsburg Betriebsträger gGmbH", "Klinikum Garmisch-Partenkirchen", "Caritas Altenheim Altmannstein"]
    assert portal.similar_contacted("CAB Caritas Augsburg Betriebsträger AH gGmbH CSZ Peißenberg", contacted) == ["CAB Caritas Augsburg Betriebsträger gGmbH"]
    assert portal.similar_contacted("Caritas Wohnen u. Pflege gGmbH", contacted) == []
    assert portal.similar_contacted("Stadtverwaltung Iserlohn", contacted) == []


def test_checked_queue_scores_again_with_todays_rules(tmp_path):
    from ausbildung_bot.config import load_scoring
    history = make_history(
        tmp_path,
        {"refnr": "permit", "score": 80, "employer": "A"} | NO_EMAIL,
        {"refnr": "email", "score": 79, "employer": "B"} | NO_EMAIL,
        {"refnr": "gone", "score": 78, "employer": "C"} | NO_EMAIL,
        {"refnr": "good", "score": 77, "employer": "D"} | NO_EMAIL,
    )
    texts = {
        "permit": "Bei Bewerbern aus Nicht-EU-Ländern:\n- Aufenthaltstitel für Deutschland",
        "email": "Bewerbung an ausbildung@klinik-b.de",
        "good": "Wir freuen uns auf Bewerbungen aus dem Ausland und helfen beim Visum.",
    }

    class Jobs:
        last_detail_status = ""

        def fetch_details(self, refnr):
            if refnr not in texts:
                self.last_detail_status = "not_found"
                return {}
            self.last_detail_status = "ok"
            return {"referenznummer": refnr, "stellenangebotsTitel": "Ausbildung Pflegefachfrau", "hauptberuf": "Pflegefachmann/-frau (Ausbildung)",
                    "firma": "X", "eintrittszeitraum": {"von": "2027-09-01"}, "stellenangebotsBeschreibung": texts[refnr]}

    kept = portal.checked_queue(history, make_candidate(), SETTINGS | {"min_score": 40}, load_scoring(), TODAY, Jobs(), limit=5)
    assert [entry["refnr"] for entry in kept] == ["good"]
    assert history.entries["test-maria:email"]["email"] == "ausbildung@klinik-b.de"
    assert history.entries["test-maria:gone"]["status"] == "unavailable"
    assert history.entries["test-maria:permit"]["score"] < 40


def test_blocking_penalties_rule_an_offer_out_whatever_the_bonuses():
    assert portal.blocking_reasons(["+20 'aus dem Ausland'", "-60 'Aufenthaltstitel'", "-25 asks for German C1"]) == ["-60 'Aufenthaltstitel'"]
    assert portal.blocking_reasons(["-25 asks for German C1", "start 01.09.2027 leaves time for visa", "-10 'Probetag'"]) == []


def test_apply_link_prefers_the_employer_link():
    assert portal.apply_link({"externeURL": "https://karriere.klinik.de/job/1"}, "r1") == "https://karriere.klinik.de/job/1"
    assert portal.apply_link({}, "r1") == "https://www.arbeitsagentur.de/jobsuche/jobdetail/r1"


def test_portal_domain_ignores_shared_application_systems():
    assert portal.portal_domain("https://karriere.klinikum-wolfsburg.de/stelle/12") == "karriere.klinikum-wolfsburg.de"
    assert portal.portal_domain("https://klinik.softgarden.io/job/1") == ""
    assert portal.portal_domain("not a url") == ""


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    def fake_prepare(offers, client):
        for offer in offers:
            offer.folder.mkdir(parents=True, exist_ok=True)
            if not (offer.folder / "offer.md").exists():  # like the real one, which keeps an existing ad
                (offer.folder / "offer.md").write_text(OFFER.format(refnr=offer.refnr), encoding="utf-8")

    def fake_pdf(application):
        (application.folder / "Anschreiben.pdf").write_bytes(b"%PDF-1.4 letter")
        path = application.folder / "Bewerbung_Maria.pdf"
        path.write_bytes(b"%PDF-1.4 full")
        return path

    document = tmp_path / "01_Lebenslauf.pdf"
    document.write_bytes(b"%PDF-1.4 cv")
    monkeypatch.setattr(portal, "prepare_letters", fake_prepare)
    monkeypatch.setattr(portal, "build_pdf", fake_pdf)
    monkeypatch.setattr(portal, "candidate_documents", lambda candidate: [document])
    monkeypatch.setattr(portal, "load_template", lambda candidate: TEMPLATE)

    class Jobs:
        def fetch_details(self, refnr):
            return {"externeURL": "https://karriere.klinik-muster.de/apply"}

    history = make_history(tmp_path, {"refnr": "r1", "title": "Ausbildung Pflegefachfrau"} | NO_EMAIL)
    folder, link = portal.prepare(make_candidate(), history.entries["test-maria:r1"], Jobs())
    return history, folder, link


def test_prepare_writes_the_files_to_upload(prepared):
    history, folder, link = prepared
    assert link == "https://karriere.klinik-muster.de/apply"
    assert sorted(path.name for path in folder.iterdir()) == ["01_Lebenslauf.pdf", "Anschreiben.pdf", "Bewerbung_Maria.pdf", "letter.txt"]
    assert (folder / "letter.txt").read_text(encoding="utf-8").startswith("Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau")
    assert history.entries["test-maria:r1"]["status"] == "new"


def test_done_marks_the_employer_taken_without_counting_as_an_email(prepared):
    history, folder, link = prepared
    now = datetime(2026, 10, 25, 10, 0)
    status = portal.mark_done(make_candidate(), "r1", history, link, now=now)
    assert status["state"] == "portal" and status["recipient"] == "@karriere.klinik-muster.de"
    assert history.entries["test-maria:r1"]["status"] == "applied"
    assert offer_choice.sent_today(make_candidate(), TODAY) == 0
    known = reply_applications(make_candidate())
    assert match_application("bewerbung@klinik-muster.de", "Ihre Bewerbung", "maria@example.org", known) == (True, known[0])


def test_email_found_behind_the_captcha_sends_the_offer_by_email(prepared):
    history, folder, link = prepared
    entry = history.entries["test-maria:r1"]
    with pytest.raises(ValueError):
        portal.email_found(make_candidate(), entry, history, "not-an-address", "", None)
    with pytest.raises(ValueError):
        portal.email_found(make_candidate(), entry, history, "personal@klinik.de", "Hallo Herr Köhn", None)
    letter = portal.email_found(make_candidate(), entry, history, " Personal@Klinik.de ", "Sehr geehrter Herr Köhn,", None)
    assert "\nSehr geehrter Herr Köhn,\n" in letter and "Damen und Herren" not in letter
    assert (folder.parent / "letter.txt").read_text(encoding="utf-8").strip() == letter
    assert history.entries["test-maria:r1"]["email"] == "personal@klinik.de"
    assert offer_choice.pick_offers(history, make_candidate(), SETTINGS, TODAY)[0]["refnr"] == "r1"


def test_done_needs_a_prepared_application(tmp_path):
    history = make_history(tmp_path, {"refnr": "r9"} | NO_EMAIL)
    with pytest.raises(FileNotFoundError):
        portal.mark_done(make_candidate(), "r9", history)


def test_a_new_letter_is_written_from_the_ad_of_today(prepared):
    history, folder, link = prepared
    parent = folder.parent
    (parent / "offer.md").write_text("an old ad", encoding="utf-8")
    (parent / "letter.txt").write_text("an old letter", encoding="utf-8")

    class Jobs:
        def fetch_details(self, refnr):
            return {"externeURL": link}

    portal.prepare(make_candidate(), history.entries["test-maria:r1"], Jobs(), new_letter=True)
    assert "old ad" not in (parent / "offer.md").read_text(encoding="utf-8")
    assert "old letter" not in (parent / "letter.txt").read_text(encoding="utf-8")
    assert [path.read_text(encoding="utf-8") for path in parent.glob("letter.txt.old-*")] == ["an old letter"]
