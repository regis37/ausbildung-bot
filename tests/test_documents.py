import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.services.applications import NUMBERED_DOCUMENT
from ausbildung_bot.services import documents as docs
from ausbildung_bot.services.users import Users
from ausbildung_bot.web import create_app
from ausbildung_bot.web.routes import login_limiter

PDF = b"%PDF-1.4 test"
JPEG = b"\xff\xd8\xff\xe0 jpeg"


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_documents_keep_the_numbering_convention(tmp_path):
    folder = tmp_path / "doe-jane"
    docs.add(folder, PDF, "Lebenslauf")
    docs.add(folder, PDF, "Abiturzeugnis")
    docs.add(folder, PDF, "Goethe B2")
    docs.add(folder, PDF + b"t", "Abiturzeugnis Übersetzung", translation_of=1)
    assert names(folder) == ["01_Lebenslauf.pdf", "02a_Abiturzeugnis.pdf", "02b_Abiturzeugnis_Uebersetzung.pdf", "03_Goethe_B2.pdf"]
    assert all(NUMBERED_DOCUMENT.match(name) for name in names(folder))
    assert (folder / "02b_Abiturzeugnis_Uebersetzung.pdf").read_bytes() == PDF + b"t"

    docs.move(folder, "03_Goethe_B2.pdf", -1)
    assert names(folder) == ["01_Lebenslauf.pdf", "02_Goethe_B2.pdf", "03a_Abiturzeugnis.pdf", "03b_Abiturzeugnis_Uebersetzung.pdf"]
    assert (folder / "03b_Abiturzeugnis_Uebersetzung.pdf").read_bytes() == PDF + b"t"
    docs.move(folder, "01_Lebenslauf.pdf", -1)
    assert names(folder)[0] == "01_Lebenslauf.pdf"

    docs.delete(folder, "03b_Abiturzeugnis_Uebersetzung.pdf")
    assert names(folder) == ["01_Lebenslauf.pdf", "02_Goethe_B2.pdf", "03_Abiturzeugnis.pdf"]
    docs.delete(folder, "01_Lebenslauf.pdf")
    assert names(folder) == ["01_Goethe_B2.pdf", "02_Abiturzeugnis.pdf"]
    docs.replace(folder, "01_Goethe_B2.pdf", PDF + b"new")
    assert (folder / "01_Goethe_B2.pdf").read_bytes() == PDF + b"new"


def test_existing_files_are_respected(tmp_path):
    folder = tmp_path / "x"
    folder.mkdir()
    for name in ("01_Lebenslauf.pdf", "02a_Abiturzeugnis.pdf", "02b_Abiturzeugnis_Uebersetzung.pdf", "04_Goethe_B2.pdf", "notes.pdf", "photo.jpg"):
        (folder / name).write_bytes(PDF)
    docs.add(folder, PDF, "Praktikumsbescheinigung")
    assert names(folder) == ["01_Lebenslauf.pdf", "02a_Abiturzeugnis.pdf", "02b_Abiturzeugnis_Uebersetzung.pdf", "03_Goethe_B2.pdf", "04_Praktikumsbescheinigung.pdf", "notes.pdf", "photo.jpg"]
    assert docs.unattached(folder) == ["notes.pdf"]


def test_only_real_files_are_accepted(tmp_path):
    folder = tmp_path / "x"
    with pytest.raises(docs.DocumentError):
        docs.add(folder, b"<html>", "Lebenslauf")
    with pytest.raises(docs.DocumentError):
        docs.add(folder, b"%PDF-" + b"0" * docs.MAX_BYTES, "Lebenslauf")
    with pytest.raises(docs.DocumentError):
        docs.add(folder, PDF, "../../")
    with pytest.raises(docs.DocumentError):
        docs.set_photo(folder, b"GIF89a")
    assert docs.set_photo(folder, JPEG) == "photo.jpg"
    assert docs.set_photo(folder, b"\x89PNG\r\n\x1a\n png") == "photo.png" and docs.photo(folder) == "photo.png"
    with pytest.raises(docs.DocumentError):
        docs.delete(folder, "../secret.pdf")


@pytest.fixture
def client(temporary_storage, tmp_path):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    login_limiter.hits.clear()
    Users(temporary_storage.connection).create("member@example.org", "Member", "correct-horse-battery", status="active")
    client = TestClient(create_app(), follow_redirects=False)
    client.post("/login", data={"email": "member@example.org", "password": "correct-horse-battery"})
    csrf = client.get("/candidates/new").text.split('name="csrf" value="')[1].split('"')[0]
    client.post("/candidates/new", data={"first_name": "Jane", "last_name": "Doe", "domain": "nursing", "german_level": "B2", "status": "active", "csrf": csrf})
    return client, csrf, temporary_storage.root / "documents" / "doe-jane"


def test_upload_through_the_app(client):
    client, csrf, folder = client
    response = client.post("/candidates/doe-jane/documents", data={"label": "Lebenslauf", "other": "", "translation_of": "", "csrf": csrf}, files={"file": ("my cv (final).pdf", PDF, "application/pdf")})
    assert response.status_code == 303 and names(folder) == ["01_Lebenslauf.pdf"]
    bad = client.post("/candidates/doe-jane/documents", data={"label": "Lebenslauf", "csrf": csrf}, files={"file": ("x.pdf", b"MZ evil", "application/pdf")})
    assert "doc_error=seuls+les+fichiers+PDF" in bad.headers["location"] and names(folder) == ["01_Lebenslauf.pdf"]
    assert client.post("/candidates/doe-jane/documents", data={"label": "x", "csrf": "forged"}, files={"file": ("x.pdf", PDF)}).status_code == 403
    assert client.get("/candidates/doe-jane/documents/01_Lebenslauf.pdf").content == PDF
    assert client.get("/candidates/doe-jane/documents/..%2F..%2Fdata%2Fbot.db").status_code == 404
    page = client.get("/candidates/doe-jane?tab=documents").text
    assert "01_Lebenslauf.pdf" in page and "Documents<span class=\"visually-hidden\"> : fait" in page
