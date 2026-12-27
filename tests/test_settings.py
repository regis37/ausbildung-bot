import pytest
from test_web import app, client_for, csrf_of, users  # noqa: F401 (fixtures)

from ausbildung_bot import storage
from ausbildung_bot.services import settings as app_settings
from ausbildung_bot.web import views
from ausbildung_bot.worker import run_settings


def file_value(key):
    return app_settings.file_values().get(key, app_settings.BY_KEY[key].default)


def test_validate_keeps_values_in_their_range():
    assert app_settings.validate("daily_limit", " 25 ") == 25
    assert app_settings.validate("daily_limit", "") is None
    for raw in ("0", "61", "abc"):
        with pytest.raises(ValueError):
            app_settings.validate("daily_limit", raw)
    with pytest.raises(ValueError):
        app_settings.validate("writer", "api")


def test_a_higher_daily_limit_raises_the_sends_per_run():
    assert app_settings.apply({"daily_limit": 20, "max_per_run": 6}, {"daily_limit": 40})["max_per_run"] == 11
    assert app_settings.apply({"daily_limit": 20, "max_per_run": 6}, {"daily_limit": 8})["max_per_run"] == 6
    assert app_settings.apply({"daily_limit": 20, "max_per_run": 6}, {"min_score": 40}) == {"daily_limit": 20, "max_per_run": 6, "min_score": 40}


def test_the_bot_uses_the_values_set_in_the_app(temporary_storage):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        assert run_settings.load_settings()["daily_limit"] == file_value("daily_limit")
        return
    app_settings.save(temporary_storage.connection, "daily_limit", 33)
    app_settings.save(temporary_storage.connection, "min_score", 40)
    loaded = run_settings.load_settings()
    assert loaded["daily_limit"] == 33 and loaded["min_score"] == 40 and loaded["max_per_run"] >= 10
    assert views.daily_limit() == 33
    app_settings.save(temporary_storage.connection, "daily_limit", None)
    assert run_settings.load_settings()["daily_limit"] == file_value("daily_limit")


def test_only_admins_see_the_settings_page(app, users):  # noqa: F811
    member = client_for(app, users, "member@example.org", status="active")
    assert member.get("/admin/settings").status_code == 403
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    page = admin.get("/admin/settings").text
    assert "Sends per day and candidate" in page and 'href="/admin/settings"' in page


def test_admin_changes_resets_and_cannot_break_a_setting(app, users, temporary_storage):  # noqa: F811
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    csrf = csrf_of(admin)
    current = {setting.key: str(file_value(setting.key)) for setting in app_settings.SETTINGS}
    response = admin.post("/admin/settings", data=current | {"daily_limit": "25", "csrf": csrf})
    assert response.status_code == 303 and response.headers["location"].endswith("notice=saved")
    assert app_settings.overrides(temporary_storage.connection) == {"daily_limit": 25}
    assert "Changed here" in admin.get("/admin/settings").text

    response = admin.post("/admin/settings", data=current | {"daily_limit": "500", "csrf": csrf})
    assert response.status_code == 400 and app_settings.overrides(temporary_storage.connection) == {"daily_limit": 25}

    admin.post("/admin/settings", data=current | {"csrf": csrf})
    assert app_settings.overrides(temporary_storage.connection) == {}
    events = temporary_storage.connection.execute("SELECT action, target, details FROM audit_log WHERE action = 'setting_changed'").fetchall()
    assert events == [("setting_changed", "daily_limit", f"{file_value('daily_limit')} -> 25"), ("setting_changed", "daily_limit", f"25 -> {file_value('daily_limit')}")]

    assert admin.post("/admin/settings", data=current | {"daily_limit": "25"}).status_code == 403


def test_admin_pauses_and_resumes_sending(app, users, temporary_storage):  # noqa: F811
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    csrf = csrf_of(admin)
    admin.post("/admin/settings/pause", data={"note": "Gmail blocked the mailbox", "csrf": csrf})
    assert temporary_storage.is_paused() and temporary_storage.pause_note() == "Gmail blocked the mailbox"
    assert "Sending paused" in admin.get("/").text
    admin.post("/admin/settings/resume", data={"csrf": csrf})
    assert not temporary_storage.is_paused()


def test_a_pause_without_a_reason_names_the_admin_in_the_language_of_the_page(app, users, temporary_storage):  # noqa: F811
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    admin.post("/admin/settings/pause", data={"note": "", "csrf": csrf_of(admin)})
    assert temporary_storage.pause_note() == "paused by admin"
    french = {"accept-language": "fr"}
    assert "mis en pause par admin" in admin.get("/admin/settings", headers=french).text
    temporary_storage.pause("pause par admin")  # stored before the switch to English
    assert "paused by admin" in admin.get("/admin/settings").text
    temporary_storage.pause("paused by mistake")
    assert "paused by mistake" in admin.get("/admin/settings", headers=french).text


def test_errors_with_values_follow_the_language_of_the_page(app, users, temporary_storage):  # noqa: F811
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    current = {setting.key: str(file_value(setting.key)) for setting in app_settings.SETTINGS}
    page = admin.post("/admin/settings", data=current | {"daily_limit": "500", "csrf": csrf_of(admin)}, headers={"accept-language": "fr"}).text
    assert "Envois par jour et par candidat : un nombre entre 1 et 60" in page
