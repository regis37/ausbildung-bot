import html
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
    r"\babsage\b|leider (?:müssen|haben|können|ist|sind|mitteilen)|nicht (?:möglich, )?.{0,40}berücksichtig|anderweitig (?:zu )?(?:besetzt|besetzen|vergeben|entschieden|eingestellt)|keinen (?:entsprechenden |passenden |freien |)(?:ausbildungs)?platz (?:zu )?anbieten|bereits (?:alle |)(?:vergeben|besetzt)"
    r"|keine (?:weiteren |freien |)ausbildungspl|nicht (?:in die engere|weiter) |entschieden, (?:uns|ihre bewerbung)|nicht für sie entschieden"
    r"|wir bedauern|zu unserem bedauern|keine einsatzmöglichkeit|keine günstigere nachricht|mit (?:einer|einem) anderen (?:person|bewerber\w*|kandidat\w*) (?:zu )?besetz"
    r"|in die engere (?:vor)?(?:aus)?wahl konnten wir .{0,30}nicht|nicht in die vorstellungsrunde|bedauern wir,? ihnen",
    re.IGNORECASE,
)
INVITATION_TEXT = re.compile(
    r"einladung|vorstellungsgespräch|kennenlern|bewerbungsgespräch|videogespräch|videointerview|online-gespräch|telefoninterview"
    r"|probearbeit|hospitation|laden (?:wir )?sie .{0,40}ein|möchten sie gerne kennenlernen|terminvorschlag",
    re.IGNORECASE,
)
NEGATION_BEFORE = re.compile(r"\b(?:kein\w*|nicht)\b[^.!?]{0,30}$", re.IGNORECASE)
OWN_LETTER = re.compile(r"einladung.{0,40}freuen|über eine einladung", re.IGNORECASE)


# "Sollte dies nicht der Fall sein, können wir … leider nicht berücksichtigen", "sobald Sie einen Platz haben. Dann laden wir Sie ein":
# a rejection or an invitation under a condition is neither; a person has to answer.
CONDITION = re.compile(r"\b(?:sollten?|falls|sofern|sobald|wenn|nachdem)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?\n]")
NEGATION_AFTER = re.compile(r"\bnicht (?:möglich|statt)|\bausgeschlossen\b", re.IGNORECASE)
# "Besorgen Sie sich ein Visum zur Ausbildungsplatzsuche, damit wir uns in Deutschland kennenlernen": the employer asks the
# candidate to travel first. Neither an interview nor a rejection: a person has to weigh the cost and answer.
TRAVEL_FIRST = re.compile(
    r"\bvisum\b|visa-navigator|nach deutschland (?:zu )?(?:kommen|reisen|einreisen)|in deutschland kennen ?(?:zu )?lernen"
    r"|(?:nur|ausschließlich) (?:persönliche|in präsenz)|vor ort (?:kennen ?(?:zu )?lernen|vorstellen|sein)",
    re.IGNORECASE,
)
# "Anderweitige Anhänge können nicht berücksichtigt werden": what is not taken into account is a file, not the application.
NOT_THE_APPLICATION = re.compile(r"\banh[äa]ng|\bdateien?\b|dateiformat|pdf-format|\bformat\b", re.IGNORECASE)
# "Ein Masernschutznachweis ist vor Aufnahme der Tätigkeit/der Hospitation vorzulegen" is a standard notice, and "stelle mich
# gerne in einem Videogespräch vor" is our own text sent back by a web form: such a sentence invites no one.
NOT_AN_INVITATION = re.compile(r"\bmasern|\bvor aufnahme der\b|\bstelle mich\b", re.IGNORECASE)
BOUNCE_SUBJECT = re.compile(r"unzustellbar|undeliver|delivery status notification|mail delivery failed|returned mail|failure notice|non remis", re.IGNORECASE)


def _sentence_before(text: str, position: int) -> str:
    """The part of the sentence before position; when the sentence starts with "Dann", the sentence before it too."""
    ends = [m.end() for m in SENTENCE_END.finditer(text, 0, position)]
    start = ends[-1] if ends else 0
    before = text[start:position]
    if before.strip().lower().startswith("dann") and len(ends) > 1:
        before = text[ends[-2]:position]
    return before


def _unconditional(pattern: re.Pattern, text: str, negation: bool = False, not_about: re.Pattern | None = None) -> bool:
    for match in pattern.finditer(text):
        if CONDITION.search(_sentence_before(text, match.start())):
            continue
        if not_about and not_about.search(_sentence_before(text, match.start()) + SENTENCE_END.split(text[match.end():], maxsplit=1)[0]):
            continue
        if negation and NEGATION_BEFORE.search(text[: match.start()]):
            continue
        rest = SENTENCE_END.split(text[match.end():], maxsplit=1)[0]
        if negation and NEGATION_AFTER.search(rest):
            continue
        return True
    return False


QUOTED = re.compile(r"^\s*(?:-{2,}\s*(?:Ursprüngliche Nachricht|Original Message)|Von:|From:|Am .{5,80} schrieb|On .{5,80} wrote)", re.IGNORECASE | re.MULTILINE)


def _own_part(text: str) -> str:
    """The employer's own words, without our quoted application (which mentions the visa itself)."""
    quoted = QUOTED.search(text)
    return text[: quoted.start()] if quoted and quoted.start() > 0 else text


def _invited(text: str) -> bool:
    if OWN_LETTER.search(text):
        return False
    return _unconditional(INVITATION_TEXT, text, negation=True, not_about=NOT_AN_INVITATION)


ACKNOWLEDGEMENT_TEXT = re.compile(
    r"(?:eingang|erhalt) (?:ihrer|deiner|der) (?:online-?)?(?:bewerbung|nachricht)|(?:bewerbung|unterlagen) (?:ist|sind|wurden?|dankend|erfolgreich)\b.{0,30}(?:eingegangen|angekommen|erhalten)"
    r"|(?:bewerbung|unterlagen) (?:erhalten|eingegangen)|eingangs?bestätigung|bewerbungsformular .{0,30}gesendet|received your .{0,30}application"
    r"|\bum (?:etwas |ein wenig |ihre |deine )?geduld|sobald wir neuigkeiten|zeit in anspruch"
    r"|(?:bewerbung|unterlagen) .{0,40}(?:prüfen|geprüft|sichten|anschauen)"
    r"|(?:so (?:schnell|bald|zeitnah) wie möglich|schnellstmöglich|in kürze|zeitnah) .{0,40}(?:melden|in verbindung|von uns)|melden uns (?:so |schnellst|in kürze|zeitnah)",
    re.IGNORECASE,
)
# An acknowledgement is not forwarded to anyone, so a mail that also asks the candidate for something must not become one.
ACTION_TEXT = re.compile(
    r"bitte bestätigen sie|bestätigen sie bitte|bitte verifizier|benötigen wir (?:noch|von ihnen)|fehlende (?:unterlagen|nachweise)|formular aus\b"
    r"|\bbewirb dich\b|\bbitten\b[^.!?]{0,60}\bsich .{0,60}zu bewerben\b|bitte (?:bewerben sie sich|nutzen sie|laden sie|reichen sie|senden sie|schicken sie)|(?:(?<!jederzeit )hochzuladen|nachzureichen|einzureichen)\b"
    r"|(?:ausschließlich|nur|direkt) (?:online |digital )?über (?:unser|das|die)|keine bewerbungen",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    """HTML mails arrive with entities ("f&uuml;r", "&nbsp;") that the patterns would not match."""
    return html.unescape(text or "").replace("\xa0", " ")


def asks_for_action(text: str) -> bool:
    return bool(ACTION_TEXT.search(_plain(text)))


def classify(subject: str, text: str = "", automatic: bool = False) -> str:
    subject, text = _plain(subject), _plain(text)
    automatic = automatic or bool(AUTOMATIC_SUBJECT.search(subject))
    if automatic and OUT_OF_OFFICE_TEXT.search(subject + " " + text) and not REJECTION_TEXT.search(text):
        return OUT_OF_OFFICE
    if BOUNCE_SUBJECT.search(subject):
        return OTHER
    combined = f"{subject}\n{text}"
    if _unconditional(REJECTION_TEXT, combined, not_about=NOT_THE_APPLICATION):
        return REJECTION
    if TRAVEL_FIRST.search(_own_part(combined)):
        return OTHER
    if _invited(combined):
        return INVITATION
    if asks_for_action(_own_part(combined)):
        return OTHER
    if automatic or ACKNOWLEDGEMENT_TEXT.search(combined):
        return ACKNOWLEDGEMENT
    return OTHER


def is_automatic_header(headers) -> bool:
    auto_submitted = str(headers.get("Auto-Submitted", "")).strip().lower()
    precedence = str(headers.get("Precedence", "")).strip().lower()
    return (auto_submitted not in ("", "no")) or precedence == "auto_reply" or any(headers.get(name) for name in ("X-Autoreply", "X-Autorespond"))
