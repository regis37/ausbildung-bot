"""Several sessions applying on portals at the same time: they never get the same employer."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from test_auto import JOBS, SETTINGS, TODAY, WRITER, make_candidate
from test_portal import NO_EMAIL

from ausbildung_bot import __main__ as cli
from ausbildung_bot import storage
from ausbildung_bot.config import load_scoring
from ausbildung_bot.core.jobs import JOB_PAGE_URL
from ausbildung_bot.services import portal
from ausbildung_bot.services.portal_claims import BOT, DONE, OPEN, WAITING, PortalClaims
from ausbildung_bot.services.priority import APPROVED, ERROR, REMOVED, PriorityList
from ausbildung_bot.worker import auto, run_log

NOW = datetime(2026, 10, 25, 10, 0)
GOOD = "Wir freuen uns auf Bewerbungen aus dem Ausland und helfen beim Visum."
PERMIT = "Bei Bewerbern aus Nicht-EU-Ländern:\n- Aufenthaltstitel für Deutschland"


class Jobs:
    detail_disabled = False
    last_detail_status = "ok"

    def __init__(self, texts=None):
        self.texts, self.read = texts or {}, []

    def fetch_details(self, refnr):
        self.read.append(refnr)
        return {"refnr": refnr, "stellenangebotsBeschreibung": self.texts.get(refnr, GOOD)}


@pytest.fixture
def store(temporary_storage, monkeypatch):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("reservations need SQLite")

    def fake_prepare(candidate, entry, jobs, upload_dir=None, new_letter=False):
        folder = temporary_storage.application_folder(candidate.id, entry["refnr"]) / "upload"
        folder.mkdir(parents=True)
        return folder, "https://karriere.klinik-muster.de/apply"

    monkeypatch.setattr(portal, "prepare", fake_prepare)
    template = temporary_storage.root / "template.yaml"
    template.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(portal, "template_path", lambda candidate: template)
    return temporary_storage


def fill(store, *offers, candidate="test-maria"):
    history = store.history()
    for refnr, employer, score in offers:
        history.record(candidate, refnr, employer, score, start="2027-09-01", published="2026-10-20", **NO_EMAIL)
    history.save()


def ask(store, worker, jobs=None, candidates=None):
    settings = SETTINGS | {"min_score": 40}
    return portal.next_offer(worker, candidates or [make_candidate()], store.history(), settings, load_scoring(), TODAY, jobs or Jobs())


def test_one_employer_goes_to_one_session_only(store):
    claims = PortalClaims.of(store)
    other_process = storage.SqliteStorage(store.root)
    assert claims.claim("p1", "test-maria", "r1", "Klinik  A", NOW)
    assert not PortalClaims.of(other_process).claim("p2", "other", "r2", "klinik a", NOW)
    other_process.close()


def test_open_reservation_expires_and_a_waiting_one_stays(store):
    claims = PortalClaims.of(store)
    claims.claim("p1", "test-maria", "r1", "A", NOW)
    claims.claim("p1", "test-maria", "r2", "B", NOW)
    claims.set_state("test-maria", "r2", WAITING, "CAPTCHA", NOW)
    later = NOW + timedelta(days=9)
    assert [(claim.refnr, claim.state, claim.note) for claim in claims.live(later)] == [("r2", WAITING, "CAPTCHA")]
    assert claims.claim("p2", "test-maria", "r1", "A", later)


def test_sessions_get_different_offers(store):
    fill(store, ("r1", "A", 80), ("r2", "a", 79), ("r3", "B", 78))
    assert ask(store, "p1").entry["refnr"] == "r1"
    assert ask(store, "p2").entry["refnr"] == "r3"
    assert ask(store, "p3") is None


def test_sessions_spread_over_the_candidates(store):
    lea = replace(make_candidate(), id="test-lea")
    fill(store, ("r1", "A", 80), ("r2", "B", 79))
    fill(store, ("r1", "A", 80), ("r2", "B", 79), candidate="test-lea")
    found = [ask(store, worker, candidates=[make_candidate(), lea]) for worker in ("p1", "p2")]
    assert [(offer.candidate.id, offer.entry["refnr"]) for offer in found] == [("test-maria", "r1"), ("test-lea", "r2")]


def test_an_ad_ruled_out_by_its_text_is_read_only_once(store):
    fill(store, ("permit", "A", 80), ("good", "B", 70))
    jobs = Jobs({"permit": PERMIT})
    assert ask(store, "p1", jobs).entry["refnr"] == "good"
    assert [claim.refnr for claim in PortalClaims.of(store).live()] == ["good"]
    assert ask(store, "p2", jobs) is None
    assert jobs.read.count("permit") == 1


def test_a_blocking_reason_on_a_high_score_is_remembered(store, monkeypatch):
    fill(store, ("r1", "A", 90))
    monkeypatch.setattr(portal, "check_offer", lambda *args: "-60 'Aufenthaltstitel'")
    assert ask(store, "p1") is None
    entry = store.history().entries["test-maria:r1"]
    assert (entry["status"], entry["portal_skip"]) == (portal.SKIPPED, "-60 'Aufenthaltstitel'")


def test_an_offer_that_cannot_be_prepared_frees_its_employer(store, monkeypatch):
    fill(store, ("r1", "A", 80))

    def broken(*args, **kwargs):
        raise RuntimeError("the letter failed its checks")

    monkeypatch.setattr(portal, "prepare", broken)
    assert ask(store, "p1") is None
    assert PortalClaims.of(store).live() == []
    assert store.history().entries["test-maria:r1"]["status"] == "new"
    jobs = Jobs()
    assert ask(store, "p1", jobs) is None and jobs.read == []  # tried again another day, not at every call


def test_done_keeps_the_employer_closed_for_a_session_with_an_old_history(store):
    fill(store, ("r1", "A", 80), ("r2", "A", 79))
    old_history = store.history()
    found = ask(store, "p1")
    portal.mark_done(found.candidate, "r1", store.history(), found.link)
    assert [claim.state for claim in PortalClaims.of(store).live()] == [DONE]
    settings = SETTINGS | {"min_score": 40}
    assert portal.next_offer("p2", [make_candidate()], old_history, settings, load_scoring(), TODAY, Jobs()) is None


def test_skip_for_everyone(store):
    fill(store, ("r1", "A", 80))
    fill(store, ("r1", "A", 80), candidate="test-lea")
    ask(store, "p1")
    assert portal.skip(make_candidate(), "r1", store.history(), "post only", everyone=True) == 2
    assert {entry["status"] for entry in store.history().entries.values()} == {portal.SKIPPED}
    assert PortalClaims.of(store).live() == []


def test_checking_an_offer_does_not_undo_what_another_session_recorded(store):
    fill(store, ("r1", "A", 80))
    old_history = store.history()
    fresh = store.history()
    fresh.set_status("test-maria", "r1", "applied")
    fresh.save()
    portal.check_offer(old_history.entries["test-maria:r1"], old_history, make_candidate(), load_scoring(), 0, TODAY, Jobs())
    assert store.history().entries["test-maria:r1"]["status"] == "applied"


def test_a_session_closes_its_offer_before_the_next_one(store, capsys):
    PortalClaims.of(store).claim("p1", "test-maria", "r1", "A")
    args = argparse.Namespace(worker="p1", candidate=None)
    assert cli.run_portal_next(args) == 1
    assert "still holds test-maria | r1" in capsys.readouterr().out
    assert PortalClaims.of(store).live()[0].state == OPEN


def test_the_bot_does_not_write_to_an_employer_a_session_is_applying_to(store, monkeypatch, tmp_path):
    history = store.history()
    history.record("test-maria", "r1", "A", 80, email="a@a.de", title="Ausbildung", start="2027-09-01", published="2026-10-20")
    history.record("test-maria", "r2", "B", 79, email="b@b.de", title="Ausbildung", start="2027-09-01", published="2026-10-20")
    PortalClaims.of(store).claim("p1", "test-lea", "x", "A")
    sent = []
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "apply_to", lambda entry, *args: (sent.append(entry["refnr"]) or True, "sent"))
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    settings = SETTINGS | {"daily_limit": 10}
    assert auto.process_candidate(make_candidate(), history, WRITER, JOBS(), settings, {"MAIL_PASSWORD_TEST_MARIA": "x"}, False, TODAY) == []
    assert sent == ["r2"]


def priority_target(store, employer="Haus Sonne", link=""):
    priority = PriorityList(store)
    target = priority.add(make_candidate(), {"employer": employer, "occupation": "Pflegefachfrau", "email": "info@haus-sonne.de", "link": link,
                                             "address": "", "salutation": "", "about": "", "personal": ""}, None)
    priority.set_state(target, APPROVED)
    return priority, target


def run_bot(store, monkeypatch, tmp_path):
    sent = []

    def record(target, *args):
        sent.append((target.employer, [claim.worker for claim in PortalClaims.of(store).live()]))
        return True, "sent"

    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "send_priority", record)
    monkeypatch.setattr(auto.time, "sleep", lambda seconds: None)
    auto.process_candidate(make_candidate(), store.history(), WRITER, JOBS(), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"}, False, TODAY)
    return sent


def test_priority_emails_respect_the_reservations(store, monkeypatch, tmp_path):
    priority, target = priority_target(store)
    claims = PortalClaims.of(store)
    claims.claim("p1", "test-lea", "x", "Haus Sonne")
    assert run_bot(store, monkeypatch, tmp_path) == []
    assert priority.get("test-maria", target.id).state == APPROVED  # sent later if the session gives the offer up
    claims.set_state("test-lea", "x", DONE)
    assert run_bot(store, monkeypatch, tmp_path) == []
    assert priority.get("test-maria", target.id).state == ERROR


def test_the_bot_reserves_the_employer_while_it_writes(store, monkeypatch, tmp_path):
    priority_target(store)
    assert run_bot(store, monkeypatch, tmp_path) == [("Haus Sonne", [BOT])]
    assert PortalClaims.of(store).live() == []


def test_import_warns_about_an_employer_another_session_is_working_on(store):
    PortalClaims.of(store).claim("p1", "test-maria", "x", "Haus Sonne")
    priority, values = PriorityList(store), {"employer": "Haus Sonne", "email": "info@haus-sonne.de"}
    assert priority.duplicates(values | {"candidate": "test-maria"}, store.history()) == []
    assert len(priority.duplicates(values | {"candidate": "test-lea"}, store.history())) == 1


def test_an_employer_contacted_after_the_history_was_read_is_left_out(store, monkeypatch):
    fill(store, ("r1", "A", 80), ("r2", "Haus Sonne", 79), ("r3", "C", 78))
    old_history = store.history()
    fresh = store.history()
    fresh.record("test-lea", "x", "A", 50, email="a@a.de")
    fresh.set_status("test-lea", "x", "applied")
    fresh.save()
    monkeypatch.setattr(portal, "contacted_employers", first_call_empty(portal.contacted_employers))
    monkeypatch.setattr(store, "candidates", lambda: [make_candidate()])
    priority_target(store)
    found = portal.next_offer("p1", [make_candidate()], old_history, SETTINGS | {"min_score": 40}, load_scoring(), TODAY, Jobs())
    assert found.entry["refnr"] == "r3"
    assert [claim.refnr for claim in PortalClaims.of(store).live()] == ["r3"]


@pytest.mark.parametrize("listed, in_ad", [
    ("SONNE GmbH & Co. KG", "Sonne GmbH & Co.KG"),
    ("Sonne GmbH", "Fa. Sonne GmbH"),
    ("Sonne Pflege GmbH, Haus Sonne", "Sonne Pflege GmbH Haus Sonne"),
    ("Berufsfachschule Sonne", "Klinikgesellschaft Musterstadt mbH"),
])
def test_an_ad_on_a_priority_list_is_closed_whatever_the_spelling(store, monkeypatch, listed, in_ad):
    """The bot writes under the name on the list, and the ad stays "new" under its own name, for every candidate."""
    fill(store, ("r1", in_ad, 80), ("r2", in_ad, 79), ("r3", "C", 78), candidate="test-lea")
    monkeypatch.setattr(store, "candidates", lambda: [make_candidate()])
    priority, target = priority_target(store, listed, JOB_PAGE_URL.format(refnr="r1"))
    lea = replace(make_candidate(), id="test-lea")
    assert ask(store, "p1", candidates=[lea]).entry["refnr"] == "r3"
    priority.set_state(target, REMOVED)
    assert ask(store, "p2", candidates=[lea]).entry["refnr"] == "r1"


def test_only_a_job_board_link_names_an_ad():
    assert portal.ad_refnr(JOB_PAGE_URL.format(refnr="10000-1-S") + "?from=x") == "10000-1-S"
    assert portal.ad_refnr("https://karriere.klinik-muster.de/jobdetail/5") == ""
    assert portal.ad_refnr("") == ""


def test_hold_refuses_when_the_employer_was_contacted_since_the_reservation(store, monkeypatch):
    fill(store, ("r1", "Fa. Sonne GmbH", 80))
    monkeypatch.setattr(store, "candidates", lambda: [make_candidate()])
    PortalClaims.of(store).claim("p1", "test-maria", "r1", "Fa. Sonne GmbH")
    assert portal.hold("p1", make_candidate(), "r1", store.history())
    priority_target(store, "Sonne GmbH", JOB_PAGE_URL.format(refnr="r1"))
    assert not portal.hold("p1", make_candidate(), "r1", store.history())
    assert PortalClaims.of(store).live() == []


def first_call_empty(function):
    calls = []

    def wrapped(*args):
        calls.append(1)
        return [] if len(calls) == 1 else function(*args)

    return wrapped


def test_hold_before_sending(store):
    fill(store, ("r1", "A", 80))
    claims = PortalClaims.of(store)
    claims.claim("p1", "test-maria", "r1", "A")
    assert portal.hold("p1", make_candidate(), "r1", store.history())
    assert not portal.hold("p2", make_candidate(), "r1", store.history())
    claims.release("test-maria", "r1")  # expired: free again, so it can be taken back
    assert portal.hold("p1", make_candidate(), "r1", store.history())
    claims.release("test-maria", "r1")
    history = store.history()
    history.set_status("test-maria", "r1", "applied")
    history.save()
    assert not portal.hold("p1", make_candidate(), "r1", store.history())
    assert claims.live() == []


def test_a_candidate_without_template_does_not_stop_the_others(store, monkeypatch, tmp_path):
    lea = replace(make_candidate(), id="test-lea")
    fill(store, ("r1", "A", 80))
    fill(store, ("r2", "B", 80), candidate="test-lea")
    there = portal.template_path(lea)
    monkeypatch.setattr(portal, "template_path", lambda candidate: tmp_path / "missing.yaml" if candidate.id == "test-maria" else there)
    assert ask(store, "p1", candidates=[make_candidate(), lea]).candidate.id == "test-lea"


def test_a_candidate_with_many_bad_ads_leaves_checks_to_the_others(store, monkeypatch):
    monkeypatch.setattr(portal, "MAX_CHECKS", 10)
    lea = replace(make_candidate(), id="test-lea")
    offers = [(f"bad{number}", f"Bad {number}", 90) for number in range(12)]
    fill(store, *offers)
    jobs = Jobs({refnr: PERMIT for refnr, _, _ in offers})
    with pytest.raises(portal.QueueNotFinished):
        ask(store, "p1", jobs)
    fill(store, ("good", "G", 80), candidate="test-lea")
    fill(store, *offers)
    assert ask(store, "p1", jobs, [make_candidate(), lea]).entry["refnr"] == "good"
