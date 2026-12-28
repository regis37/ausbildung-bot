import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from ..config import CODE_DIR, Candidate
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.messages import Message
from ..core.templates import build_letter, build_mail
from .applications import parse_offer
from .profiles import write_atomic

MAX_TEMPLATE_BYTES = 50_000
EXAMPLE = CODE_DIR / "templates" / "example.yaml"
SAMPLE_LIMIT = 12


@dataclass
class Preview:
    refnr: str
    title: str
    employer: str
    letter: str = ""
    mail: str = ""
    skipped: str = ""
    problems: list[str] = field(default_factory=list)
    error: str = ""


def parse_template(text: str) -> tuple[dict | None, list[str]]:
    if len(text.encode("utf-8")) > MAX_TEMPLATE_BYTES:
        return None, ["the template is too long"]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        return None, [Message("YAML syntax error (line {line})", line=mark.line + 1) if mark else "YAML syntax error"]
    if not isinstance(data, dict):
        return None, ["the template must contain subject, occupations and paragraphs"]
    errors = []
    if not isinstance(data.get("subject"), str) or not data["subject"].strip():
        errors.append("'subject' must be a text")
    occupations = data.get("occupations")
    if not isinstance(occupations, list) or not occupations or not all(
        isinstance(occupation, dict) and "match" in occupation and "text" in occupation for occupation in occupations
    ):
        errors.append("'occupations' must be a list of {match, text}")
    if not isinstance(data.get("paragraphs"), list) or not data["paragraphs"]:
        errors.append("'paragraphs' must be a list that is not empty")
    if "email" in data and (not isinstance(data["email"], str) or not data["email"].strip()):
        errors.append("'email' must be a text (the short e-mail sent with the PDF)")
    spontaneous = data.get("spontaneous")
    if spontaneous is not None and (not isinstance(spontaneous, dict) or not isinstance(spontaneous.get("subject"), str) or not isinstance(spontaneous.get("paragraphs"), list) or not spontaneous["paragraphs"]):
        errors.append("'spontaneous' must have a 'subject' text and a 'paragraphs' list that is not empty")
    for rule in (occupations or []) if isinstance(occupations, list) else []:
        try:
            re.compile(str(rule.get("match", "")) if isinstance(rule, dict) else "")
        except re.error:
            errors.append(Message("invalid pattern '{pattern}'", pattern=rule.get("match")))
    return (None, errors) if errors else (data, [])


def sample_offers(letters_dir: Path, candidate_id: str, limit: int = SAMPLE_LIMIT) -> list[Path]:
    offers = [
        offer for offer in (letters_dir / candidate_id).glob("*/offer.md")
        if not offer.parent.name.startswith("prio-") and "(description not available)" not in offer.read_text(encoding="utf-8")
    ]
    return [offer.parent for offer in sorted(offers, key=lambda offer: offer.stat().st_mtime, reverse=True)[:limit]]


def history_start(connection: sqlite3.Connection, candidate_id: str, refnr: str) -> str:
    row = connection.execute("SELECT entry FROM history WHERE key = ?", (f"{candidate_id}:{refnr}",)).fetchone()
    start = json.loads(row[0]).get("start") if row else None
    return date.fromisoformat(start).strftime("%d.%m.%Y") if start else ""


def preview(template: dict, candidate: Candidate, folder: Path, start: str = "") -> Preview:
    offer_text = (folder / "offer.md").read_text(encoding="utf-8")
    details = parse_offer(folder / "offer.md") | ({"start": start} if start else {})
    result = Preview(folder.name, details.get("title", ""), details.get("employer", ""))
    try:
        letter = build_letter(template, candidate, details, offer_text)
    except (KeyError, ValueError, TypeError, IndexError, re.error) as error:
        result.error = f"{type(error).__name__}: {error}"
        return result
    if letter.startswith(SKIP_PREFIX):
        result.skipped = letter[len(SKIP_PREFIX):].strip()
    else:
        result.letter = letter
        try:
            result.mail = build_mail(template, candidate, details, offer_text) or ""
        except (KeyError, ValueError, TypeError, IndexError) as error:
            result.error = f"e-mail section: {type(error).__name__}: {error}"
        result.problems = letter_problems(letter, candidate)
    return result


def check_against_samples(template: dict, candidate: Candidate, folders: list[Path]) -> list[str]:
    return [f"{result.refnr}: {result.error}" for result in (preview(template, candidate, folder) for folder in folders[:3]) if result.error]


def save(path: Path, text: str) -> None:
    if path.exists():
        write_atomic(path.with_suffix(".yaml.bak"), path.read_text(encoding="utf-8"))
    write_atomic(path, text.replace("\r\n", "\n"))


def initial_text(path: Path) -> tuple[str, bool]:
    if path.exists():
        return path.read_text(encoding="utf-8"), True
    return EXAMPLE.read_text(encoding="utf-8"), False
