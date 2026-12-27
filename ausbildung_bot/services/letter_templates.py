import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from .applications import parse_offer
from ..config import CODE_DIR, Candidate
from ..core.templates import SKIP_PREFIX, build_letter, build_mail
from ..core.letter_checks import letter_problems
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
        return None, ["la lettre-type est trop longue"]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        return None, [f"erreur de syntaxe YAML{where.replace('line', 'ligne')}"]
    if not isinstance(data, dict):
        return None, ["la lettre-type doit contenir subject, occupations et paragraphs"]
    errors = []
    if not isinstance(data.get("subject"), str) or not data["subject"].strip():
        errors.append("'subject' doit être un texte")
    occupations = data.get("occupations")
    if not isinstance(occupations, list) or not occupations or not all(isinstance(o, dict) and "match" in o and "text" in o for o in occupations):
        errors.append("'occupations' doit être une liste de {match, text}")
    if not isinstance(data.get("paragraphs"), list) or not data["paragraphs"]:
        errors.append("'paragraphs' doit être une liste non vide")
    if "email" in data and (not isinstance(data["email"], str) or not data["email"].strip()):
        errors.append("'email' doit être un texte (le mail court envoyé avec le PDF)")
    spontaneous = data.get("spontaneous")
    if spontaneous is not None and (not isinstance(spontaneous, dict) or not isinstance(spontaneous.get("subject"), str) or not isinstance(spontaneous.get("paragraphs"), list) or not spontaneous["paragraphs"]):
        errors.append("'spontaneous' doit avoir un texte 'subject' et une liste 'paragraphs' non vide")
    for rule in (occupations or []) if isinstance(occupations, list) else []:
        try:
            re.compile(str(rule.get("match", "")) if isinstance(rule, dict) else "")
        except re.error:
            errors.append(f"motif invalide '{rule.get('match')}'")
    return (None, errors) if errors else (data, [])


def sample_offers(letters_dir: Path, candidate_id: str, limit: int = SAMPLE_LIMIT) -> list[Path]:
    offers = [p for p in (letters_dir / candidate_id).glob("*/offer.md") if not p.parent.name.startswith("prio-") and "(description not available)" not in p.read_text(encoding="utf-8")]
    return [p.parent for p in sorted(offers, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]]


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
    return [f"{p.refnr}: {p.error}" for p in (preview(template, candidate, f) for f in folders[:3]) if p.error]


def save(path: Path, text: str) -> None:
    if path.exists():
        write_atomic(path.with_suffix(".yaml.bak"), path.read_text(encoding="utf-8"))
    write_atomic(path, text.replace("\r\n", "\n"))


def initial_text(path: Path) -> tuple[str, bool]:
    if path.exists():
        return path.read_text(encoding="utf-8"), True
    return EXAMPLE.read_text(encoding="utf-8"), False
