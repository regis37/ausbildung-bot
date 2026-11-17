import re

INVITATION = "invitation"
REJECTION = "rejection"
ACKNOWLEDGEMENT = "acknowledgement"
OUT_OF_OFFICE = "out_of_office"
OTHER = "other"
KINDS = (INVITATION, REJECTION, ACKNOWLEDGEMENT, OUT_OF_OFFICE, OTHER)
AUTOMATIC_KINDS = (ACKNOWLEDGEMENT, OUT_OF_OFFICE)
OUTCOME_FOR_KIND = {INVITATION: "interview", REJECTION: "rejected"}
OUTCOMES = ("", "interview", "rejected", "offer", "accepted", "withdrawn")

AUTOMATIC_SUBJECT = re.compile(r"automatische antwort|auto(matic)?[ -]?reply|autoreply|abwesenheit|out of office|nicht im büro|eingangsbestätigung|empfangsbestätigung", re.IGNORECASE)
OUT_OF_OFFICE_TEXT = re.compile(r"abwesen|nicht im büro|out of office|urlaub|ab dem \d|bin ab|wieder erreichbar|ausser haus|außer haus", re.IGNORECASE)
REJECTION_TEXT = re.compile(
    r"\babsage\b|leider (?:müssen|haben|können|ist|sind|mitteilen|nicht möglich)|nicht (?:möglich, )?.{0,40}berücksichtig|anderweitig|bereits (?:alle |)(?:vergeben|besetzt)"
    r"|keine (?:weiteren |freien |)ausbildungspl|nicht (?:in die engere|weiter) |entschieden, (?:uns|ihre bewerbung)|nicht für sie entschieden"
    r"|wir bedauern|keine günstigere nachricht",
    re.IGNORECASE,
)
INVITATION_TEXT = re.compile(
    r"einladung|vorstellungsgespräch|kennenlern|bewerbungsgespräch|videogespräch|videointerview|online-gespräch|telefoninterview"
    r"|probearbeit|hospitation|laden (?:wir )?sie .{0,40}ein|möchten sie gerne kennenlernen|terminvorschlag",
    re.IGNORECASE,
)
NEGATION_BEFORE = re.compile(r"\b(?:kein\w*|nicht)\b[^.!?]{0,30}$", re.IGNORECASE)
OWN_LETTER = re.compile(r"einladung.{0,40}freuen|über eine einladung", re.IGNORECASE)


def _invited(text: str) -> bool:
    if OWN_LETTER.search(text):
        return False
    return any(not NEGATION_BEFORE.search(text[: match.start()]) for match in INVITATION_TEXT.finditer(text))
ACKNOWLEDGEMENT_TEXT = re.compile(r"eingang ihrer bewerbung|ihre bewerbung (?:ist|wurde) .{0,30}eingegangen|haben ihre bewerbung erhalten|bewerbung (?:erhalten|eingegangen)|eingangsbestätigung", re.IGNORECASE)


def classify(subject: str, text: str = "", automatic: bool = False) -> str:
    subject, text = subject or "", text or ""
    automatic = automatic or bool(AUTOMATIC_SUBJECT.search(subject))
    if automatic and OUT_OF_OFFICE_TEXT.search(subject + " " + text) and not REJECTION_TEXT.search(text):
        return OUT_OF_OFFICE
    combined = f"{subject}\n{text}"
    if REJECTION_TEXT.search(combined):
        return REJECTION
    if _invited(combined):
        return INVITATION
    if automatic or ACKNOWLEDGEMENT_TEXT.search(combined):
        return ACKNOWLEDGEMENT
    return OTHER


def is_automatic_header(headers) -> bool:
    auto_submitted = str(headers.get("Auto-Submitted", "")).strip().lower()
    precedence = str(headers.get("Precedence", "")).strip().lower()
    return (auto_submitted not in ("", "no")) or precedence == "auto_reply" or any(headers.get(name) for name in ("X-Autoreply", "X-Autorespond"))
