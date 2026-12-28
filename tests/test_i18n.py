import ast
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.core.messages import Message
from ausbildung_bot.services import priority, settings
from ausbildung_bot.web import create_app, i18n, views
from ausbildung_bot.web.i18n_catalog import CATALOG
from ausbildung_bot.web.routes import login_limiter

TEMPLATES = Path(__file__).parent.parent / "ausbildung_bot" / "web" / "templates"
QUOTED = r'"((?:[^"\\]|\\.)*)"'


PACKAGE = TEMPLATES.parent.parent
COMMAND_LINE_ONLY = {"services/candidates.py", "services/portal.py"}
SHOWN_LISTS = {"errors", "problems", "warnings"}  # lists of messages the pages translate


def message_parts(node: ast.AST) -> list[ast.AST]:
    """The texts and f-strings of an expression: a text, a list of them, or a choice between two."""
    if isinstance(node, (ast.Constant, ast.JoinedStr)):
        return [node]
    if isinstance(node, ast.IfExp):
        return message_parts(node.body) + message_parts(node.orelse)
    if isinstance(node, ast.List):
        return [part for element in node.elts for part in message_parts(element)]
    if isinstance(node, ast.ListComp):
        return message_parts(node.elt)
    return []


def shown_in_call(node: ast.Call) -> list[ast.AST]:
    function = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
    receiver = getattr(getattr(node.func, "value", None), "id", "")
    if function in ("Message", "DocumentError") or function == "append" and receiver in SHOWN_LISTS:
        return node.args[:1]
    if function in ("set_state", "withdraw"):
        return node.args[2:3]
    if function == "set_note":
        return node.args[1:2]
    if function == "page":
        return [keyword.value for keyword in node.keywords if keyword.arg in ("error", "errors")]
    return []


def shown_expressions(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.Call):
        return shown_in_call(node)
    if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in SHOWN_LISTS for target in node.targets):
        return [node.value]
    if isinstance(node, ast.Return):
        values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
        return [value for value in values if isinstance(value, ast.List)]
    return []


def shown_messages() -> tuple[set[str], list[str]]:
    """The messages the Python code hands to the pages, and the f-strings among them, which no catalog can translate."""
    texts, untranslatable = set(), []
    for path in [*(PACKAGE / "services").glob("*.py"), *(PACKAGE / "web").glob("*.py"), PACKAGE / "worker" / "auto.py", PACKAGE / "core" / "letter_checks.py"]:
        name = path.relative_to(PACKAGE).as_posix()
        if name in COMMAND_LINE_ONLY or name == "web/i18n_catalog.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for part in [part for shown in shown_expressions(node) for part in message_parts(shown)]:
                if isinstance(part, ast.JoinedStr):
                    untranslatable.append(f"{name}:{part.lineno}")
                elif isinstance(part.value, str) and part.value:
                    texts.add(part.value)
    return texts, untranslatable


def marked_texts() -> set[str]:
    found = set()
    for path in TEMPLATES.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        found |= set(re.findall(r"_\(\s*" + QUOTED, text))
        found |= set(re.findall(r"_\(\s*'((?:[^'\\]|\\.)*)'", text))
        found |= set(re.findall(r'\("(?:ok|bad|warn)", ' + QUOTED + r"\)", text))
    found |= set(re.findall(r"_\(" + QUOTED, (TEMPLATES.parent / "views.py").read_text(encoding="utf-8")))
    found |= shown_messages()[0]
    found |= {text for setting in settings.SETTINGS for text in (setting.label, setting.help)}
    found |= {label for _pattern, label, _tone in views.ACTIVITY if label}
    labels = [views.KIND_LABELS, views.OUTCOME_LABELS, views.DOMAIN_LABELS, views.READINESS_LABELS, views.STATE_LABELS, priority.STATE_LABELS]
    return found | {label for mapping in labels for label in mapping.values()}


def test_every_text_has_french_and_german():
    missing = sorted(text for text in marked_texts() if not CATALOG.get(text, {}).get("fr") or not CATALOG.get(text, {}).get("de"))
    assert missing == []


def test_messages_with_values_are_translatable():
    texts, untranslatable = shown_messages()
    assert untranslatable == []  # use Message("... {value}", value=...) instead of an f-string
    assert {"unknown document", "no letter yet", "the letter is missing", "approval not possible: {state}"} <= texts  # the scan sees them


def test_a_message_is_translated_with_its_values():
    message = Message("approval not possible: {state}", state=Message("sent"))
    assert message == "approval not possible: sent"
    assert i18n.translator("en")(message) == message
    assert i18n.translator("fr")(message) == "approbation impossible : envoyée"
    assert i18n.translator("fr")("Careful: {what}.", what=i18n.translator("fr")(message)) == "Attention : approbation impossible : envoyée."
    braces = Message("an application was already sent to {email}", email="{odd}@x.de")
    assert i18n.translator("de")(braces) == "an {odd}@x.de ging schon eine Bewerbung"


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
