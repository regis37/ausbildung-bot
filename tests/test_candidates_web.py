import pytest
import yaml
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.integrations.mail import password_key
from ausbildung_bot.services import profiles
from ausbildung_bot.services.access import Access
from ausbildung_bot.services.secrets import KEY_FILE_VARIABLE, MailSecrets, MissingKey, runtime_env
from ausbildung_bot.services.users import Users
from ausbildung_bot.web import candidate_routes, create_app
from ausbildung_bot.web.routes import login_limiter

PASSWORD = "correct-horse-battery"
NEW = {"first_name": "Jane", "last_name": "Doe", "domain": "nursing", "german_level": "B2", "earliest_start": "2027-08-01", "status": "active", "phone": "+237 600", "address": "Rue 1\r\nDouala", "city": "Douala", "mailbox_provider": "gmail", "mailbox_address": "jane@gmail.com", "forward_to": "", "excluded_keywords": "Nachtdienst, Zeitarbeit", "preferred_regions": ["Bayern", "Sachsen"]}


@pytest.fixture
def setup(temporary_storage, tmp_path, monkeypatch):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    monkeypatch.delenv(KEY_FILE_VARIABLE, raising=False)
    monkeypatch.setattr("ausbildung_bot.integrations.mail.ENV_FILE", tmp_path / ".env")
    login_limiter.hits.clear()
    candidate_routes.connection_limiter.hits.clear()
    users = Users(temporary_storage.connection)
    return create_app(), users, temporary_storage


def login(app, users, email, **fields) -> tuple[TestClient, str]:
    users.create(email, email.split("@")[0], PASSWORD, status="active", **fields)
    client = TestClient(app, follow_redirects=False)
    client.post("/login", data={"email": email, "password": PASSWORD})
    csrf = client.get("/candidates/new").text.split('name="csrf" value="')[1].split('"')[0]
    return client, csrf


def create(client, csrf, **changes):
    return client.post("/candidates/new", data=NEW | {"csrf": csrf} | changes)


def test_member_creates_and_owns_a_candidate(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    response = create(member, csrf)
    assert response.status_code == 303 and response.headers["location"] == "/candidates/doe-jane"
    profile = yaml.safe_load((store.candidates_dir / "doe-jane.yaml").read_text(encoding="utf-8"))
    assert profile["name"] == "Jane Doe" and profile["auto_apply"] is False and profile["earliest_start"] == "2027-08-01"
    assert profile["contact"] == {"phone": "+237 600", "address": "Rue 1\nDouala", "city": "Douala"}
    assert profile["excluded_keywords"] == ["Nachtdienst", "Zeitarbeit"] and profile["preferred_regions"] == ["Bayern", "Sachsen"]
    assert (store.root / "documents" / "doe-jane").is_dir()
    ownership = Access(store.connection).ownership("doe-jane")
    me = users.by_email("member@example.org")
    assert ownership.owner_id == me.id and ownership.created_by == me.id
    page = member.get("/candidates/doe-jane").text
    assert "App password<span class=\"visually-hidden\">: missing" in page and "created by member" in page
    assert create(member, csrf).headers["location"] == "/candidates/doe-jane?notice=already_created"


def test_invalid_forms_and_csrf(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    assert create(member, "forged").status_code == 403
    page = create(member, csrf, domain="space", mailbox_address="nope", earliest_start="tomorrow").text
    assert "choose a field" in page and "invalid mailbox address" in page and "invalid start date" in page
    assert not (store.candidates_dir / "doe-jane.yaml").exists()


def test_edit_keeps_fields_the_form_does_not_show(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf)
    path = store.candidates_dir / "doe-jane.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "cv:\n  profile: Krankenpflege\n", encoding="utf-8")
    response = member.post("/candidates/doe-jane/edit", data=NEW | {"csrf": csrf, "city": "Yaoundé", "forward_to": "family@example.org"})
    assert response.status_code == 303
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert profile["cv"] == {"profile": "Krankenpflege"} and profile["contact"]["city"] == "Yaoundé" and profile["forward_to"] == "family@example.org"
    assert profile["name"] == "Jane Doe"


def test_other_members_cannot_see_or_change_the_candidate(setup):
    app, users, store = setup
    owner, csrf = login(app, users, "owner@example.org")
    create(owner, csrf)
    other, other_csrf = login(app, users, "other@example.org")
    assert other.get("/candidates/doe-jane/edit").status_code == 404
    assert other.post("/candidates/doe-jane/edit", data=NEW | {"csrf": other_csrf}).status_code == 404
    assert other.post("/candidates/doe-jane/password", data={"password": "x" * 16, "csrf": other_csrf}).status_code == 404
    assert other.post("/candidates/doe-jane/delete", data={"confirm": "doe-jane", "csrf": other_csrf}).status_code == 403


def test_password_is_encrypted_and_used_by_the_bot(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf)
    response = member.post("/candidates/doe-jane/password", data={"password": "abcd efgh ijkl mnop", "csrf": csrf})
    assert response.headers["location"].endswith("notice=password_saved")
    token = store.connection.execute("SELECT token FROM mailbox_secrets").fetchone()[0]
    assert "abcdefghijklmnop" not in token
    assert runtime_env()[password_key("doe-jane")] == "abcdefghijklmnop"
    page = member.get("/candidates/doe-jane").text
    assert "abcdefghijklmnop" not in page and "encrypted, never shown" in page
    (store.data_dir / "master.key").unlink()
    with pytest.raises(MissingKey):
        MailSecrets(store).password("doe-jane")


def test_auto_apply_needs_everything_ready(setup, monkeypatch):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf)
    response = member.post("/candidates/doe-jane/auto", data={"enabled": "1", "csrf": csrf})
    assert response.headers["location"].endswith("notice=missing")
    assert yaml.safe_load((store.candidates_dir / "doe-jane.yaml").read_text(encoding="utf-8"))["auto_apply"] is False
    member.post("/candidates/doe-jane/password", data={"password": "abcdefghijklmnop", "csrf": csrf})
    (store.root / "documents" / "doe-jane" / "01_Lebenslauf.pdf").write_bytes(b"%PDF-1.4")
    (store.root / "templates").mkdir(exist_ok=True)
    (store.root / "templates" / "doe-jane.yaml").write_text("subject: x\n", encoding="utf-8")
    response = member.post("/candidates/doe-jane/auto", data={"enabled": "1", "csrf": csrf})
    assert response.headers["location"].endswith("notice=test_needed")
    assert yaml.safe_load((store.candidates_dir / "doe-jane.yaml").read_text(encoding="utf-8"))["auto_apply"] is False

    calls = []
    monkeypatch.setattr(candidate_routes, "check_login", lambda *args: calls.append(args))
    assert member.post("/candidates/doe-jane/test-mail", data={"csrf": csrf}).headers["location"].endswith("notice=test_ok")
    assert calls == [("gmail", "jane@gmail.com", "abcdefghijklmnop")]
    member.post("/candidates/doe-jane/auto", data={"enabled": "1", "csrf": csrf})
    assert yaml.safe_load((store.candidates_dir / "doe-jane.yaml").read_text(encoding="utf-8"))["auto_apply"] is True
    assert [candidate.id for candidate in store.candidates() if candidate.profile.get("auto_apply")] == ["doe-jane"]


def test_auto_apply_stays_off_after_a_failed_mail_test(setup, monkeypatch):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf)
    member.post("/candidates/doe-jane/password", data={"password": "abcdefghijklmnop", "csrf": csrf})
    (store.root / "documents" / "doe-jane" / "01_Lebenslauf.pdf").write_bytes(b"%PDF-1.4")
    (store.root / "templates").mkdir(exist_ok=True)
    (store.root / "templates" / "doe-jane.yaml").write_text("subject: x\n", encoding="utf-8")

    def refused(*args):
        raise OSError("Connection unexpectedly closed")

    monkeypatch.setattr(candidate_routes, "check_login", refused)
    assert member.post("/candidates/doe-jane/test-mail", data={"csrf": csrf}).headers["location"].endswith("notice=test_failed")
    assert member.post("/candidates/doe-jane/auto", data={"enabled": "1", "csrf": csrf}).headers["location"].endswith("notice=test_needed")
    assert yaml.safe_load((store.candidates_dir / "doe-jane.yaml").read_text(encoding="utf-8"))["auto_apply"] is False


def test_gmail_password_must_look_like_an_app_password(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf)
    response = member.post("/candidates/doe-jane/password", data={"password": "myusualgooglepassword23", "csrf": csrf})
    assert response.headers["location"].endswith("notice=password_not_app")
    assert MailSecrets(store).info("doe-jane") is None
    response = member.post("/candidates/doe-jane/password", data={"password": "abcd efgh ijkl mnop", "csrf": csrf})
    assert response.headers["location"].endswith("notice=password_saved")


def test_admin_deletes_everything_of_a_candidate(setup):
    app, users, store = setup
    admin, csrf = login(app, users, "admin@example.org", role="admin")
    create(admin, csrf)
    admin.post("/candidates/doe-jane/password", data={"password": "abcdefghijklmnop", "csrf": csrf})
    store.update_status("doe-jane", "r1", state="sent")
    history = store.history()
    history.record("doe-jane", "r1", "Klinik", 70)
    history.save()
    assert admin.post("/candidates/doe-jane/delete", data={"confirm": "wrong", "csrf": csrf}).headers["location"].endswith("notice=delete_confirm")
    assert admin.post("/candidates/doe-jane/delete", data={"confirm": "doe-jane", "csrf": csrf}).headers["location"] == "/"
    assert not (store.candidates_dir / "doe-jane.yaml").exists() and not (store.root / "documents" / "doe-jane").exists()
    assert not (store.letters_dir / "doe-jane").exists() and store.statuses("doe-jane") == {}
    assert not store.history().seen("doe-jane", "r1") and MailSecrets(store).info("doe-jane") is None
    assert Access(store.connection).ownership("doe-jane") is None


def test_import_mail_passwords_from_env(setup, tmp_path, monkeypatch, capsys):
    app, users, store = setup
    (store.candidates_dir).mkdir(exist_ok=True)
    profiles.save_profile(store, "doe-jane", {"name": "Jane Doe", "domain": "nursing"})
    (tmp_path / ".env").write_text("MAIL_PASSWORD_DOE_JANE=abcdefghijklmnop\n", encoding="utf-8")
    from argparse import Namespace

    from ausbildung_bot.__main__ import run_import_mail_passwords
    monkeypatch.setattr("ausbildung_bot.worker.run_log.LOG_FILE", tmp_path / "auto.log")
    assert run_import_mail_passwords(Namespace()) == 0
    assert MailSecrets(store).password("doe-jane") == "abcdefghijklmnop"


def test_sending_the_creation_form_twice_opens_the_existing_profile(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    assert create(member, csrf).headers["location"] == "/candidates/doe-jane"
    again = create(member, csrf)
    assert again.status_code == 303 and again.headers["location"] == "/candidates/doe-jane?notice=already_created"
    stranger, other_csrf = login(app, users, "stranger@example.org")
    assert "already exists" in create(stranger, other_csrf).text


def test_start_date_in_the_past_is_refused(setup):
    from datetime import date
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    assert "must be in the future" in create(member, csrf, earliest_start=date.today().isoformat()).text


def test_shared_mailbox_is_shown(setup):
    app, users, store = setup
    member, csrf = login(app, users, "member@example.org")
    create(member, csrf, mailbox_address="team@gmail.com")
    create(member, csrf, first_name="Nora", last_name="Neu", mailbox_address="Team@gmail.com")
    page = member.get("/candidates/doe-jane").text
    assert "Shared mailbox" in page and "Nora Neu" in page
