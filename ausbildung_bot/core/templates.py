import html
import re
from pathlib import Path

import yaml

from ..config import ROOT, Candidate
from .letter_checks import SKIP_PREFIX

TEMPLATES_DIR = ROOT / "templates"
CONTACT = re.compile(
    r"(?:Ansprechpartner(?:in)?|Ansprechperson|zu Händen|z\.\s?Hd\.?)\W{0,20}(?:[a-zäöüß]+\s+){0,3}?"
    r"(Frau|Herrn?)\s+(Dr\.\s+)?([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)"
    r"(?:\s+([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?))?(?=$|[\s,.;:()–-])"
)
CONTACT_LINE = re.compile(
    r"^[ \t]*(Frau|Herrn?)\s+(Dr\.\s+)?([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)"
    r"(?:[ \t]+([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?))?[ \t]*$",
    re.MULTILINE,
)
NOT_A_NAME = {"Tel", "Telefon", "Mail", "Fax", "Personal", "Personalabteilung", "Ausbildung", "Leitung", "Unter", "Sie", "Ihr", "Ihre", "Wir"}


def template_path(candidate: Candidate, directory: Path = TEMPLATES_DIR) -> Path:
    return directory / f"{candidate.id}.yaml"


def load_template(candidate: Candidate, directory: Path = TEMPLATES_DIR) -> dict:
    path = template_path(candidate, directory)
    if not path.exists():
        raise FileNotFoundError(f"no letter template {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _clean(text: str) -> str:
    return re.sub(r"[*_`]+", "", html.unescape(text or "")).replace("\xa0", " ")


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


SENTENCE_END = re.compile(r"[.!?\n]")
NEGATION = re.compile(r"\b(?:kein(?:e[nmrs]?)?|nicht|leider|ohne)\b", re.IGNORECASE)
# after the words: "Wohnmöglichkeiten können leider nicht gestellt werden", but not "…, sodass du nicht allein bist"
NEGATION_AFTER = re.compile(
    r"\b(?:kein(?:e[nmrs]?)?|leider)\b|\bnicht (?:möglich|gestellt|angeboten|vorhanden|zur Verfügung|bereitgestellt|übernommen|vermittelt)",
    re.IGNORECASE,
)
# "Bei Bewerber/innen aus dem Ausland: … Aufenthaltstitel": a list of papers foreigners must bring, not a welcome.
# also "Nachweis eines gleichwertigen Schulabschlusses … (für ausländische Bewerber)": a condition, not a welcome.
REQUIREMENT = re.compile(r"Aufenthaltstitel|Aufenthaltserlaubnis|Arbeitserlaubnis|Arbeits- und Aufenthalts|Nachweis|gleichwertig", re.IGNORECASE)
# "bei Bewerber/innen aus dem Ausland: Deutschkenntnisse B2 …", "Für internationale Bewerber*innen aus Nicht-EU-Staaten: …",
# "Wenn Du aus dem Ausland kommst, benötigen wir zusätzlich: …", "Bei Auszubildenden aus dem Ausland sind B1-Kenntnisse erwünscht":
# what this group must bring, not a welcome.
CONDITION_BEFORE = re.compile(r"\b(?:bei|für|wenn\s+(?:du|sie|ihr))\s+(?:\S+\s+){0,2}$", re.IGNORECASE)
CONDITION_AFTER = re.compile(
    r"[^.!?\n:]{0,40}:|[^.!?\n]{0,80}\b(?:erwünscht|erforderlich|benötig|notwendig|vorausgesetzt|nachzuweisen|Voraussetzung)",
    re.IGNORECASE,
)


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    before = [match.end() for match in SENTENCE_END.finditer(text, 0, start)]
    after = SENTENCE_END.search(text, end)
    return (before[-1] if before else 0), (after.end() if after else len(text))


def _sentence(text: str, start: int, end: int) -> str:
    first, last = _sentence_bounds(text, start, end)
    return text[first:last]


def _affirmed(pattern: str, text: str) -> bool:
    """The ad says it, in a sentence that is not negated ("leider keine Wohnmöglichkeit"), not a list heading
    ("Bewerber aus dem Ausland:") and not about papers to bring (residence permit)."""
    for match in re.finditer(pattern, text, flags=re.IGNORECASE):
        first, last = _sentence_bounds(text, match.start(), match.end())
        sentence, before, after = text[first:last], text[first: match.start()], text[match.end(): last]
        if NEGATION.search(before) or NEGATION_AFTER.search(after) or REQUIREMENT.search(sentence):
            continue
        if CONDITION_BEFORE.search(before) and CONDITION_AFTER.match(text, match.end()):
            continue  # "bei Bewerbern aus dem Ausland: …"
        if sentence.rstrip().endswith(":") and REQUIREMENT.search(text[match.end(): match.end() + 400]):
            continue  # heading of a list of papers to bring
        return True
    return False


def salutation(ad_text: str) -> str:
    text = _clean(ad_text)
    matches = [match for match in CONTACT.finditer(text) if "hierfür" not in match.group(0)] + list(CONTACT_LINE.finditer(text))
    for match in matches:
        title, doctor, first, second = match.groups()
        name = second if second and second not in NOT_A_NAME else first
        if name not in NOT_A_NAME:
            title = "Herr" if title.startswith("Herr") else "Frau"
            greeting = "Sehr geehrter" if title == "Herr" else "Sehr geehrte"
            return f"{greeting} {title} {doctor or ''}{name},"
    return "Sehr geehrte Damen und Herren,"


def _part(part, ad_text: str, focus: str) -> str:
    if isinstance(part, str):
        return part
    if "first" in part:
        rules = part["first"]
        found = next((rule["text"] for rule in rules if _matches(rule["match"], focus)), None)
        found = found or next((rule["text"] for rule in rules if rule.get("scope") != "title" and _affirmed(rule["match"], ad_text)), None)
        return found or part.get("default", "")
    if "all" in part:
        texts = [rule["text"] for rule in part["all"] if _affirmed(rule["match"], ad_text)]
        return " ".join(texts[: part.get("max", len(texts))])
    raise ValueError(f"unknown template part {part}")


def _paragraph(paragraph, ad_text: str, focus: str) -> str:
    parts = paragraph if isinstance(paragraph, list) else [paragraph]
    return " ".join(text for text in (_part(part, ad_text, focus).strip() for part in parts) if text)


def _values(template: dict, candidate: Candidate, offer: dict[str, str], ad_text: str) -> dict | str:
    title = offer.get("title", "")
    focus = f"{title} {offer.get('employer', '')} {offer.get('occupation', '')}"
    occupation = next((rule["text"] for rule in template.get("occupations", []) if _matches(rule["match"], focus)), None)
    occupation = occupation or next((rule["text"] for rule in template.get("occupations", []) if _matches(rule["match"], ad_text)), None)
    if not occupation:
        return f"{SKIP_PREFIX} no occupation of the template matches '{title}'"
    start = offer.get("start", "").strip()
    if not re.match(r"\d{2}\.\d{2}\.\d{4}$", start):
        start = candidate.earliest_start.strftime("%d.%m.%Y") if candidate.earliest_start else ""
    if not start:
        return f"{SKIP_PREFIX} no start date in the offer or the profile"
    return {
        "occupation": occupation, "start": start, "city": offer.get("city", ""), "refnr": offer.get("reference", ""),
        "employer": offer.get("employer", ""), "personal": offer.get("personal", ""), "focus": focus,
        "salutation": offer.get("salutation") or salutation(ad_text),
    }


def _variant(template: dict, spontaneous: bool) -> dict | str:
    if not spontaneous:
        return template
    variant = template.get("spontaneous")
    if not isinstance(variant, dict) or not variant.get("subject") or not variant.get("paragraphs"):
        return f"{SKIP_PREFIX} the letter template has no 'spontaneous' section for applications without an ad"
    return template | variant


def build_letter(template: dict, candidate: Candidate, offer: dict[str, str], ad_text: str, spontaneous: bool = False) -> str:
    template = _variant(template, spontaneous)
    if isinstance(template, str):
        return template
    values = _values(template, candidate, offer, ad_text)
    if isinstance(values, str):
        return values
    text = _clean(ad_text)
    body = [_paragraph(paragraph, text, values["focus"]).format_map(values) for paragraph in template["paragraphs"]]
    full_name = candidate.profile.get("full_name") or candidate.name
    lines = [
        "Betreff: " + template["subject"].format_map(values),
        "",
        values["salutation"],
        "",
        "\n\n".join(paragraph for paragraph in body if paragraph),
        "",
        "Mit freundlichen Grüßen",
        "",
        full_name,
    ]
    return "\n".join(lines)


def build_mail(template: dict, candidate: Candidate, offer: dict[str, str], ad_text: str, spontaneous: bool = False) -> str | None:
    """Short e-mail text sent with the PDF, from the template's optional 'email' section; None keeps the full letter as the e-mail."""
    template = _variant(template, spontaneous)
    if isinstance(template, str) or not isinstance(template.get("email"), str) or not template["email"].strip():
        return None
    values = _values(template, candidate, offer, ad_text)
    if isinstance(values, str):
        return None
    full_name = candidate.profile.get("full_name") or candidate.name
    return "\n".join([values["salutation"], "", template["email"].strip().format_map(values), "", "Mit freundlichen Grüßen", full_name])
