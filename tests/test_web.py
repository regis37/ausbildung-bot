import pytest
from fastapi.testclient import TestClient

from ausbildung_bot import storage
from ausbildung_bot.services.access import Access
from ausbildung_bot.services.users import Users, hash_password, validate_signup, verify_password
from ausbildung_bot.web import create_app
from ausbildung_bot.web.routes import login_limiter, signup_limiter

PASSWORD = "correct-horse-battery"


@pytest.fixture
def app(temporary_storage, tmp_path):
    if not isinstance(temporary_storage, storage.SqliteStorage):
        pytest.skip("the web app needs SQLite")
    (tmp_path / "candidates").mkdir()
    for candidate_id, name in (("doe-jane", "Jane Doe"), ("roe-max", "Max Roe")):
        (tmp_path / "candidates" / f"{candidate_id}.yaml").write_text(f"name: {name}\ndomain: nursing\nauto_apply: true\n", encoding="utf-8")
    temporary_storage.application_folder("doe-jane", "r1").mkdir(parents=True)
    (temporary_storage.application_folder("doe-jane", "r1") / "offer.md").write_text("# Pflege\n\n- Employer: Klinik\n", encoding="utf-8")
    temporary_storage.update_status("doe-jane", "r1", state="sent", sent_at="2026-11-10T08:00:00", recipient="a@klinik.de", reply_at="2026-11-12T09:00")
    login_limiter.hits.clear()
    signup_limiter.hits.clear()
    return create_app()


@pytest.fixture
def users(temporary_storage):
    return Users(temporary_storage.connection)


def client_for(app, users, email=None, **fields) -> TestClient:
    client = TestClient(app, follow_redirects=False)
    if email:
        users.create(email, fields.pop("name", email.split("@")[0]), PASSWORD, **fields)
        response = client.post("/login", data={"email": email, "password": PASSWORD})
        assert response.status_code == 303
    return client


def csrf_of(client: TestClient) -> str:
    html = client.get("/").text
    return html.split('name="csrf" value="')[1].split('"')[0]


def test_passwords_are_hashed_with_a_salt():
    first, second = hash_password("secret-password"), hash_password("secret-password")
    assert first != second and first.startswith("scrypt$")
    assert verify_password("secret-password", first) and not verify_password("wrong", first)
    assert not verify_password("secret-password", "garbage")


def test_signup_validation():
    assert validate_signup("jane@example.org", "Jane", PASSWORD) == []
    errors = validate_signup("nope", " ", "short")
    assert len(errors) == 3


def test_anonymous_is_redirected_to_login(app, users):
    client = TestClient(app, follow_redirects=False)
    assert client.get("/").status_code == 303 and client.get("/").headers["location"] == "/login"
    assert client.get("/admin").status_code == 303
    assert client.get("/candidates/doe-jane").status_code == 303


def test_signup_waits_for_approval(app, users):
    client = TestClient(app, follow_redirects=False)
    response = client.post("/signup", data={"email": "New@Example.org", "name": "New", "password": PASSWORD})
    assert response.status_code == 303 and response.headers["location"] == "/pending"
    assert client.get("/").headers["location"] == "/pending"
    assert "En attente de validation" in client.get("/pending").text
    user = users.by_email("new@example.org")
    assert user.status == "pending" and user.role == "member"
    assert "existe déjà" in client.post("/signup", data={"email": "new@example.org", "name": "X", "password": PASSWORD}).text


def test_wrong_password_and_disabled_account(app, users):
    client = client_for(app, users, "jane@example.org", status="active")
    assert client.post("/login", data={"email": "jane@example.org", "password": "wrong"}).status_code == 200
    user = users.by_email("jane@example.org")
    users.set_status(user.id, "disabled")
    assert client.get("/").headers["location"] == "/login"
    assert "mot de passe incorrect" in client.post("/login", data={"email": "jane@example.org", "password": PASSWORD}).text


def test_login_is_rate_limited(app, users):
    client = TestClient(app, follow_redirects=False)
    for _ in range(login_limiter.limit):
        client.post("/login", data={"email": "x@example.org", "password": "wrong"})
    assert "trop de tentatives" in client.post("/login", data={"email": "x@example.org", "password": "wrong"}).text


def test_member_sees_only_own_candidates(app, users, temporary_storage):
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    member = client_for(app, users, "member@example.org", status="active")
    member_user = users.by_email("member@example.org")
    assert "Aucune candidate ne t" in member.get("/").text
    assert member.get("/candidates/doe-jane").status_code == 404
    assert member.get("/admin").status_code == 403

    admin_page = admin.get("/").text
    assert "Jane Doe" in admin_page and "Max Roe" in admin_page
    csrf = csrf_of(admin)
    response = admin.post("/candidates/doe-jane/owner", data={"owner_id": member_user.id, "csrf": csrf})
    assert response.status_code in (404, 405)
    assert admin.post("/admin/candidates/doe-jane/owner", data={"owner_id": member_user.id, "csrf": csrf}).status_code == 303
    page = member.get("/").text
    assert "Jane Doe" in page and "Max Roe" not in page and "Gérée par member" in page and "créée par admin" in page
    detail = member.get("/candidates/doe-jane").text
    assert "Klinik" in detail and "12.11.2026 09:00" in detail
    assert member.get("/candidates/roe-max").status_code == 404

    ownership = Access(temporary_storage.connection).ownership("doe-jane")
    admin_user = users.by_email("admin@example.org")
    assert ownership.created_by == admin_user.id
    admin.post("/admin/candidates/doe-jane/owner", data={"owner_id": admin_user.id, "csrf": csrf})
    assert Access(temporary_storage.connection).ownership("doe-jane").created_by == admin_user.id


def test_see_all_grant_and_approval(app, users):
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    pending = TestClient(app, follow_redirects=False)
    pending.post("/signup", data={"email": "new@example.org", "name": "New", "password": PASSWORD})
    new = users.by_email("new@example.org")
    assert '<span class="badge count">1</span>' in admin.get("/").text
    csrf = csrf_of(admin)
    assert admin.post(f"/admin/users/{new.id}/status", data={"status": "active", "csrf": csrf}).status_code == 303
    assert pending.get("/").status_code == 200
    assert "Aucune candidate ne t" in pending.get("/").text
    admin.post(f"/admin/users/{new.id}/see-all", data={"see_all": "1", "csrf": csrf})
    assert "Max Roe" in pending.get("/").text and pending.get("/candidates/roe-max").status_code == 200
    admin.post(f"/admin/users/{new.id}/status", data={"status": "disabled", "csrf": csrf})
    assert pending.get("/").status_code == 303


def test_admin_actions_need_a_csrf_token_and_cannot_lock_the_admin_out(app, users):
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    me = users.by_email("admin@example.org")
    assert admin.post(f"/admin/users/{me.id}/see-all", data={"see_all": "1", "csrf": "forged"}).status_code == 403
    assert admin.post(f"/admin/users/{me.id}/status", data={"status": "disabled", "csrf": csrf_of(admin)}).status_code == 400
    assert admin.post("/logout", data={"csrf": "forged"}).status_code == 403
    assert admin.post("/logout", data={"csrf": csrf_of(admin)}).status_code == 303
    assert admin.get("/").status_code == 303


def test_pages_never_leak_password_hashes(app, users):
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    assert "scrypt$" not in admin.get("/admin").text


def test_pages_are_never_cached(app, users):
    client = client_for(app, users, "admin@example.org", role="admin", status="active")
    page = client.get("/")
    assert page.headers["cache-control"] == "no-store" and "Page chargée le" in page.text
    assert client.get("/login").headers["cache-control"] == "no-store"


def test_activity_feed_reads_the_log_for_visible_candidates_only(temporary_storage):
    from ausbildung_bot.web.views import activity
    log = temporary_storage.data_dir / "auto.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n".join([
        "2026-11-20 08:40:32 auto: searching new offers for a, b",
        "2026-11-20 08:42:07 auto: maria | Klinik Nord | 10000-1-S: sent to jobs@nord.de",
        "2026-11-20 08:43:07 auto: other | Secret GmbH | 10000-2-S: sent to x@secret.de",
        "2026-11-20 09:00:00 replies: maria: rejection from hr@sued.de (Absage)",
        "2026-11-20 09:00:01 replies: maria: forwarded to boss@example.org",
        "2026-11-20 09:10:00 auto: maria | priority | Haus Sonne: sent to info@sonne.de",
        "2026-11-20 09:20:00 auto: run started (pid 1)",
    ]) + "\n", encoding="utf-8")
    items = activity(temporary_storage, {"maria": "Maria Test"}, {"maria"})
    assert [(i["label"], i["what"]) for i in items] == [
        ("Prioritaire envoyée", "Haus Sonne"), ("Refus", "hr@sued.de"), ("Envoyée", "Klinik Nord"), ("Recherche", ""),
    ]
    assert all(i["who"] in ("Maria Test", "") for i in items)


def test_todos_list_drafts_portals_replies_and_blockers():
    from types import SimpleNamespace
    from ausbildung_bot.web.views import todos
    maria = SimpleNamespace(id="maria", name="Maria Test", status="active")
    nora = SimpleNamespace(id="nora", name="Nora Neu", status="active")
    summaries = [
        {"candidate": maria, "drafts": 3, "manual": 1, "to_handle": 2},
        {"candidate": nora, "drafts": 0, "manual": 0, "to_handle": 0},
    ]
    items = todos(summaries, {"maria": [], "nora": ["boîte mail"]})
    assert [i.tone for i in items] == ["review", "action", "action", "bad"]
    assert items[0].label == "3 brouillon(s)" and items[0].href == "/candidates/maria?tab=priority"
    assert "boîte mail" in items[-1].text


def test_browser_tab_icon_is_public_and_cached(app):
    client = TestClient(app, follow_redirects=False)
    for path, kind in (("/favicon.ico", "image/x-icon"), ("/favicon.svg", "image/svg+xml"), ("/apple-touch-icon.png", "image/png")):
        response = client.get(path)
        assert response.status_code == 200 and response.headers["content-type"].startswith(kind)
        assert response.headers["cache-control"] == "public, max-age=604800"
    page = client.get("/login").text
    assert 'rel="icon" href="/favicon.svg"' in page and 'rel="apple-touch-icon"' in page


def test_cards_of_a_shared_mailbox_show_its_daily_total(app, users, temporary_storage, tmp_path):
    from datetime import date
    for candidate_id, name in (("doe-jane", "Jane Doe"), ("roe-max", "Max Roe")):
        (tmp_path / "candidates" / f"{candidate_id}.yaml").write_text(
            f"name: {name}\ndomain: nursing\nauto_apply: true\nmailbox:\n  provider: gmail\n  address: team@gmail.com\n", encoding="utf-8")
    temporary_storage.update_status("roe-max", "r9", state="sent", sent_at=f"{date.today().isoformat()}T08:00:00", recipient="b@klinik.de")
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    page = admin.get("/").text
    assert "Boîte commune aujourd&#39;hui" in page or "Boîte commune aujourd'hui" in page
    from ausbildung_bot.web import views
    assert f"1 / {views.mailbox_limit()}" in page and "boîte partagée avec Max" in page and "boîte partagée avec Jane" in page
