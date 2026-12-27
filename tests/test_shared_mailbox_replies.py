"""Two candidates of one shared mailbox wrote to two people of the same big employer (Asklepios, 14.12.2026):
the reply to Lea must not also land with Jonas."""
from datetime import date

import pytest

from ausbildung_bot.config import Candidate, SearchQuery
from ausbildung_bot.core.reply_kinds import classify_long
from ausbildung_bot.services import replies
from ausbildung_bot.services.replies import Application, fetch_replies

MAILBOX = {"provider": "gmail", "address": "shared@example.org"}
LEA_ID, JONAS_ID = "<lea.1@example.org>", "<jonas.1@example.org>"


def candidate(cid: str, full_name: str) -> Candidate:
    profile = {"name": full_name, "full_name": full_name, "mailbox": MAILBOX}
    return Candidate(cid, full_name, "nursing", "active", "B2", None, [SearchQuery("x")], mailbox=MAILBOX, profile=profile)


LEA = candidate("test-lea", "Lea Sophie Becker")
JONAS = candidate("test-jonas", "Jonas Peter Schmidt")


def reply(sender: str, text: str, in_reply_to: str = "") -> bytes:
    headers = f"From: {sender}\r\nTo: shared@example.org\r\nSubject: AW: Bewerbung\r\nMessage-ID: <r1@asklepios.com>\r\nDate: Mon, 14 Dec 2026 10:00:00 +0100\r\n"
    if in_reply_to:
        headers += f"In-Reply-To: {in_reply_to}\r\nReferences: {in_reply_to}\r\n"
    return (headers + "Content-Type: text/plain; charset=utf-8\r\n\r\n" + text + "\r\n").encode()


class FakeInbox:
    """One message in INBOX, or (spam=True) in the spam folder only."""

    def __init__(self, raw: bytes, spam: bool = False):
        self.raw, self.spam, self.folder = raw, spam, None

    def __call__(self, host):
        return self

    def login(self, address, password):
        return "OK", []

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"']

    def select(self, folder, readonly=False):
        self.folder = folder
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        return "OK", [b"1" if (self.folder != "INBOX") == self.spam else b""]

    def fetch(self, number, query):
        if "HEADER.FIELDS" in query:
            return "OK", [(b"1", self.raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n")]
        return "OK", [(b"1", self.raw)]

    def logout(self):
        pass


def fetch(monkeypatch, tmp_path, who: Candidate, raw: bytes, spam: bool = False) -> list:
    monkeypatch.setattr(replies.imaplib, "IMAP4_SSL", FakeInbox(raw, spam))
    lea = [Application(tmp_path / "20456-2355395-S", "n.leschke@asklepios.com", "Asklepios Lübben", "2026-12-10", LEA_ID)]
    jonas = [Application(tmp_path / "10000-1208195680-S", "s.dumoulin@asklepios.com", "Asklepios Stadtroda", "2026-12-10", JONAS_ID)]
    known, foreign = (lea, (JONAS_ID,)) if who is LEA else (jonas, (LEA_ID,))
    return fetch_replies(who, "x", known, set(), date(2026, 12, 15), shared=True, foreign_ids=foreign)


ANSWER_TO_LEA = reply("n.leschke@asklepios.com", "Sehr geehrte Frau Becker, vielen Dank für Ihre Bewerbung.", LEA_ID)


def test_reply_to_the_other_candidates_mail_is_not_hers(monkeypatch, tmp_path):
    assert fetch(monkeypatch, tmp_path, JONAS, ANSWER_TO_LEA) == []
    found = fetch(monkeypatch, tmp_path, LEA, ANSWER_TO_LEA)
    assert [reply.application.folder.name for reply in found] == ["20456-2355395-S"]


def test_same_domain_without_references_needs_the_candidates_name(monkeypatch, tmp_path):
    to_lea = reply("personal@asklepios.com", "Sehr geehrte Frau Becker, wir melden uns bald.")
    assert fetch(monkeypatch, tmp_path, JONAS, to_lea) == []
    to_jonas = reply("personal@asklepios.com", "Sehr geehrter Herr Schmidt, wir melden uns bald.")
    found = fetch(monkeypatch, tmp_path, JONAS, to_jonas)
    assert [reply.application.folder.name for reply in found] == ["10000-1208195680-S"]


@pytest.mark.parametrize("ending, kind", [
    ("", "acknowledgement"),
    ("Bitte senden Sie uns noch Ihr Zeugnis.", "other"),
    ("Gerne laden wir Sie zu einem Vorstellungsgespräch ein.", "other"),
    ("Gerne laden wir Sie zu einem Vorstellungsgespräch ein. Betriebsurlaub vom 23.12. bis 06.01.", "other"),
    ("Leider können wir eingereichte Unterlagen nicht zurücksenden.", "other"),
])
def test_what_comes_below_the_snippet_only_asks_for_a_look(monkeypatch, tmp_path, ending, kind):
    """Both the daily run and classify-replies --fetch: acknowledgements are not forwarded, so nothing may hide in one.
    Nor may standard text down there set the outcome by itself."""
    raw = reply("n.leschke@asklepios.com", "Sehr geehrte Frau Becker, wir bestätigen den Eingang Ihrer Bewerbung. " + "Unser Haus liegt im Grünen. " * 40 + ending, LEA_ID)
    assert [reply.kind for reply in fetch(monkeypatch, tmp_path, LEA, raw)] == [kind]
    [(snippet, long_text, automatic)] = replies.read_texts(LEA, "x", [("ref", "n.leschke@asklepios.com", "2026-12-14T10:00")]).values()
    assert classify_long("AW: Bewerbung", snippet, long_text, automatic) == kind


def test_received_is_in_local_time(monkeypatch, tmp_path):
    """A bounce dated -0800 (Google) looked nine hours older than the application it answered."""
    from datetime import datetime, timezone

    raw = ANSWER_TO_LEA.replace(b"Mon, 14 Dec 2026 10:00:00 +0100", b"Mon, 14 Dec 2026 15:03:00 -0800")
    found = fetch(monkeypatch, tmp_path, LEA, raw)
    expected = datetime(2026, 12, 14, 23, 3, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    assert found[0].received == expected.isoformat(timespec="minutes")


def test_a_reply_in_the_spam_folder_is_read(monkeypatch, tmp_path):
    """17.12.2026: a bounce for Jonas was only in Gmail's spam folder."""
    found = fetch(monkeypatch, tmp_path, LEA, ANSWER_TO_LEA, spam=True)
    assert [reply.application.folder.name for reply in found] == ["20456-2355395-S"]


def test_spam_that_only_says_bewerbung_is_left(monkeypatch, tmp_path):
    junk = reply("win@lottery.example", "Sehr geehrte Frau Becker, Sie haben gewonnen.").replace(b"<r1@asklepios.com>", b"<j1@lottery.example>")
    assert fetch(monkeypatch, tmp_path, LEA, junk) != []  # in INBOX the subject is enough
    assert fetch(monkeypatch, tmp_path, LEA, junk, spam=True) == []


class Folders:
    def __init__(self, *lines: bytes):
        self.lines = list(lines)

    def list(self):
        return "OK", self.lines


def test_spam_folder_of_gmail_and_yahoo():
    gmail = Folders(b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"', b'(\\Sent) "/" "[Gmail]/Gesendet"')
    yahoo = Folders(b'(\\HasNoChildren) "/" "Inbox"', b'(\\HasNoChildren) "/" "Bulk"', b'(\\Sent) "/" "Sent"')
    assert replies._spam_folder(gmail) == '"[Gmail]/Spam"'
    assert replies._spam_folder(yahoo) == '"Bulk"'
    assert replies._spam_folder(Folders(b'() "/" "INBOX"')) is None


def test_a_bounce_that_quotes_the_address_belongs_to_that_application(monkeypatch, tmp_path):
    bounce = reply("postmaster@asklepios.com", "Die Nachricht an n.leschke@asklepios.com wurde nicht zugestellt: Access denied.")
    assert fetch(monkeypatch, tmp_path, JONAS, bounce, spam=True) == []
    found = fetch(monkeypatch, tmp_path, LEA, bounce, spam=True)
    assert [reply.application.folder.name for reply in found] == ["20456-2355395-S"]
