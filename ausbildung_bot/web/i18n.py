"""Interface languages. English is the source text; French and German come from the catalog, English when a text is missing."""
from collections.abc import Callable

from ..core.messages import Message
from .i18n_catalog import CATALOG

LANGUAGES = {"en": "English", "fr": "Français", "de": "Deutsch"}
DEFAULT = "en"
COOKIE = "lang"
COOKIE_SECONDS = 365 * 24 * 3600
# French was the source text until 2026-12-27, and the notes of the priority lists stored before that are in French.
FROM_FRENCH = {texts["fr"]: english for english, texts in CATALOG.items()}

Translator = Callable[..., str]


def pick(cookie: str | None, accept_language: str | None) -> str:
    if cookie in LANGUAGES:
        return cookie
    weighted = []
    for part in (accept_language or "").split(","):
        tag, _, quality = part.strip().partition(";q=")
        try:
            weight = float(quality) if quality else 1.0
        except ValueError:
            weight = 0.0
        code = tag.strip().lower()[:2]
        if code in LANGUAGES:
            weighted.append((weight, code))
    return max(weighted)[1] if weighted else DEFAULT


def translator(lang: str) -> Translator:
    def translate(text: str, **values) -> str:
        if isinstance(text, Message):
            values = {name: translate(value) if isinstance(value, Message) else value for name, value in text.values.items()}
            text = text.pattern
        if text not in CATALOG:
            text = FROM_FRENCH.get(text, text)
        result = CATALOG.get(text, {}).get(lang) if lang != DEFAULT else None
        result = result or text
        return result.format(**values) if values else result
    return translate


def safe_next(target: str) -> str:
    """Only paths on this site, so the switcher cannot be used to send people elsewhere."""
    if not target.startswith("/") or target.startswith("//") or "\\" in target or "\n" in target or "\r" in target:
        return "/"
    return target
