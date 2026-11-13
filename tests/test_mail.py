from email.message import EmailMessage

from ausbildung_bot import mail


class FakeImap:
    def __init__(self, drafts):
        self.drafts = drafts
        self.deleted = []
        self.expunged = False

    def select(self, folder):
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        return "OK", [b" ".join(str(i).encode() for i in self.drafts)]

    def fetch(self, number, query):
        subject = self.drafts[int(number)]
        header = EmailMessage()
        header["Subject"] = subject
        return "OK", [(b"1", bytes(header))]

    def store(self, number, op, flags):
        self.deleted.append(int(number))

    def expunge(self):
        self.expunged = True


def test_only_drafts_with_same_subject_are_removed():
    imap = FakeImap({1: "Bewerbung als Anlagenmechaniker – Größe", 2: "Andere Bewerbung"})
    removed = mail._remove_matching_drafts(imap, '"Drafts"', "info@firma.de", "Bewerbung als Anlagenmechaniker – Größe")
    assert removed == 1
    assert imap.deleted == [1]
    assert imap.expunged


def test_password_key():
    assert mail.password_key("zebaze-ela-vanique") == "MAIL_PASSWORD_ZEBAZE_ELA_VANIQUE"


def test_long_subject_with_umlauts_keeps_its_spaces(tmp_path):
    import email as email_lib
    from email import policy as email_policy
    from ausbildung_bot.mail import build_message

    subject = "Bewerbung um einen Ausbildungsplatz als Anlagenmechaniker für Sanitär-, Heizungs- und Klimatechnik ab 01.09.2027"
    body = "Sehr geehrte Damen und Herren,\n\n" + "ich möchte mich bewerben und freue mich über Ihre Antwort. " * 20 + "\n\nMit freundlichen Grüßen"
    attachment = tmp_path / "Bewerbung.pdf"
    attachment.write_bytes(b"%PDF-1.4")
    raw = bytes(build_message("Max Müller", "max@example.org", "hr@example.de", subject, body, attachment, draft=False))
    back = email_lib.message_from_bytes(raw, policy=email_policy.default)
    assert str(back["Subject"]) == subject
    assert back.get_body(("plain",)).get_content().strip() == body.strip()
    assert max(len(line) for line in raw.split(b"\n")) <= 998


def test_connect_retries_once_on_dns_error(monkeypatch):
    import socket
    import pytest
    from ausbildung_bot import mail

    calls = []

    def flaky(host, port, context=None, timeout=None):
        calls.append(host)
        if len(calls) == 1:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return "connection"

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", flaky)
    assert mail._connect("smtp.example.org", 465, True, None, pause_seconds=0) == "connection"
    assert len(calls) == 2

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", lambda *a, **k: (_ for _ in ()).throw(socket.gaierror(11001, "down")))
    with pytest.raises(socket.gaierror):
        mail._connect("smtp.example.org", 465, True, None, pause_seconds=0)
