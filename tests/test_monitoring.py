import json
from datetime import date

from ausbildung_bot import auto
from ausbildung_bot.history import History

from test_auto import TODAY, make_candidate

SETTINGS = auto.DEFAULTS


def test_paused_run_does_nothing(tmp_path, monkeypatch):
    pause = tmp_path / "PAUSED"
    pause.write_text("paused", encoding="utf-8")
    monkeypatch.setattr(auto, "PAUSE_FILE", pause)
    monkeypatch.setattr(auto, "LOG_FILE", tmp_path / "auto.log")
    monkeypatch.setattr(auto, "process_candidate", lambda *args: (_ for _ in ()).throw(AssertionError("must not run")))
    assert auto.run_auto([make_candidate()], History(tmp_path / "history.json"), today=TODAY) == 0


def test_errors_alert_only_in_the_evening_when_day_incomplete():
    assert auto.alert_reasons(["timeout"], 0, TODAY, SETTINGS, TODAY, hour=9) == []
    assert auto.alert_reasons(["timeout"], SETTINGS["daily_limit"], TODAY, SETTINGS, TODAY, hour=20) == []
    assert auto.alert_reasons(["timeout"], 1, TODAY, SETTINGS, TODAY, hour=20) == ["timeout"]


def test_search_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "SEARCH_MARKER", tmp_path / "last_search.txt")
    assert not auto.searched_today(TODAY)
    auto.mark_searched(TODAY)
    assert auto.searched_today(TODAY) and not auto.searched_today(date(2026, 10, 26))


def test_match_reply_to_application(tmp_path):
    from ausbildung_bot.replies import Application, match_application
    known = [Application(tmp_path, "bewerbung@klinik.de", "Klinik", ""), Application(tmp_path, "chef@t-online.de", "Chef", "")]
    assert match_application("Bewerbung@Klinik.de", "Re: Hallo", "me@gmail.com", known) == (True, known[0])
    assert match_application("personal@klinik.de", "Einladung", "me@gmail.com", known) == (True, known[0])
    assert match_application("chef@t-online.de", "x", "me@gmail.com", known) == (True, known[1])
    assert match_application("other@t-online.de", "Newsletter", "me@gmail.com", known) == (False, None)
    assert match_application("noreply@softgarden.io", "Ihre Bewerbung bei Muster", "me@gmail.com", known) == (True, None)
    assert match_application("me@gmail.com", "Bewerbung", "me@gmail.com", known) == (False, None)


def test_sent_list_in_order(tmp_path):
    from openpyxl import load_workbook
    from ausbildung_bot.sent import sent_applications, write_sent_list
    letters = tmp_path / "letters"
    for refnr, status, employer in (("b", {"state": "sent", "sent_at": "2026-10-23T08:30:00", "recipient": "b@b.de", "reply_at": "2026-10-24T10:00"}, "B GmbH"), ("a", {"state": "sent", "sent_at": "2026-10-20T08:30:00", "recipient": "a@a.de"}, "A GmbH"), ("c", {"state": "drafted"}, "C GmbH")):
        folder = letters / "test-maria" / refnr
        folder.mkdir(parents=True)
        (folder / "status.json").write_text(json.dumps(status), encoding="utf-8")
        (folder / "offer.md").write_text(f"# Pflege\n\n- Employer: {employer}\n", encoding="utf-8")
    rows = sent_applications(make_candidate(), letters)
    assert [r["employer"] for r in rows] == ["A GmbH", "B GmbH"]
    sheet = load_workbook(write_sent_list(make_candidate(), rows, tmp_path / "out")).active
    assert [c.value for c in sheet[2]][:3] == [1, "20.10.2026 08:30", "A GmbH"]
    assert sheet.cell(row=3, column=6).value == "24.10.2026 10:00"


def test_alert_reasons():
    assert auto.alert_reasons([], 1, TODAY, SETTINGS, TODAY) == []
    assert auto.alert_reasons([], 0, date(2026, 10, 24), SETTINGS, TODAY) == []
    assert auto.alert_reasons([], 0, date(2026, 10, 22), SETTINGS, TODAY) == ["no application sent since 22.10.2026 (alert after 3 days)"]
    assert auto.alert_reasons(["SMTPAuthenticationError"], 2, TODAY, SETTINGS, TODAY) == ["SMTPAuthenticationError"]


def test_send_alert_once_per_day(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(auto, "send_message", lambda message, *args: sent.append(message))
    monkeypatch.setattr(auto, "LOG_FILE", tmp_path / "auto.log")
    alerts = tmp_path / "alerts.json"
    env = {"MAIL_PASSWORD_TEST_MARIA": "secret"}
    for _ in range(2):
        auto.send_alert(make_candidate(), ["broken"], SETTINGS, env, TODAY, alerts)
    assert len(sent) == 1
    assert sent[0]["To"] == "maria@example.org" and "- broken" in sent[0].get_content()
    assert json.loads(alerts.read_text(encoding="utf-8")) == {"test-maria": "2026-10-25"}
    auto.send_alert(make_candidate(), ["broken"], SETTINGS | {"alert_to": "me@example.org"}, env, date(2026, 10, 26), alerts)
    assert sent[1]["To"] == "me@example.org"


def test_last_sent(tmp_path):
    letters = tmp_path / "letters"
    for refnr, status in (("a", {"state": "sent", "sent_at": "2026-10-20T08:00:00"}), ("b", {"state": "sent", "sent_at": "2026-10-23T08:00:00"}), ("c", {"state": "drafted"})):
        folder = letters / "test-maria" / refnr
        folder.mkdir(parents=True)
        (folder / "status.json").write_text(json.dumps(status), encoding="utf-8")
    assert auto.last_sent(make_candidate(), letters) == date(2026, 10, 23)


def test_reply_from_a_subdomain_matches_the_application(tmp_path):
    from ausbildung_bot.replies import Application, match_application
    known = [Application(tmp_path, "gabriele.prinz@krefeld.de", "Stadt Krefeld", "")]
    assert match_application("katrin.holz+x@karriere.krefeld.de", "Fehlende Unterlagen", "me@gmail.com", known) == (True, known[0])
