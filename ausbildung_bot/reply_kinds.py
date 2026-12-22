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
OUT_OF_OFFICE_TEXT = re.compile(r"abwesen|nicht im (?:büro|haus)\b|out of office|urlaub|ab dem \d|bin ab|wieder erreichbar|ausser haus|außer haus", re.IGNORECASE)
REJECTION_TEXT = re.compile(
    r"\babsage\b|leider (?:müssen|haben|können|ist|sind|mitteilen)|nicht (?:möglich, )?.{0,40}berücksichtig|anderweitig (?:zu )?(?:besetzt|besetzen|vergeben|entschieden|eingestellt)|keinen (?:entsprechenden |passenden |freien |)(?:ausbildungs)?platz (?:zu )?anbieten|bereits (?:alle |)(?:vergeben|besetzt)"
    r"|keine (?:weiteren |freien |)ausbildungspl|nicht (?:in die engere|weiter) |entschieden, (?:uns|ihre bewerbung)|nicht für sie entschieden"
    r"|wir bedauern|zu unserem bedauern|keine einsatzmöglichkeit|keine günstigere nachricht|mit (?:einer|einem) anderen (?:person|bewerber\w*|kandidat\w*) (?:zu )?besetz"
    r"|in die engere (?:vor)?(?:aus)?wahl konnten wir .{0,30}nicht|nicht in die vorstellungsrunde|bedauern wir,? ihnen mitteilen",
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
# Neither invites anyone: the standard notice "Ein Masernschutznachweis ist vor Aufnahme der Tätigkeit/der Hospitation vorzulegen",
# and our own "stelle mich gerne in einem Videogespräch vor" sent back by a web form. Only these words are left out, not the sentence.
NOT_AN_INVITATION = re.compile(r"vor aufnahme der tätigkeit\W+(?:(?:bzw\.|oder|und) )?(?:der )?hospitation|\bstelle mich [^.!?]{0,60}\bvor\b|vorstellungsgespräch für mich\b", re.IGNORECASE)
# Small print of a receipt: "im Fall der Einladung zum Vorstellungsgespräch keine Fahrtkosten", "nach Mitteilung der Absage gelöscht".
SMALL_PRINT = re.compile(r"kosten\b|\bspesen\b|\babsage\b.*\bgelöscht", re.IGNORECASE)
REALLY_ANSWERS = re.compile(r"\bladen\b|einladen|\bleider\b", re.IGNORECASE)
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
    return _unconditional(INVITATION_TEXT, NOT_AN_INVITATION.sub(" ", text), negation=True)


ACKNOWLEDGEMENT_TEXT = re.compile(
    r"(?:eingang|erhalt) (?:ihrer|deiner|der) (?:online-?)?(?:bewerbung|nachricht)|(?:bewerbung|unterlagen) (?:ist|sind|wurden?|dankend|erfolgreich)\b.{0,30}(?:eingegangen|angekommen|erhalten)"
    r"|(?:bewerbung|unterlagen) (?:erhalten|eingegangen)|eingangs?bestätigung|bewerbungsformular .{0,30}gesendet|received your .{0,30}application"
    r"|\bum (?:etwas |ein wenig |ihre |deine )?geduld|sobald wir neuigkeiten|zeit in anspruch"
    r"|(?:bewerbung|unterlagen) .{0,40}(?:prüfen|geprüft|sichten|anschauen)"
    r"|(?:so (?:schnell|bald|zeitnah) wie möglich|schnellstmöglich|in kürze|zeitnah) .{0,40}(?:melden|in verbindung|von uns)|melden uns (?:so |schnellst|in kürze|zeitnah)",
    re.IGNORECASE,
)
# An acknowledgement is not forwarded to anyone, so a mail that also offers, asks or reports a problem must not become one.
# When in doubt it stays "other": one mail too many to read is better than a missed offer.
_PORTAL = r"[^.!?]{0,80}(?:portal|formular|website|webseite|homepage|karriereseite|internetseite|bewerbungstool|online)"
_SEND = r"(?:send|schick|reich|lad|ruf|teil|gib|geb|füll|bestätig|verifizier|bewirb|bewerben|antwort|bring|klick|vervollständig|ergänz)\w*"
NOT_A_RECEIPT = re.compile(
    # an offer
    r"\bzusage\b|glückwunsch|platz (?:\w+ )?an(?:zu)?bieten|(?<!erhalt des )\b(?:ausbildungs)?vertrag(?:s|es)?\b|\b(?:sie|dich) [^.!?]{0,30}(?:einstellen|einzustellen)\b"
    # a request
    rf"|\bbitte (?:noch |uns )?{_SEND}(?![^.!?]{{0,40}}\bnicht\b)|\b{_SEND} (?:sie|uns|mir) (?:\w+ ){{0,6}}bitte\b|\bbewirb dich\b|\bbitten\b[^.!?]{{0,60}}\bsich [^.!?]{{0,60}}zu bewerben\b"
    r"|\b(?:wenn|sobald|damit) (?:sie|du) (?:uns|mir) [^.!?]{0,60}(?:send|schick|reich)\w*|formular aus\b|(?:(?<!jederzeit )hochzuladen|nachzureichen|einzureichen)\b"
    r"|benötigen wir (?:noch|von ihnen)(?! (?:etwas|einige|ein wenig) )|keine bewerbungen"
    rf"|\bbitte nutzen sie{_PORTAL}|(?:ausschließlich|nur|direkt) (?:online |digital )?über (?:unser|das|die){_PORTAL}"
    # a question
    r"|(?:^|[.!?,:\n] ?)(?:haben|hätten|können|könnten|sind|wären|würden|möchten|passt|hast|hättest|kannst|könntest|bist|wärst|möchtest|wann|wie (?:sieh|wär|pass)\w*) [^.!?]{3,200}\?(?=\s|$)"
    # something is missing or did not arrive
    r"|unvollständig|\bfehl(?:t|en|ende\w*)\b|beschädigt|(?:bewerbung|unterlagen|anhang|anhänge|anlagen?|dateien?) [^.!?]{0,40}\bnicht\b[^.!?]{0,30}(?:eingegangen|angekommen|erhalten|prüfen|öffnen|lesbar|lesen)",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    """HTML mails arrive with entities ("f&uuml;r", "&nbsp;") that the patterns would not match."""
    return html.unescape(text or "").replace("\xa0", " ")


def _without_small_print(text: str) -> str:
    """A sentence that really invites or refuses stays, even when it names the travel costs."""
    parts = re.split(r"([.!?\n])", text)
    return "".join(" " if SMALL_PRINT.search(part) and not REALLY_ANSWERS.search(part) else part for part in parts)


def classify(subject: str, text: str = "", automatic: bool = False) -> str:
    subject, text = _plain(subject), _plain(text)
    automatic = automatic or bool(AUTOMATIC_SUBJECT.search(subject))
    if automatic and OUT_OF_OFFICE_TEXT.search(subject + " " + text) and not REJECTION_TEXT.search(text):
        return OUT_OF_OFFICE
    if BOUNCE_SUBJECT.search(subject):
        return OTHER
    combined = f"{subject}\n{_without_small_print(text)}"
    if _unconditional(REJECTION_TEXT, combined, not_about=NOT_THE_APPLICATION):
        return REJECTION
    if TRAVEL_FIRST.search(_own_part(combined)):
        return OTHER
    if _invited(combined):
        return INVITATION
    if NOT_A_RECEIPT.search(_own_part(combined)):
        return OTHER
    if automatic or ACKNOWLEDGEMENT_TEXT.search(combined):
        return ACKNOWLEDGEMENT
    return OTHER


def classify_long(subject: str, snippet: str, long_text: str, automatic: bool = False) -> str:
    """The kind of a mail of which only the snippet is stored. A receipt must be one in the longer text too:
    the invitation, the refusal or the request may come after the thanks."""
    kind = classify(subject, snippet, automatic)
    if kind != ACKNOWLEDGEMENT:
        return kind
    longer = classify(subject, long_text, automatic)
    return ACKNOWLEDGEMENT if longer == OUT_OF_OFFICE else longer  # "Betriebsurlaub vom …" in the signature


def is_automatic_header(headers) -> bool:
    auto_submitted = str(headers.get("Auto-Submitted", "")).strip().lower()
    precedence = str(headers.get("Precedence", "")).strip().lower()
    return (auto_submitted not in ("", "no")) or precedence == "auto_reply" or any(headers.get(name) for name in ("X-Autoreply", "X-Autorespond"))
