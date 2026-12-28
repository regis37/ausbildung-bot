import email
from email import policy

import pytest
from test_auto import TODAY, make_candidate

from ausbildung_bot import storage
from ausbildung_bot.core.reply_kinds import classify, is_automatic_header
from ausbildung_bot.services.replies import Application, Reply, _snippet
from ausbildung_bot.services.reply_log import ReplyLog
from ausbildung_bot.worker import reply_check, run_log, run_settings

RAW = b"From: personal@klinik.de\r\nTo: maria@example.org\r\nSubject: Einladung\r\nMessage-ID: <m1@klinik.de>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nGuten Tag, wir laden Sie zu einem Videogespraech ein.\r\n"


@pytest.mark.parametrize("subject, text, automatic, expected", [
    ("Einladung zum Vorstellungsgespräch", "", False, "invitation"),
    ("AW: Bewerbung um einen Ausbildungsplatz", "gerne möchten wir Sie zu einem Kennenlerngespräch per Video einladen", False, "invitation"),
    ("Ihre Bewerbung", "leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht berücksichtigen können", False, "rejection"),
    ("Absage", "", False, "rejection"),
    ("AW: Bewerbung", "Alle Ausbildungsplätze für 2027 sind bereits vergeben.", False, "rejection"),
    ("Automatische Antwort: [EXTERN] Bewerbung um einen Ausbildungsplatz", "Vielen Dank für Ihre Nachricht.", False, "acknowledgement"),
    ("Eingangsbestätigung Ihrer Bewerbung", "", False, "acknowledgement"),
    ("Re: Bewerbung", "Ich bin bis zum 20.11. nicht im Büro und ab dem 21.11. wieder erreichbar.", True, "out_of_office"),
    ("AW: Bewerbung", "Bitte senden Sie uns noch Ihr Zeugnis.", False, "other"),
    ("AW: Bewerbung", "Über eine Einladung zu einem Online-Gespräch würde ich mich sehr freuen.", False, "other"),
    ("AW: Bewerbung", "wir bestätigen Ihnen den Eingang Ihrer Bewerbung. Auswahlverfahren erfordern eine Anwesenheit vor Ort. Wir führen leider keine Bewerbungsgespräche über Skype durch.", False, "acknowledgement"),
    ("AW: Bewerbung", "Es ist uns leider nicht möglich, Ihre Bewerbung zu berücksichtigen. Wir bedauern, Ihnen keine günstigere Nachricht übermitteln zu können.", False, "rejection"),
    ("AW: Bewerbung", "Bewerbungen sind ausschließlich über unser Online-Bewerbermanagement möglich.", False, "other"),
    ("Ihre Bewerbung - Fehlende Unterlagen", "Das Auswahlverfahren findet in Präsenz statt, eine Online-Teilnahme ist leider nicht möglich. Bitte reichen Sie die fehlenden Unterlagen nach.", False, "other"),
    ("AW: Bewerbung", "Wir führen keine Gespräche per Video, laden Sie aber gerne zu einem Vorstellungsgespräch vor Ort ein.", False, "invitation"),
    ("Initiativbewerbung", "Sie benötigen einen Ausbildungsplatz. Bitte reichen Sie uns die Trägerbestätigung ein, sobald Sie einen Platz gefunden haben. Dann laden wir Sie gerne zu einem Online Vorstellungsgespräch ein.", False, "other"),
    ("Ihre Bewerbung", "Das Auswahlverfahren findet ausschließlich in Präsenz statt. Bitte geben Sie mir Bescheid, ob die Anreise möglich wäre. Sollte dies nicht der Fall sein, können wir Ihre Bewerbung leider nicht berücksichtigen.", False, "other"),
    ("Automatische Antwort: Bewerbung", "Vielen Dank für Ihre Bewerbung, deren Eingang wir Ihnen hiermit bestätigen. Wenn Sie nicht der Adressat sind, vernichten Sie diese E-Mail. Eine anderweitige Verwendung ist untersagt.", False, "acknowledgement"),
    ("Unzustellbar: Bewerbung um einen Ausbildungsplatz", "Die eingegebene E-Mail-Adresse konnte nicht gefunden werden.", True, "other"),
    ("AW: Bewerbung", "Die Stelle wurde bereits anderweitig besetzt.", False, "rejection"),
    ("AW: Bewerbung", "Nach sorgfältiger Prüfung haben wir uns entschieden, den Ausbildungsplatz anderweitig zu vergeben.", False, "rejection"),
    ("FIMAG GmbH: Ihre Bewerbung", "Nach sorgfältiger Prüfung haben wir uns jedoch entschieden, die Stelle mit einer anderen Person zu besetzen, deren Profil unseren Anforderungen näher entspricht.", False, "rejection"),
    ("AW: Bewerbung", "Wir haben den Ausbildungsplatz mit einem anderen Bewerber besetzt.", False, "rejection"),
    ("AW: Bewerbung", "Sehr geehrte Frau Becker, wir können keinen entsprechenden Platz anbieten und haben auch keinerlei Wohnraum zur Verfügung.", False, "rejection"),
    ("Ihre Bewerbung als Ausbildung Anlagenmechaniker*in", "vielen Dank f&uuml;r Ihre Bewerbung!&nbsp; Zu unserem Bedauern m&uuml;ssen wir Ihnen mitteilen, dass wir nach sorgf&auml;ltiger Pr&uuml;fung derzeit keine Einsatzm&ouml;glichkeit sehen.", False, "rejection"),
    ("Bewerbung um einen Ausbildungsplatz zur Pflegefachfrau ab 01.09.2027", "herzlichen Dank für die Zusendung Ihrer Bewerbung. Die Prüfung Ihrer Unterlagen wir eine gewisse Zeit in Anspruch nehmen – wir bitten daher um Ihre Geduld. Bitte beachten Sie, dass wir aus Sicherheitsgründen Anhänge ausschließlich im PDF-Format akzeptieren und öffnen. Anderweitige Anhänge können nicht berücksichtigt werden. Mit dieser E-Mail bestätigen wir Ihnen vorab den Eingang Ihrer Bewerbung.", False, "acknowledgement"),
    ("Ihre Bewerbung", "Leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht berücksichtigen können. Anhänge in anderen Formaten öffnen wir nicht.", False, "rejection"),
    ("Ihre Bewerbung", "Die Durchführung eines Online-Vorstellungsgespräches ist daher nicht möglich. Bitte geben Sie mir Bescheid, ob die Anreise möglich wäre.", False, "other"),
    ("Einladung", "Gerne laden wir Sie zu einem Videogespräch ein. Wenn der Termin nicht passt, melden Sie sich bitte.", False, "invitation"),
    ("AW: Bewerbung um einen Ausbildungsplatz als Anlagenmechaniker",
     "Wir verlangen für die Ausbildung mind. ein B2 Sprachzertifikat. Zudem lassen wir jeden Bewerber bei uns mind. eine Woche Probearbeiten bevor wir einen Ausbildungsvertrag anbieten. "
     "Somit empfehle ich Ihnen ein Visum zur Ausbildungsplatzsuche zu besorgen, damit wir uns in Deutschland kennenlernen können und sie ggf. nach dem Vorstellungsgespräch bei uns Probearbeiten können.",
     False, "other"),
    ("Ihre Bewerbung als Anlagenmechaniker", "Sehr geehrter Herr Mustermann, f&uuml;r Ihre Bewerbung danken wir Ihnen. Wir bitten Sie um etwas Geduld, da die Pr&uuml;fung einige Zeit in Anspruch nehmen wird.", False, "acknowledgement"),
    ("Hospital - Ihre Bewerbung", "wir freuen uns sehr &uuml;ber Ihre Bewerbung.&nbsp;Sobald wir Neuigkeiten f&uuml;r Sie haben, werden wir uns melden.", False, "acknowledgement"),
    ("Ihre Bewerbung", "Leider m&uuml;ssen wir Ihnen mitteilen, dass wir Sie nicht ber&uuml;cksichtigen k&ouml;nnen.", False, "rejection"),
    ("AW: Bewerbung", "Gerne laden wir Sie zu einem Videogespräch ein.\n\n-----Ursprüngliche Nachricht-----\nVon: Bewerber\nNach Erhalt des Vertrags beantrage ich umgehend mein Visum.", False, "invitation"),
    ("AW: Bewerbung", "Vielen Dank für Ihre Bewerbung. In die engere Vorauswahl konnten wir Sie leider nicht nehmen.", False, "rejection"),
    ("AW: Bewerbung", "Vielen Dank, aufgrund der Entfernung werden wir Sie nicht in die Vorstellungsrunde einladen.", False, "rejection"),
    ("Ihre Bewerbung", "Nach Überprüfung Ihrer Unterlagen, bedauern wir Ihnen mitteilen zu m&uuml;ssen, dass wir Ihnen die Position nicht anbieten können.", False, "rejection"),
    ("Eingangsbestätigung Ihrer Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbungsunterlagen. Es besteht eine Masernschutznachweispflicht. Ein Nachweis ist vor Aufnahme der Tätigkeit/der Hospitation vorzulegen.", False, "acknowledgement"),
    ("Ihre Bewerbung", "Ihre Bewerbung wurde durch das Bewerbungsformular (example.org) gesendet. Guten Tag, ich lebe noch in Kamerun und stelle mich gerne in einem Videogespräch vor.", False, "other"),
    ("Ihre Bewerbung", "Vielen Dank. Gerne laden wir Sie zur Hospitation ein. Den Masernschutz weisen Sie bitte nach.", False, "invitation"),
    ("Deine Bewerbung", "Deine Unterlagen sind bei uns angekommen. Wir melden uns zeitnah bei dir.", False, "other"),
    ("Ihre Bewerbung", "Ihre Unterlagen werden nun sorgfältig geprüft und wir werden uns so bald wie möglich mit Ihnen in Verbindung setzen.", False, "other"),
    ("Deine Bewerbung", "Deine Unterlagen sind bei uns angekommen. Damit wir sie bearbeiten können, fülle bitte unser Bewerbungsformular aus.", False, "other"),
    ("Bitte bestätigen Sie Ihre Bewerbung", "wir haben eine Onlinebewerbung erhalten. Bestätigen Sie bitte zunächst durch Klick auf den folgenden Link.", False, "other"),
    ("AW: Bewerbung", "Schau gerne vorbei und bewirb Dich direkt. Sobald Deine Bewerbung bei uns eingegangen ist, prüfen wir Deine Unterlagen und melden uns zeitnah.", False, "other"),
    ("AW: Bewerbung", "Wir freuen uns, Ihnen eine Zusage zu geben! Wir melden uns zeitnah wegen des Vertrags.", False, "other"),
    ("AW: Bewerbung", "Wir können Ihnen einen Ausbildungsplatz anbieten. Der Vertrag geht Ihnen in Kürze von uns zu.", False, "other"),
    ("AW: Bewerbung", "Herzlichen Glückwunsch, wir möchten Sie einstellen und melden uns in Kürze.", False, "other"),
    ("AW: Bewerbung", "Deine Unterlagen sind eingegangen. Bitte schick uns noch dein Zeugnis, wir melden uns zeitnah.", False, "other"),
    ("AW: Bewerbung", "Haben Sie am Montag um 10 Uhr Zeit für ein Telefonat? Bitte rufen Sie uns so bald wie möglich an, damit wir uns in Verbindung setzen.", False, "other"),
    ("AW: Bewerbung", "Ihre Unterlagen werden geprüft, wenn Sie uns das Sprachzertifikat senden.", False, "other"),
    ("AW: Bewerbung", "Ihre Unterlagen sind leider nicht eingegangen.", False, "other"),
    ("AW: Bewerbung", "Ihre Unterlagen sind unvollständig bei uns eingegangen.", False, "other"),
    ("AW: Bewerbung", "Wir können Ihre Unterlagen nicht prüfen, da der Anhang fehlt.", False, "other"),
    ("AW: Bewerbung", "Vor Aufnahme der Ausbildung laden wir Sie gerne zu einem Vorstellungsgespräch ein. Ihre Unterlagen sind eingegangen.", False, "invitation"),
    ("AW: Bewerbung", "Bitte bringen Sie zum Vorstellungsgespräch Ihren Masernschutznachweis mit.", False, "invitation"),
    ("AW: Bewerbung", "Leider bedauern wir Ihnen keine frühere Antwort geben zu können. Ihre Unterlagen werden geprüft.", False, "other"),
    ("AW: Bewerbung", "Ihre Bewerbung ist eingegangen. Wir informieren Sie direkt über das Ergebnis.", False, "acknowledgement"),
    ("AW: Bewerbung", "Ihre Unterlagen sind eingegangen. Bitte nutzen Sie für Rückfragen diese Adresse.", False, "other"),
    ("Automatische Antwort: Bewerbung", "Ich bin nicht im Haus. Bitte senden Sie dringende Anfragen an info@example.org.", False, "other"),
    ("Eingangsbestätigung", "Wir bestätigen den Eingang Ihrer Bewerbung. Ihre Daten werden 6 Monate nach Mitteilung der Absage gelöscht.", False, "acknowledgement"),
    ("AW: Bewerbung", "Gerne laden wir Sie zum Vorstellungsgespräch ein, die Fahrtkosten übernehmen wir.", False, "invitation"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte antworten Sie nicht auf diese E-Mail.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte schicken Sie uns das Sprachzertifikat, da es nicht beigefügt war.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Wir bitten Sie um Zusendung Ihres Sprachzertifikats.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte melden Sie sich telefonisch bei uns.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte nennen Sie uns drei Termine.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Rufen Sie uns an.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Sie haben uns überzeugt und können bei uns im September anfangen.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Die Einladung zum Vorstellungsgespräch am Montag finden Sie anbei, Fahrtkosten übernehmen wir.", False, "invitation"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Wir müssen Ihnen eine Absage erteilen und haben Ihre Unterlagen gelöscht.", False, "rejection"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Nach der Prüfung bedauern wir, Ihnen absagen zu müssen.", False, "rejection"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte haben Sie etwas Geduld.", False, "acknowledgement"),
    ("Eingangsbestätigung", "Wir bestätigen den Eingang Ihrer Bewerbung. Wenn Sie diese E-Mail irrtümlich erhalten haben, informieren Sie bitte sofort den Absender. Bitte prüfen Sie auch Ihr Spam-Postfach.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Wir nehmen Bewerbungen ausschließlich über unser Online-Portal entgegen.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Füllen Sie das Formular aus.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Klicken Sie auf den Link, um die Bewerbung abzuschließen.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte schicken Sie uns Ihr Zeugnis, wir haben Ihre erste Mail versehentlich gelöscht.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Bitte senden Sie Ihr Zeugnis erneut, es landete im Spam.", False, "other"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Im Falle einer Absage werden Ihre Daten gelöscht.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Ihre Daten löschen wir nach Versand der Absage.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Wir schreiben Ihnen wegen der Mitteilung der Absage: Ihre Bewerbung war nicht erfolgreich.", False, "rejection"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Im Fall der Einladung zum Vorstellungsgespräch übernehmen wir keine Fahrtkosten.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Kosten, die durch ein Vorstellungsgespräch entstehen, werden nicht erstattet.", False, "acknowledgement"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Das Vorstellungsgespräch findet am Montag statt, Fahrtkosten übernehmen wir nicht.", False, "invitation"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Die Fahrtkosten zum Vorstellungsgespräch am Montag übernehmen wir nicht.", False, "invitation"),
    ("AW: Bewerbung", "Wir bestätigen den Eingang Ihrer Bewerbung. Gerne laden wir Sie zum Vorstellungsgespräch ein, Fahrtkosten werden nicht erstattet.", False, "invitation"),
])
def test_classify(subject, text, automatic, expected):
    assert classify(subject, text, automatic) == expected


def test_automatic_headers():
    assert is_automatic_header({"Auto-Submitted": "auto-replied"})
    assert not is_automatic_header({"Auto-Submitted": "no"})
    assert is_automatic_header({"X-Autoreply": "yes"})
    assert not is_automatic_header({"Precedence": "bulk"})


def test_snippet_reads_umlauts_when_only_the_html_names_the_charset():
    html = '<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head><body>Leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht in der engeren Wahl berücksichtigt haben.</body></html>'
    raw = b"Content-Type: text/html\r\nContent-Transfer-Encoding: base64\r\n\r\n" + __import__("base64").encodebytes(html.encode("utf-8"))
    snippet = _snippet(email.message_from_bytes(raw, policy=policy.default))
    assert "Leider müssen" in snippet and "berücksichtigt" in snippet
    assert classify("Ihre Bewerbung um einen Ausbildungsplatz zur Heilerziehungspflegerin (m/w/d)", snippet) == "rejection"


def test_snippet_skips_the_style_block_of_an_html_mail():
    css = ".ck_content{ margin: 0px; font-family: Arial; font-size: 10pt; } " * 20
    html = f'<html><head><style>@import url("https://x.rexx-systems.com/a.css"); {css}</style></head><body><!-- layout --><p>Ihre Bewerbung vom 16.12.2026</p><p>Leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht weiter berücksichtigen können.</p></body></html>'
    message = email.message_from_string(f"Content-Type: text/html; charset=utf-8\n\n{html}", policy=policy.default)
    snippet = _snippet(message)
    assert snippet.startswith("Ihre Bewerbung vom 16.12.2026 Leider") and "ck_content" not in snippet
    assert classify("Ihre Bewerbung", snippet) == "rejection"


def test_snippet_drops_the_quoted_application():
    message = email.message_from_string("Content-Type: text/plain\n\nVielen Dank, wir melden uns.\n\nVon: Maria\nGesendet: Montag\nÜber eine Einladung würde ich mich freuen.", policy=policy.default)
    assert _snippet(message) == "Vielen Dank, wir melden uns."


@pytest.fixture
def replies_setup(temporary_storage, tmp_path, monkeypatch):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the reply log needs SQLite")
    folder = temporary_storage.application_folder("test-maria", "r1")
    folder.mkdir(parents=True)
    temporary_storage.update_status("test-maria", "r1", state="sent", recipient="personal@klinik.de", sent_at="2026-10-20T08:00:00")
    reply = Reply("<m1@klinik.de>", "personal@klinik.de", "Einladung", "2026-10-24T10:00", "wir laden Sie ein", Application(folder, "personal@klinik.de", "Klinik", "2026-10-20"), "invitation", RAW)
    sent, failures = [], []

    def send(message, *args):
        if failures:
            failures.pop()
            raise OSError("network down")
        sent.append(message)

    monkeypatch.setattr(reply_check, "fetch_replies", lambda *args, **kwargs: [reply])
    monkeypatch.setattr(reply_check, "sync_sent_drafts", lambda *args: [])
    monkeypatch.setattr(reply_check, "send_message", send)
    monkeypatch.setattr(run_log, "LOG_FILE", tmp_path / "auto.log")
    candidate = make_candidate(forward_to="family@example.org")
    return temporary_storage, candidate, reply, sent, failures


def run(candidate):
    reply_check.check_replies([candidate], run_settings.DEFAULTS, {"MAIL_PASSWORD_TEST_MARIA": "x", "ALERT_TO": "me@example.org"}, TODAY)


def test_reply_is_forwarded_once_with_the_original_attached(replies_setup):
    store, candidate, reply, sent, failures = replies_setup
    run(candidate)
    forward, notice = sent
    assert forward["To"] == "family@example.org" and forward["Subject"] == "[Invitation] Maria Test: Einladung"
    attached = {part.get_filename(): part for part in forward.iter_attachments()}
    assert b"Message-ID: <m1@klinik.de>" in attached["original-message.eml"].get_content()
    assert "Einladung" in forward.get_body(preferencelist=("plain",)).get_content()
    assert notice["To"] == "me@example.org" and "Invitation" in notice["Subject"]
    status = store.status("test-maria", "r1")
    assert status["reply_kind"] == "invitation" and status["outcome"] == "interview" and status["outcome_by"] == "reply"
    logged = ReplyLog(store).for_candidate("test-maria")[0]
    assert logged.forwarded_at and logged.notified_at and logged.refnr == "r1"
    assert store.seen_replies("test-maria") == {"<m1@klinik.de>"}


def test_failed_notification_is_retried_without_forwarding_twice(replies_setup):
    store, candidate, reply, sent, failures = replies_setup
    failed_once = []

    def notification_fails_once(message, *args):
        if message["To"] == "me@example.org" and not failed_once:
            failed_once.append(message)
            raise OSError("network down")
        sent.append(message)

    reply_check.send_message, original = notification_fails_once, reply_check.send_message
    try:
        run(candidate)
        assert [message["To"] for message in sent] == ["family@example.org"] and store.seen_replies("test-maria") == set()
        run(candidate)
        assert [message["To"] for message in sent] == ["family@example.org", "me@example.org"]
        assert store.seen_replies("test-maria") == {"<m1@klinik.de>"}
    finally:
        reply_check.send_message = original


def test_out_of_office_is_neither_forwarded_nor_notified(replies_setup):
    store, candidate, reply, sent, failures = replies_setup
    reply.kind = "out_of_office"
    run(candidate)
    assert sent == [] and store.seen_replies("test-maria") == {"<m1@klinik.de>"}
    assert ReplyLog(store).for_candidate("test-maria")[0].kind == "out_of_office"


def test_a_rejection_after_an_acknowledgement_wins_but_a_manual_outcome_stays(replies_setup):
    from ausbildung_bot.services.reply_log import status_values
    status = {"reply_at": "2026-10-21T09:00", "reply_subject": "Eingangsbestätigung", "reply_kind": "acknowledgement"}
    assert status_values(status, "2026-10-25T09:00", "x@klinik.de", "Absage", "rejection") == {"reply_kind": "rejection", "outcome": "rejected", "outcome_by": "reply"}
    assert status_values(status | {"outcome": "offer"}, "2026-10-25T09:00", "x@klinik.de", "Absage", "rejection") == {"reply_kind": "rejection"}
    assert status_values({"reply_at": "x", "reply_kind": "invitation", "outcome": "interview"}, "y", "z", "Eingangsbestätigung", "acknowledgement") == {}
    assert status_values({"reply_at": "x", "reply_kind": "invitation"}, "y", "z", "Eingangsbestätigung", "acknowledgement") == {"outcome": "interview", "outcome_by": "reply"}
    invited = {"reply_at": "x", "reply_kind": "invitation", "outcome": "interview", "outcome_by": "reply"}
    assert status_values(invited, "y", "z", "Absage", "rejection") == {"reply_kind": "rejection", "outcome": "rejected", "outcome_by": "reply"}
    assert status_values(invited, "x", "z", "AW: Bewerbung", "acknowledgement", replace=True) == {"reply_kind": "acknowledgement", "outcome": None, "outcome_by": None}
    assert status_values(invited | {"outcome_by": "Regis"}, "x", "z", "AW", "acknowledgement", replace=True) == {"reply_kind": "acknowledgement"}
    assert status_values({"reply_at": "x", "reply_subject": "AW: Bewerbung"}, "x", "z", "AW: Bewerbung", "acknowledgement", replace=True) == {"reply_kind": "acknowledgement"}


def test_no_separate_notification_when_the_forward_goes_to_the_alert_address(replies_setup):
    store, candidate, reply, sent, failures = replies_setup
    reply_check.check_replies([make_candidate(forward_to="Me@Example.org")], run_settings.DEFAULTS, {"MAIL_PASSWORD_TEST_MARIA": "x", "ALERT_TO": "me@example.org"}, TODAY)
    assert [message["To"] for message in sent] == ["Me@Example.org"]
    logged = ReplyLog(store).for_candidate("test-maria")[0]
    assert logged.forwarded_at and logged.notified_at
    assert store.seen_replies("test-maria") == {"<m1@klinik.de>"}


def test_acknowledgement_is_logged_but_not_forwarded(replies_setup):
    store, candidate, reply, sent, failures = replies_setup
    reply.kind = "acknowledgement"
    run(candidate)
    assert sent == [] and store.seen_replies("test-maria") == {"<m1@klinik.de>"}
    assert ReplyLog(store).for_candidate("test-maria")[0].kind == "acknowledgement"


def test_reply_is_matched_by_the_id_of_the_mail_it_answers(tmp_path):
    from ausbildung_bot.services.replies import Application as Sent
    from ausbildung_bot.services.replies import by_reference, match_application, sent_message_id
    folder = tmp_path / "r1"
    folder.mkdir()
    (folder / "sent.eml").write_bytes(b"From: maria@example.org\r\nMessage-ID: <abc.123@example.org>\r\nSubject: Bewerbung\r\n\r\nbody Message-ID: <wrong@x>\r\n")
    assert sent_message_id(folder) == "<abc.123@example.org>"
    nord = Sent(folder, "jobs@nord.de", "Nord", "2026-11-01", "<abc.123@example.org>")
    sued = Sent(tmp_path / "r2", "jobs@sued.de", "Süd", "2026-11-01", "<def.456@example.org>")
    assert match_application("noreply@portal.de", "Ihre Nachricht", "maria@example.org", [nord, sued], "<def.456@example.org>") == (True, sued)
    assert by_reference("X-Original-Message-ID: <abc.123@example.org>", [nord, sued]) is nord
    assert match_application("jobs@nord.de", "AW", "maria@example.org", [nord, sued]) == (True, nord)


def test_shared_mailbox_keeps_only_replies_that_name_the_candidate():
    from ausbildung_bot.services.replies import names_candidate
    maria = make_candidate()
    assert names_candidate(maria, "Sehr geehrte Frau Test, vielen Dank für Ihre Bewerbung")
    assert not names_candidate(maria, "Sehr geehrte Frau Nkouami, vielen Dank für Ihre Bewerbung")
    assert not names_candidate(maria, "Testergebnis folgt")
