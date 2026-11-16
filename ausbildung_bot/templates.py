import html
import re
from pathlib import Path

import yaml

from .config import ROOT, Candidate

TEMPLATES_DIR = ROOT / "templates"
SKIP_PREFIX = "SKIP:"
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


def salutation(ad_text: str) -> str:
    text = _clean(ad_text)
    matches = [m for m in CONTACT.finditer(text) if "hierfür" not in m.group(0)] + list(CONTACT_LINE.finditer(text))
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
        found = found or next((rule["text"] for rule in rules if rule.get("scope") != "title" and _matches(rule["match"], ad_text)), None)
        return found or part.get("default", "")
    if "all" in part:
        texts = [rule["text"] for rule in part["all"] if _matches(rule["match"], ad_text)]
        return " ".join(texts[: part.get("max", len(texts))])
    raise ValueError(f"unknown template part {part}")


def _paragraph(paragraph, ad_text: str, focus: str) -> str:
    parts = paragraph if isinstance(paragraph, list) else [paragraph]
    return " ".join(text for text in (_part(p, ad_text, focus).strip() for p in parts) if text)


def build_letter(template: dict, candidate: Candidate, offer: dict[str, str], ad_text: str) -> str:
    title = offer.get("title", "")
    focus = f"{title} {offer.get('employer', '')} {offer.get('occupation', '')}"
    occupation = next((o["text"] for o in template.get("occupations", []) if _matches(o["match"], focus)), None)
    occupation = occupation or next((o["text"] for o in template.get("occupations", []) if _matches(o["match"], ad_text)), None)
    if not occupation:
        return f"{SKIP_PREFIX} no occupation of the template matches '{title}'"
    start = offer.get("start", "").strip()
    if not re.match(r"\d{2}\.\d{2}\.\d{4}$", start):
        start = candidate.earliest_start.strftime("%d.%m.%Y") if candidate.earliest_start else ""
    if not start:
        return f"{SKIP_PREFIX} no start date in the offer or the profile"
    values = {"occupation": occupation, "start": start, "city": offer.get("city", ""), "refnr": offer.get("reference", "")}
    text = _clean(ad_text)
    body = [_paragraph(p, text, focus).format_map(values) for p in template["paragraphs"]]
    full_name = candidate.profile.get("full_name") or candidate.name
    lines = [
        "Betreff: " + template["subject"].format_map(values),
        "",
        salutation(ad_text),
        "",
        "\n\n".join(p for p in body if p),
        "",
        "Mit freundlichen Grüßen",
        "",
        full_name,
    ]
    return "\n".join(lines)
