from datetime import date

from ausbildung_bot.core.jobs import Job

from ausbildung_bot.integrations.jobboard import _job_from_search_item
from ausbildung_bot.config import Candidate, SearchQuery, load_scoring
from ausbildung_bot.core.scoring import extract_emails, score_job

TODAY = date(2026, 10, 13)
RULES = load_scoring()


def make_candidate(**overrides) -> Candidate:
    values = dict(
        id="test",
        name="Test",
        domain="nursing",
        status="active",
        german_level="B2",
        earliest_start=date(2027, 4, 1),
        searches=[SearchQuery("Pflegefachfrau")],
    )
    values.update(overrides)
    return Candidate(**values)


def make_job(**overrides) -> Job:
    values = dict(
        refnr="10000-1",
        title="Ausbildung Pflegefachfrau",
        occupation="Pflegefachmann/-frau",
        employer="Seniorenheim Sonnenhof",
        postal_code="07743",
        city="Jena",
        region="Thüringen",
        published=date(2026, 8, 1),
        start_date=date(2027, 9, 1),
        description="",
    )
    values.update(overrides)
    return Job(**values)


def test_extract_emails_leaves_out_a_word_glued_to_the_domain():
    # Ad 10000-1208449360-S (Pflegedienst Hassel): the address ran into the next word.
    assert extract_emails("Bewerbung an info@pflegedienst-hassel.deExterner Link") == ["info@pflegedienst-hassel.de"]
    assert extract_emails("Kontakt: bewerbung@firma.de.Weitere Infos") == ["bewerbung@firma.de"]
    assert extract_emails("INFO@FIRMA.DE oder Info@Firma.De") == ["info@firma.de"]


def test_extract_emails_deduplicates():
    assert extract_emails("Mail an Info@Firma.de oder info@firma.de.") == ["info@firma.de"]


def test_good_offer_scores_high():
    job = make_job(description="Internationale Bewerber willkommen. Unterkunft wird gestellt. bewerbung@sonnenhof.de")
    result = score_job(job, make_candidate(), RULES, TODAY)
    assert result.score >= 90
    assert result.emails == ["bewerbung@sonnenhof.de"]


def test_start_too_soon_is_penalised():
    early = score_job(make_job(start_date=date(2026, 12, 1)), make_candidate(), RULES, TODAY)
    late = score_job(make_job(start_date=date(2027, 9, 1)), make_candidate(), RULES, TODAY)
    assert early.score < late.score


def test_higher_language_requirement_is_penalised():
    normal = score_job(make_job(description="Deutsch B2"), make_candidate(), RULES, TODAY)
    strict = score_job(make_job(description="Deutschkenntnisse C1 erforderlich"), make_candidate(), RULES, TODAY)
    assert strict.score < normal.score


def test_excluded_keyword_removes_offer():
    result = score_job(make_job(description="Nachtdienst"), make_candidate(excluded_keywords=["Nachtdienst"]), RULES, TODAY)
    assert result.excluded


def test_domain_rules_apply_only_to_their_domain():
    job = make_job(title="Ausbildung Anlagenmechaniker SHK", description="Sanitär und Heizung")
    metal = score_job(job, make_candidate(domain="metal"), RULES, TODAY)
    nursing = score_job(job, make_candidate(domain="nursing"), RULES, TODAY)
    assert metal.score > nursing.score


def test_search_item_parsing():
    item = {
        "refnr": "10000-123-S",
        "titel": "Metallbauer",
        "beruf": "Metallbauer/in",
        "arbeitgeber": "Metallbau GmbH",
        "arbeitsort": {"plz": "96184", "ort": "Rentweinsdorf", "region": "Bayern"},
        "aktuelleVeroeffentlichungsdatum": "2026-09-14",
        "eintrittsdatum": "2027-08-02",
    }
    job = _job_from_search_item(item)
    assert job.region == "Bayern"
    assert job.start_date == date(2027, 8, 2)
    assert job.url.endswith("10000-123-S")


def test_title_is_used_when_official_occupation_is_missing():
    job = make_job(title="Ausbildung Kaufmann im Einzelhandel", occupation="Kaufmann/-frau")
    result = score_job(job, make_candidate(occupation_patterns=["Pflegefachmann/-frau"]), RULES, TODAY)
    assert result.excluded


def test_v6_search_item_parsing():
    item = {
        "stellenangebotsTitel": "Metallbauer (m/w/d)",
        "eintrittszeitraum": {"von": "2027-09-01"},
        "stellenlokationen": [{"adresse": {"plz": "94327", "ort": "Bogen, Niederbayern", "region": "BAYERN"}}],
        "datumErsteVeroeffentlichung": "2026-10-13",
        "hauptberuf": "Metallbauer/in - Konstruktionstechnik",
        "firma": "Franz Prebeck  GmbH & Co. KG",
        "referenznummer": "10000-1208264592-S",
        "alleBerufe": ["Metallbauer/in - Konstruktionstechnik"],
    }
    job = _job_from_search_item(item)
    assert job.refnr == "10000-1208264592-S"
    assert job.employer == "Franz Prebeck GmbH & Co. KG"
    assert job.start_date == date(2027, 9, 1)
    assert job.region == "BAYERN"


def test_uppercase_region_gets_bonus():
    lower = score_job(make_job(region="Thüringen"), make_candidate(), RULES, TODAY)
    upper = score_job(make_job(region="THUERINGEN"), make_candidate(), RULES, TODAY)
    assert lower.score == upper.score


def test_agency_emails_are_ignored():
    assert extract_emails("oschatz.berufsberatung@arbeitsagentur.de oder info@firma.de") == ["info@firma.de"]


def test_appreciation_is_not_visa_keyword():
    plain = score_job(make_job(description="kontakt@firma.de"), make_candidate(), RULES, TODAY)
    praise = score_job(make_job(description="Anerkennung und Wertschätzung. kontakt@firma.de"), make_candidate(), RULES, TODAY)
    assert plain.score == praise.score


def test_official_occupation_filter():
    candidate = make_candidate(occupation_patterns=["Pflegefachmann/-frau"])
    kept = score_job(make_job(occupations=["Pflegefachmann/-frau (Ausbildung)"]), candidate, RULES, TODAY)
    dropped = score_job(make_job(occupations=["Altenpflegehelfer/in"]), candidate, RULES, TODAY)
    assert not kept.excluded
    assert dropped.excluded


def test_domain_catalog_matches_all_metal_specialisations():
    from ausbildung_bot.config import load_domains
    metal = load_domains()["metal"]
    candidate = make_candidate(domain="metal", occupation_patterns=metal.occupation_patterns)
    kept = score_job(make_job(occupations=["Metallbauer/in - Nutzfahrzeugbau"]), candidate, RULES, TODAY)
    dropped = score_job(make_job(occupations=["Eisenbahner/in - Betriebsdienst - Lokführer/in und Transport"]), candidate, RULES, TODAY)
    assert not kept.excluded
    assert dropped.excluded


def test_no_visa_support_outweighs_visa_keyword():
    text = ("Voraussetzung für die Stelle ist eine bereits bestehende Berechtigung zur Aufnahme einer Beschäftigung in Deutschland. "
            "Eine Unterstützung bei Visa- oder Einreiseverfahren können wir leider nicht anbieten. info@firma.de")
    plain = score_job(make_job(description="info@firma.de"), make_candidate(), RULES, TODAY)
    refused = score_job(make_job(description=text), make_candidate(), RULES, TODAY)
    assert refused.score < plain.score - 20


def test_required_residence_permit_is_penalised_despite_visa_bonus():
    base = score_job(make_job(description="Wir freuen uns auf Ihre Bewerbung."), make_candidate(), RULES, TODAY).score
    required = score_job(make_job(description="Ein gültiger Aufenthaltstitel ist erforderlich."), make_candidate(), RULES, TODAY).score
    support = score_job(make_job(description="Wir unterstützen beim Visum und der Einreise."), make_candidate(), RULES, TODAY).score
    assert required < base < support


def test_residence_permit_listed_as_a_paper_to_bring_is_penalised():
    base = score_job(make_job(description="Wir freuen uns auf Ihre Bewerbung."), make_candidate(), RULES, TODAY).score
    for text in (
        "Bei Bewerber/innen aus dem Ausland:\n- Abschlusszeugnis\n- Aufenthaltstitel für Deutschland",
        "**Bewerber:innen aus Nicht-EU-Ländern**\n- Aufenthaltstitel + Zusatzblatt\n- Wohnort",
        "Wichtige Hinweise:\n - Arbeits- und Aufenthaltserlaubnis",
    ):
        assert score_job(make_job(description=text), make_candidate(), RULES, TODAY).score < 40, text  # under the minimum score: not applied to
    help_text = "Wir helfen dir bei der Beantragung von Visum und Aufenthaltstitel."
    assert score_job(make_job(description=help_text), make_candidate(), RULES, TODAY).score >= base


def test_no_applicants_from_abroad_or_a_permit_for_non_eu_is_ruled_out():
    welcome = "Wir freuen uns über Bewerbungen aus dem Ausland."
    for text in (
        "Für internationale Bewerber*innen aus Nicht-EU-Staaten: Aufenthaltserlaubnis mit Arbeitserlaubnis sowie ein Sprachniveau von mindestens B2",
        "Bitte keine Bewerbungen aus dem Ausland!\n\nEs sollte aber bereits ein fester Wohnsitz in Deutschland vorhanden sein.",
        "Bewerber aus Drittstaaten: gültiger Aufenthaltstitel",
        "Bei Bewerbenden ohne deutsche Staatsbürgerschaft benötigen wir zusätzlich:\nB2-Sprachzertifikat\naktueller Aufenthaltstitel",
        "Wenn Du aus dem Ausland kommst, wohnst Du in Berlin und hast eine geltende Aufenthalts- und Arbeitserlaubnis.",
        "Für nicht EU-Bürger ist eine Aufenthaltsgenehmigung beizulegen.",
        "Wir bitten, die Bewerbung erst einzureichen, wenn diese Dokumente vorliegen!",
    ):
        assert score_job(make_job(description=welcome + " " + text), make_candidate(), RULES, TODAY).score < 40, text
    assert score_job(make_job(description=welcome), make_candidate(), RULES, TODAY).score >= 40


def test_zero_big_city_penalty_adds_no_reason():
    rules = RULES | {"regions": RULES["regions"] | {"big_city_penalty": 0}}
    scored = score_job(make_job(city="Berlin", region="Berlin"), make_candidate(), rules, TODAY)
    assert not any("big city" in reason for reason in scored.reasons)
