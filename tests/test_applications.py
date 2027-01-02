from pathlib import Path

from pypdf import PdfReader

from ausbildung_bot.config import Candidate, SearchQuery
from ausbildung_bot.integrations.pdf import render_cv
from ausbildung_bot.services import applications

OFFER = """# Ausbildung Anlagenmechaniker SHK (m/w/d)

- Candidate: Test
- Employer: Muster GmbH
- Address: Hauptstr. 1, 12345 Musterstadt
- Start: 01.09.2027
- Email: info@muster.de
- Reference: 10000-1-S
"""

LETTER = """Betreff: Bewerbung als Anlagenmechaniker

Sehr geehrter Herr Muster,

ich bewerbe mich.

Mit freundlichen Grüßen

Max Test
"""


def make_candidate() -> Candidate:
    profile = {
        "name": "Max Test",
        "full_name": "Max Paul Test",
        "mailbox": {"provider": "yahoo", "address": "max@example.org"},
        "contact": {"city": "Douala"},
        "cv": {"personal": {"Geburtsdatum": "01.01.2005"}, "education": [{"period": "2020", "title": "Abschluss"}]},
    }
    return Candidate("test-max", "Max Test", "metal", "active", "B2", None, [SearchQuery("x")], mailbox=profile["mailbox"], profile=profile)


def setup(tmp_path: Path, monkeypatch) -> applications.Application:
    candidate = make_candidate()
    folder = tmp_path / "letters" / candidate.id / "10000-1-S"
    folder.mkdir(parents=True)
    (folder / "offer.md").write_text(OFFER, encoding="utf-8")
    (folder / "letter.txt").write_text(LETTER, encoding="utf-8")
    documents = tmp_path / "documents"
    render_cv(candidate.profile, documents / candidate.id / "01_Lebenslauf.pdf")
    (documents / candidate.id / "notes.pdf").write_bytes((documents / candidate.id / "01_Lebenslauf.pdf").read_bytes())
    original = applications.candidate_documents
    monkeypatch.setattr(applications, "candidate_documents", lambda candidate: original(candidate, documents))
    return applications.find_applications([candidate])[0]


def test_split_letter():
    subject, body = applications.split_letter(LETTER)
    assert subject == "Bewerbung als Anlagenmechaniker"
    assert body.startswith("Sehr geehrter Herr Muster")


def test_draft_without_password_writes_eml_and_merged_pdf(tmp_path, monkeypatch):
    application = setup(tmp_path, monkeypatch)
    result = applications.create_draft(application, env={})
    assert "draft.eml" in result
    status = application.status
    assert status["state"] == "eml" and status["recipient"] == "info@muster.de"
    assert f"Message-ID: {status['sent_id']}" in (application.folder / "draft.eml").read_text(encoding="utf-8")
    merged = application.folder / status["attachment"]
    assert len(PdfReader(str(merged)).pages) == 2
    assert merged.name == "Bewerbung_Max_Paul_Test_Muster_GmbH.pdf"


def test_recipient_override(tmp_path, monkeypatch):
    application = setup(tmp_path, monkeypatch)
    (application.folder / "recipient.txt").write_text("Max-Planck-Institut\nPersonalbüro\n", encoding="utf-8")
    assert application.recipient == ["Max-Planck-Institut", "Personalbüro"]


def test_offer_without_email_is_skipped(tmp_path, monkeypatch):
    application = setup(tmp_path, monkeypatch)
    (application.folder / "offer.md").write_text(OFFER.replace("info@muster.de", "(none in ad)"), encoding="utf-8")
    assert applications.create_draft(application, env={}).startswith("skipped")


def test_safe_name_transliterates_umlauts():
    assert applications.safe_name("Institut für Größe") == "Institut_fuer_Groesse"


def test_email_body_is_the_cover_letter(tmp_path, monkeypatch):
    import email
    application = setup(tmp_path, monkeypatch)
    applications.create_draft(application, env={})
    message = email.message_from_bytes((application.folder / "draft.eml").read_bytes())
    text = message.get_payload()[0].get_payload(decode=True).decode()
    assert text.startswith("Sehr geehrter Herr Muster,")
    assert "ich bewerbe mich." in text
    assert "Betreff" not in text
    assert message["Subject"] == "Bewerbung als Anlagenmechaniker"


def test_lettered_document_numbers_are_included(tmp_path):
    folder = tmp_path / "documents" / "test-max"
    folder.mkdir(parents=True)
    for name in ("01_Lebenslauf.pdf", "02a_Zeugnis.pdf", "02b_Uebersetzung.pdf", "04_B2.pdf", "notes.pdf"):
        (folder / name).write_bytes(b"%PDF-1.4")
    names = [path.name for path in applications.candidate_documents(make_candidate(), tmp_path / "documents")]
    assert names == ["01_Lebenslauf.pdf", "02a_Zeugnis.pdf", "02b_Uebersetzung.pdf", "04_B2.pdf"]


def test_rebuild_removes_previous_application_pdf(tmp_path, monkeypatch):
    application = setup(tmp_path, monkeypatch)
    (application.folder / "Bewerbung_old_name.pdf").write_bytes(b"old")
    applications.create_draft(application, env={})
    assert [path.name for path in application.folder.glob("Bewerbung_*.pdf")] == ["Bewerbung_Max_Paul_Test_Muster_GmbH.pdf"]


def test_address_lines_drop_region_suffix():
    assert applications.address_lines("Chemnitzer Str. 64, 09599 Freiberg, Sachsen") == ["Chemnitzer Str. 64", "09599 Freiberg"]
    assert applications.address_lines("Am Sommerberg 21, 97816 Lohr am Main") == ["Am Sommerberg 21", "97816 Lohr am Main"]
    assert applications.address_lines("Musterstadt") == ["Musterstadt"]


def test_email_body_ends_with_contact_signature():
    profile = {"name": "Max Test", "contact": {"phone": "+237 600"}, "mailbox": {"address": "max@example.org"}}
    body = applications.email_body("Sehr geehrte Damen und Herren,\n\nText\n\nMit freundlichen Grüßen\n\nMax Test", profile)
    assert body.endswith("Max Test\nTel.: +237 600\nE-Mail: max@example.org\n")
