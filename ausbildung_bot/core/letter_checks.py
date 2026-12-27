import re

from ..config import Candidate

SKIP_PREFIX = "SKIP:"
PLACEHOLDER = re.compile(r"\[[^\]]*\]|\{[^}]*\}|<[^>]*>|XX|\.\.\.")
SALUTATION = re.compile(r"^Sehr geehrte", re.MULTILINE)
CLOSING = "Mit freundlichen Grüßen"


def letter_problems(text: str, candidate: Candidate) -> list[str]:
    problems = []
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith("Betreff:"):
        problems.append("first line is not 'Betreff: ...'")
    if not SALUTATION.search(text):
        problems.append("no 'Sehr geehrte...' salutation")
    if CLOSING not in text:
        problems.append(f"no '{CLOSING}'")
    full_name = candidate.profile.get("full_name") or candidate.name
    if lines and lines[-1].strip() != full_name:
        problems.append(f"does not end with the full name '{full_name}'")
    words = len(text.split())
    if not 180 <= words <= 550:
        problems.append(f"{words} words (expected 180-550)")
    match = PLACEHOLDER.search(text)
    if match:
        problems.append(f"placeholder or markup '{match.group(0)}'")
    if "**" in text or "#" in text:
        problems.append("Markdown formatting")
    return problems
