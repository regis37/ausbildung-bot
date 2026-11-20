import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.services import letter_templates as lt
from ausbildung_bot.services.users import Users
from ausbildung_bot.web import create_app
from ausbildung_bot.web.routes import login_limiter

OFFER = "# Ausbildung Pflegefachfrau (m/w/d)\n\n- Employer: Klinik Muster\n- Address: Hauptstr. 1, 12345 Musterstadt\n- Start: 01.09.2027\n- Email: a@klinik.de\n- Reference: r1\n\n## Description\n\nWir bieten eine Personalwohnung.\n"
TEMPLATE = """subject: "Bewerbung um einen Ausbildungsplatz {occupation} ab {start}"
occupations:
  - match: "Pflegefach"
    text: "zur Pflegefachfrau"
paragraphs:
  - "mit großem Interesse bewerbe ich mich um einen Ausbildungsplatz {occupation} in {city} zum {start}. Ich habe ein Praktikum im Krankenhaus gemacht und dort Patienten begleitet, gemessen, dokumentiert und viel über die Pflege gelernt."
  - "Ich spreche Deutsch auf dem Niveau B2 und lerne jeden Tag weiter. Die Arbeit mit Menschen liegt mir sehr am Herzen, und ich bin zuverlässig, geduldig und belastbar. Ich arbeite gerne im Team und übernehme Verantwortung."
  - "Derzeit lebe ich noch in Kamerun. Ein Vorstellungsgespräch kann daher nur online stattfinden. Nach Erhalt des Ausbildungsvertrags kann ich das Visumverfahren umgehend einleiten, sodass einem Ausbildungsbeginn zum {start} nichts im Wege steht."
  - "Über eine Einladung zu einem Online-Gespräch würde ich mich sehr freuen."
"""


def test_template_validation():
    assert lt.parse_template(TEMPLATE)[1] == []
    assert lt.parse_template("subject: [unclosed")[1][0].startswith("erreur de syntaxe YAML")
    assert lt.parse_template("- a list")[1]
    errors = lt.parse_template("subject: x\noccupations:\n  - match: '('\n    text: y\nparagraphs: [a]\n")[1]
    assert errors == ["motif invalide '('"]
    assert lt.parse_template("x" * (lt.MAX_TEMPLATE_BYTES + 1))[1] == ["la lettre-type est trop longue"]


@pytest.fixture
def client(temporary_storage):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    login_limiter.hits.clear()
    Users(temporary_storage.connection).create("member@example.org", "Member", "correct-horse-battery", status="active")
    client = TestClient(create_app(), follow_redirects=False)
    client.post("/login", data={"email": "member@example.org", "password": "correct-horse-battery"})
    csrf = client.get("/candidates/new").text.split('name="csrf" value="')[1].split('"')[0]
    client.post("/candidates/new", data={"first_name": "Maria", "last_name": "Test", "domain": "nursing", "german_level": "B2", "status": "active", "city": "Douala", "csrf": csrf})
    folder = temporary_storage.letters_dir / "test-maria" / "r1"
    folder.mkdir(parents=True)
    (folder / "offer.md").write_text(OFFER, encoding="utf-8")
    return client, csrf, temporary_storage.root / "templates" / "test-maria.yaml"


def test_preview_does_not_save_and_save_keeps_a_backup(client):
    client, csrf, path = client
    page = client.get("/candidates/test-maria/template").text
    assert "Pas encore de lettre-type" in page and "Ausbildung Pflegefachfrau" in page
    preview = client.post("/candidates/test-maria/template", data={"text": TEMPLATE, "action": "preview", "refnr": "r1", "csrf": csrf}).text
    assert "Betreff: Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab 01.09.2027" in preview
    assert "Sehr geehrte Damen und Herren" in preview and not path.exists()

    assert client.post("/candidates/test-maria/template", data={"text": TEMPLATE, "action": "save", "refnr": "r1", "csrf": csrf}).status_code == 303
    assert path.read_text(encoding="utf-8") == TEMPLATE
    client.post("/candidates/test-maria/template", data={"text": TEMPLATE.replace("Kamerun", "Douala"), "action": "save", "refnr": "r1", "csrf": csrf})
    assert "Douala" in path.read_text(encoding="utf-8") and path.with_suffix(".yaml.bak").read_text(encoding="utf-8") == TEMPLATE


def test_broken_templates_are_not_saved(client):
    client, csrf, path = client
    page = client.post("/candidates/test-maria/template", data={"text": "subject: [", "action": "save", "refnr": "r1", "csrf": csrf}).text
    assert "erreur de syntaxe YAML" in page and not path.exists()
    broken = TEMPLATE.replace("in {city}", "in {nowhere}")
    page = client.post("/candidates/test-maria/template", data={"text": broken, "action": "save", "refnr": "r1", "csrf": csrf}).text
    assert "KeyError" in page and not path.exists()
    assert client.post("/candidates/test-maria/template", data={"text": TEMPLATE, "action": "save", "csrf": "forged"}).status_code == 403
