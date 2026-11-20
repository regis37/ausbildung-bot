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
    assert "Waiting for approval" in client.get("/pending").text
    user = users.by_email("new@example.org")
    assert user.status == "pending" and user.role == "member"
    assert "already exists" in client.post("/signup", data={"email": "new@example.org", "name": "X", "password": PASSWORD}).text


def test_wrong_password_and_disabled_account(app, users):
    client = client_for(app, users, "jane@example.org", status="active")
    assert client.post("/login", data={"email": "jane@example.org", "password": "wrong"}).status_code == 200
    user = users.by_email("jane@example.org")
    users.set_status(user.id, "disabled")
    assert client.get("/").headers["location"] == "/login"
    assert "wrong password" in client.post("/login", data={"email": "jane@example.org", "password": PASSWORD}).text


def test_login_is_rate_limited(app, users):
    client = TestClient(app, follow_redirects=False)
    for _ in range(login_limiter.limit):
        client.post("/login", data={"email": "x@example.org", "password": "wrong"})
    assert "too many attempts" in client.post("/login", data={"email": "x@example.org", "password": "wrong"}).text


def test_member_sees_only_own_candidates(app, users, temporary_storage):
    admin = client_for(app, users, "admin@example.org", role="admin", status="active")
    member = client_for(app, users, "member@example.org", status="active")
    member_user = users.by_email("member@example.org")
    assert "No candidate is assigned" in member.get("/").text
    assert member.get("/candidates/doe-jane").status_code == 404
    assert member.get("/admin").status_code == 403

    admin_page = admin.get("/").text
    assert "Jane Doe" in admin_page and "Max Roe" in admin_page
    csrf = csrf_of(admin)
    response = admin.post("/candidates/doe-jane/owner", data={"owner_id": member_user.id, "csrf": csrf})
    assert response.status_code in (404, 405)
    assert admin.post("/admin/candidates/doe-jane/owner", data={"owner_id": member_user.id, "csrf": csrf}).status_code == 303
    page = member.get("/").text
    assert "Jane Doe" in page and "Max Roe" not in page and "Managed by member" in page and "created by admin" in page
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
    assert '<span class="badge">1</span>' in admin.get("/").text
    csrf = csrf_of(admin)
    assert admin.post(f"/admin/users/{new.id}/status", data={"status": "active", "csrf": csrf}).status_code == 303
    assert pending.get("/").status_code == 200
    assert "No candidate is assigned" in pending.get("/").text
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
    assert page.headers["cache-control"] == "no-store" and "Page loaded at" in page.text
    assert client.get("/login").headers["cache-control"] == "no-store"
