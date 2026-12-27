import smtplib
from email.message import EmailMessage

import pytest

from ausbildung_bot.integrations import mail


class FakeImap:
    def __init__(self, drafts):
        self.drafts = drafts
        self.deleted = []
        self.expunged = False

    def select(self, folder):
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        return "OK", [b" ".join(str(number).encode() for number in self.drafts)]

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
    assert mail.password_key("mustermann-max") == "MAIL_PASSWORD_MUSTERMANN_MAX"


def test_long_subject_with_umlauts_keeps_its_spaces(tmp_path):
    import email as email_lib
    from email import policy as email_policy

    from ausbildung_bot.integrations.mail import build_message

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

    from ausbildung_bot.integrations import mail

    calls = []

    def flaky(host, port, context=None, timeout=None):
        calls.append(host)
        if len(calls) == 1:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return "connection"

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", flaky)
    assert mail._connect("smtp.example.org", 465, True, None, pause_seconds=0) == "connection"
    assert len(calls) == 2

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", lambda *args, **kwargs: (_ for _ in ()).throw(socket.gaierror(11001, "down")))
    with pytest.raises(socket.gaierror):
        mail._connect("smtp.example.org", 465, True, None, pause_seconds=0)


QP_REPLY = (
    b"From: Ausbildung <ausbildung@klinik.example>\r\n"
    b"To: anna@example.org\r\n"
    b"Subject: AW: Bewerbung\r\n"
    b"Date: Mon, 30 Nov 2026 16:39:00 +0100\r\n"
    b"MIME-Version: 1.0\r\n"
    b'Content-Type: multipart/mixed; boundary="b1"\r\n\r\n'
    b"--b1\r\n"
    b'Content-Type: text/plain; charset="utf-8"\r\n'
    b"Content-Transfer-Encoding: quoted-printable\r\n\r\n"
    b"vielen Dank f=C3=BCr Ihre Bewerbung und das damit zum Ausdruck gebrachte=20\r\n"
    b"Interesse an einem Ausbildungsplatz zur Pflegefachfrau /zum Pflegefachman=\r\n"
    b"n.\r\n\r\n"
    b"--b1\r\n"
    b'Content-Type: application/pdf; name="Einladung.pdf"\r\n'
    b'Content-Disposition: attachment; filename="Einladung.pdf"\r\n'
    b"Content-Transfer-Encoding: base64\r\n\r\n"
    b"JVBERi0xLjQK\r\n"
    b"--b1--\r\n"
)

HTML_REPLY = (
    b"From: jobs@firma.example\r\nTo: max@example.org\r\nSubject: Absage\r\nMIME-Version: 1.0\r\n"
    b'Content-Type: multipart/related; boundary="b2"\r\n\r\n'
    b"--b2\r\n"
    b'Content-Type: text/html; charset="utf-8"\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n'
    b"<html><head><style>p {width:100%}</style></head><body><p>Hallo Mustermann,</p><p>leider m=C3=BCssen wir=\r\n"
    b" Ihnen absagen &amp; w=C3=BCnschen<br>alles Gute.</p></body></html>\r\n"
    b"--b2\r\n"
    b'Content-Type: image/png; name="logo.png"\r\nContent-ID: <logo>\r\nContent-Disposition: inline; filename="logo.png"\r\n'
    b"Content-Transfer-Encoding: base64\r\n\r\niVBORw0KGgo=\r\n"
    b"--b2--\r\n"
)


def _parts(message):
    import email
    from email import policy
    parsed = email.message_from_bytes(bytes(message), policy=policy.default)
    body = parsed.get_body(preferencelist=("plain",)).get_content()
    files = {part.get_filename(): part for part in parsed.iter_attachments()}
    return parsed, body, files


def test_forward_shows_the_decoded_text_and_attaches_files():
    message = mail.build_forward("anna@example.org", "regis@example.org", "[Rejection] Anna", "Reply received by Anna.", QP_REPLY)
    parsed, body, files = _parts(message)
    assert "vielen Dank für Ihre Bewerbung und das damit zum Ausdruck gebrachte \nInteresse an einem" in body
    assert "zum Pflegefachmann." in body and "=C3" not in body and "=20" not in body
    assert "Subject: AW: Bewerbung" in body and "From: Ausbildung <ausbildung@klinik.example>" in body
    assert files["Einladung.pdf"].get_content() == b"%PDF-1.4\n"
    assert files["original-message.eml"].get_content_type() == "application/octet-stream"
    assert files["original-message.eml"].get_content() == QP_REPLY
    assert not any(part.get_content_type() == "message/rfc822" for part in parsed.walk())


def test_forward_turns_an_html_only_reply_into_text_without_layout_images():
    message = mail.build_forward("max@example.org", "regis@example.org", "[Rejection] Max", "Reply received.", HTML_REPLY)
    _, body, files = _parts(message)
    assert "Hallo Mustermann," in body and "leider müssen wir Ihnen absagen & wünschen\nalles Gute." in body
    assert "width" not in body and "<p>" not in body
    assert set(files) == {"original-message.eml"}


class FakeServer:
    """An SMTP connection that fails where the test wants."""
    def __init__(self, on_login=None, on_send=None, on_quit=None):
        self.on_login, self.on_send, self.on_quit, self.sent = on_login, on_send, on_quit, []

    def __enter__(self):
        return self

    def __exit__(self, *details):
        if self.on_quit:
            raise self.on_quit

    def login(self, address, password):
        if self.on_login:
            raise self.on_login

    def send_message(self, message):
        self.sent.append(message)
        if self.on_send:
            raise self.on_send


def send_through(monkeypatch, server):
    monkeypatch.setattr(mail, "_connect", lambda *args: server)
    mail.send_message(EmailMessage(), "gmail", "a@example.org", "x")


@pytest.mark.parametrize("error", [TimeoutError("no answer"), smtplib.SMTPServerDisconnected("closed")])
def test_a_connection_lost_during_the_send_leaves_the_delivery_unknown(monkeypatch, error):
    with pytest.raises(mail.DeliveryUnknown) as raised:
        send_through(monkeypatch, FakeServer(on_send=error))
    assert raised.value.__cause__ is error


@pytest.mark.parametrize("server", [
    FakeServer(on_login=smtplib.SMTPServerDisconnected("closed")),
    FakeServer(on_send=smtplib.SMTPDataError(550, b"spam")),
    FakeServer(on_send=smtplib.SMTPRecipientsRefused({})),
])
def test_an_error_before_the_send_or_a_clear_refusal_means_not_sent(monkeypatch, server):
    with pytest.raises(smtplib.SMTPException):
        send_through(monkeypatch, server)


def test_an_error_after_the_server_took_the_mail_is_ignored(monkeypatch):
    server = FakeServer(on_quit=smtplib.SMTPResponseException(421, b"busy"))
    send_through(monkeypatch, server)
    assert len(server.sent) == 1
