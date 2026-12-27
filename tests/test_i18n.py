import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.services import priority
from ausbildung_bot.web import create_app, i18n, views
from ausbildung_bot.web.i18n_catalog import CATALOG
from ausbildung_bot.web.routes import login_limiter

TEMPLATES = Path(__file__).parent.parent / "ausbildung_bot" / "web" / "templates"
QUOTED = r'"((?:[^"\\]|\\.)*)"'


def marked_texts() -> set[str]:
    found = set()
    for path in TEMPLATES.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        found |= set(re.findall(r"_\(\s*" + QUOTED, text))
        found |= set(re.findall(r"_\(\s*'((?:[^'\\]|\\.)*)'", text))
        found |= set(re.findall(r'\("(?:ok|bad|warn)", ' + QUOTED + r"\)", text))
    found |= set(re.findall(r"_\(" + QUOTED, (TEMPLATES.parent / "views.py").read_text(encoding="utf-8")))
    labels = [views.KIND_LABELS, views.OUTCOME_LABELS, views.DOMAIN_LABELS, views.READINESS_LABELS, views.STATE_LABELS, priority.STATE_LABELS]
    return found | {label for mapping in labels for label in mapping.values()}


def test_every_text_has_french_and_german():
    missing = sorted(text for text in marked_texts() if not CATALOG.get(text, {}).get("fr") or not CATALOG.get(text, {}).get("de"))
    assert missing == []


def test_placeholders_survive_translation():
    for english, translations in CATALOG.items():
        wanted = set(re.findall(r"\{(\w+)\}", english))
        for lang, text in translations.items():
            assert set(re.findall(r"\{(\w+)\}", text)) == wanted, (lang, english)


def test_language_choice():
    assert i18n.pick("de", "en-US,en;q=0.9") == "de"
    assert i18n.pick(None, "en-US,en;q=0.9,de;q=0.8") == "en"
    assert i18n.pick(None, "es-ES,de;q=0.5") == "de"
    assert i18n.pick("xx", None) == "en"
    assert i18n.translator("fr")("{n} to review", n=3) == "3 à relire"
    assert i18n.translator("de")("unknown text") == "unknown text"



def test_a_french_note_stored_before_the_switch_is_still_translated():
    note = "la lettre manque"
    assert i18n.translator("en")(note) == "the letter is missing"
    assert i18n.translator("fr")(note) == note
    assert i18n.translator("de")(note) == i18n.translator("de")("the letter is missing") != note


@pytest.fixture
def client(temporary_storage):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    login_limiter.hits.clear()
    return TestClient(create_app(), follow_redirects=False)


def test_switcher_sets_a_cookie_and_stays_on_the_site(client):
    response = client.get("/lang/fr?next=/login")
    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert "lang=fr" in response.headers["set-cookie"] and "HttpOnly" in response.headers["set-cookie"]
    page = client.get("/login").text
    assert '<html lang="fr">' in page and "Connexion" in page and 'href="/lang/de?next=/login"' in page
    for target in ("https://evil.example", "//evil.example", "/\\evil.example"):
        assert client.get("/lang/de", params={"next": target}).headers["location"] == "/"
    assert "set-cookie" not in client.get("/lang/xx?next=/login").headers


def test_browser_language_is_the_default(client):
    page = client.get("/login", headers={"accept-language": "de-DE,de;q=0.9"}).text
    assert '<html lang="de">' in page and "Anmelden" in page and "Passwort" in page
    assert "Log in" in client.get("/login").text
