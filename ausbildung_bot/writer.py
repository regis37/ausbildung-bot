import re
from pathlib import Path

import anthropic
import yaml

from .config import Candidate

DEFAULT_API_MODEL = "claude-haiku-5-5"
SERVER_FALLBACK_MODELS = ("claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
SKIP_PREFIX = "SKIP:"
PLACEHOLDER = re.compile(r"\[[^\]]*\]|\{[^}]*\}|<[^>]*>|XX|\.\.\.")
SALUTATION = re.compile(r"^Sehr geehrte", re.MULTILINE)
CLOSING = "Mit freundlichen Grüßen"
PRIVATE_PROFILE_KEYS = ("mailbox", "status", "searches", "auto_apply")

SYSTEM_PROMPT = """You write German cover letters (Anschreiben) for apprenticeship (Ausbildung) applications.
The candidate still lives in Cameroon and applies from abroad. The letter is sent by e-mail without anyone proofreading it, so it must be ready to send as written.

Facts:
- Use only facts from the candidate profile and the documents list. Never invent experience, grades, certificates, dates, skills or motivations that the profile does not support.
- Refer to two or three concrete points of the job ad (tasks, what the employer offers, the type of facility) to show the letter was written for this employer.
- Say that the candidate lives in Cameroon, that an interview can take place online (video call), and that the visa process can start as soon as the training contract is signed.
- Start date: the one in the ad; if the ad has none, the candidate's earliest possible start.
- Mention the attached documents, using the documents list.

Form:
- Plain text in German, no Markdown, no placeholders.
- Line 1: "Betreff: Bewerbung um einen Ausbildungsplatz als/zur/zum ... ab <date>". Then an empty line.
- Salutation: "Sehr geehrte Frau <Name>," or "Sehr geehrter Herr <Name>," when the ad names a contact person, otherwise "Sehr geehrte Damen und Herren,".
- 5 to 7 short paragraphs, about 250 to 380 words in total. Polite, natural German at B2 to C1 level, as the candidate would write it.
- End with "Mit freundlichen Grüßen", an empty line, and the candidate's full name. No address block and no date: those are added to the PDF separately.

Refusal:
If the ad is not an apprenticeship in the candidate's field, explicitly excludes applicants from abroad or requires an existing work permit, or requires a school degree the profile does not have, answer only "SKIP: <short reason in English>" instead of a letter."""


def profile_text(candidate: Candidate) -> str:
    public = {k: v for k, v in candidate.profile.items() if k not in PRIVATE_PROFILE_KEYS}
    return yaml.safe_dump(public, allow_unicode=True, sort_keys=False)


def build_prompt(candidate: Candidate, offer_text: str, documents: list[Path], examples: list[str]) -> str:
    parts = [f"<candidate_profile>\n{profile_text(candidate)}</candidate_profile>"]
    names = "\n".join(f"- {p.stem}" for p in documents) or "- (no documents)"
    parts.append(f"<documents>\n{names}\n</documents>")
    for example in examples:
        parts.append(f"<earlier_letter_of_this_candidate>\n{example.strip()}\n</earlier_letter_of_this_candidate>")
    if examples:
        parts.append("The earlier letters show the candidate's style. Reuse their tone and facts, never their employer-specific content.")
    parts.append(f"<job_ad>\n{offer_text.strip()}\n</job_ad>")
    parts.append("Write the cover letter for this job ad.")
    return "\n\n".join(parts)


class ApiWriter:
    def __init__(self, client: anthropic.Anthropic, model: str = DEFAULT_API_MODEL, effort: str = "medium"):
        self.client, self.model, self.effort = client, model, effort

    def write(self, system: str, prompt: str) -> str:
        request = {
            "model": self.model,
            "max_tokens": 16000,
            "output_config": {"effort": self.effort},
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }
        if self.model in SERVER_FALLBACK_MODELS:
            response = self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)
        else:
            response = self.client.messages.create(**request)
        if response.stop_reason == "refusal":
            return f"{SKIP_PREFIX} model declined the request"
        if response.stop_reason == "max_tokens":
            raise RuntimeError("letter generation hit max_tokens")
        return "".join(block.text for block in response.content if block.type == "text").strip()


def generate_letter(writer, candidate: Candidate, offer_text: str, documents: list[Path], examples: list[str]) -> str:
    return writer.write(SYSTEM_PROMPT, build_prompt(candidate, offer_text, documents, examples))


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
