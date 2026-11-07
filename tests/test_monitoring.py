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
