from datetime import date

from ausbildung_bot.core.jobs import Job
from ausbildung_bot.config import Candidate, SearchQuery
from ausbildung_bot.services.letters import read_selected_offers, render_offer
from ausbildung_bot.services.report import write_report
from ausbildung_bot.core.scoring import ScoredJob


def make_candidate() -> Candidate:
    return Candidate("muster-anna", "Anna Muster", "nursing", "active", "B2", None, [SearchQuery("Pflegefachfrau")])


def make_scored(refnr: str) -> ScoredJob:
    job = Job(refnr, "Ausbildung Pflegefachfrau", "Pflegefachmann/-frau", "Klinik", "1", "Jena", "THUERINGEN", date(2026, 9, 1), date(2027, 9, 1))
    return ScoredJob(job, 80, ["reason"], ["info@klinik.de"])


def test_reads_only_marked_rows(tmp_path):
    report = write_report({"Anna Muster": [(make_scored("A"), ""), (make_scored("B"), "")]}, tmp_path)
    from openpyxl import load_workbook
    workbook = load_workbook(report)
    workbook["Anna Muster"]["A3"] = "x"
    workbook.save(report)
    offers = read_selected_offers(report, [make_candidate()])
    assert [offer.refnr for offer in offers] == ["B"]
    assert offers[0].emails == "info@klinik.de"


def test_render_offer_contains_address_and_description():
    offers_details = {
        "stellenangebotsBeschreibung": "Wir bieten Unterkunft.",
        "stellenlokationen": [{"adresse": {"strasse": "Hauptstr.", "hausnummer": "1", "plz": "07743", "ort": "Jena"}}],
    }
    from ausbildung_bot.services.letters import SelectedOffer
    offer = SelectedOffer(make_candidate(), "A", "Ausbildung", "Klinik", "Jena", "01.09.2027", "info@klinik.de")
    text = render_offer(offer, offers_details)
    assert "Hauptstr. 1, 07743 Jena" in text
    assert "Wir bieten Unterkunft." in text
