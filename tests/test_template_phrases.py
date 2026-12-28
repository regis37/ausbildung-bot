from ausbildung_bot.core.templates import _affirmed

HOUSING = r"Wohnmöglichkeit|Azubi-?(WG|Wohn(?!bereich))"
ABROAD = r"aus dem Ausland|internationale (Bewerb|Auszubild)"


def test_a_housing_offer_is_affirmed():
    assert _affirmed(HOUSING, "Wir bieten eine Wohnmöglichkeit für Auszubildende in der Nähe.")


def test_a_negated_mention_is_not_affirmed():
    assert not _affirmed(HOUSING, "⚠️ Bitte beachte, dass keine Wohnmöglichkeit gestellt werden kann")
    assert not _affirmed(HOUSING, "Wir können leider keine eigenen Wohnmöglichkeiten zur Verfügung stellen.")


def test_a_list_heading_or_a_requirement_is_not_a_welcome():
    assert not _affirmed(ABROAD, "Bei Bewerber/innen aus dem Ausland:\n- Aufenthaltstitel für Deutschland")
    assert not _affirmed(ABROAD, "Wichtige Hinweise für internationale Bewerbende:\n - Arbeits- und Aufenthaltserlaubnis")
    assert not _affirmed(ABROAD, "Bewerber aus dem Ausland benötigen einen gültigen Aufenthaltstitel.")
    assert _affirmed(ABROAD, "Wir freuen uns auch über Bewerbungen aus dem Ausland. Wir helfen beim Visum.")


def test_a_ward_run_by_trainees_is_not_housing():
    assert not _affirmed(HOUSING, "- Azubiwohnbereich: Ihr übernehmt die Verantwortung für einen ganzen Wohnbereich")
    assert _affirmed(HOUSING, "Ein Platz in unserer Azubi-WG ist möglich.")


def test_positive_sentences_with_nicht_or_a_colon_are_kept():
    guidance = r"Praxisanleit|Mentor"
    assert _affirmed(guidance, "- die Begleitung deiner Ausbildung durch unsere Praxisanleiter vor Ort, sodass du nicht auf dich allein gestellt bist")
    assert _affirmed(r"Weiterbildung", "Bei Eignung bieten wir Dir folgende Fort- und Weiterbildungsmöglichkeiten:\n- Wundmanagement\n- Praxisanleitung")
    assert not _affirmed(HOUSING, "Wohnmöglichkeiten können leider nicht gestellt werden.")
    assert not _affirmed(ABROAD, "KEINE Anfragen aus dem AUSLAND!")


def test_a_condition_for_foreign_applicants_is_not_a_welcome():
    abroad = r"aus dem Ausland|ausländische (Bewerb|Auszubild)"
    text = "- Nachweis eines gleichwertigen Schulabschlusses vom Thüringer Bildungsministerium und das B-2-Sprachzertifikat (für ausländische Bewerber)"
    assert not _affirmed(abroad, text)


def test_what_foreign_applicants_must_bring_is_not_a_welcome():
    assert not _affirmed(ABROAD, "bei Bewerber/innen aus dem Ausland: Deutschkenntnisse auf Sprachniveau B2 sowie die Anerkennung des Schulabschlusses")
    assert not _affirmed(ABROAD, "Für internationale Bewerber*innen aus Nicht-EU-Staaten: Aufenthaltserlaubnis mit Arbeitserlaubnis")
    assert not _affirmed(ABROAD, "Wenn Du aus dem Ausland kommst, benötigen wir zusätzlich:\nSprachzertifikat (Deutsch B2)")
    assert not _affirmed(ABROAD, "Bei Auszubildenden aus dem Ausland sind ausreichende Deutsch-Sprachkenntnisse (B1-Niveau) erwünscht!")
    assert _affirmed(ABROAD, "Für Bewerbungen aus dem Ausland sind wir offen und helfen beim Visum.")
    assert _affirmed(ABROAD, "Wenn Sie aus dem Ausland kommen, helfen wir Ihnen bei der Wohnungssuche.")


def test_one_affirmed_sentence_is_enough():
    assert _affirmed(HOUSING, "Leider keine Wohnmöglichkeit in Berlin. In Potsdam gibt es eine Wohnmöglichkeit für dich.")
