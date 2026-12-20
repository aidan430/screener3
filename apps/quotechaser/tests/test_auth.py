from sqlmodel import select

from .conftest import csrf, register, session


def test_register_login_logout(client):
    register(client)
    assert client.get("/dashboard").status_code == 200
    client.post("/logout", data={"csrf_token": csrf(client, "/dashboard")})
    assert client.get("/dashboard").headers["location"].startswith("/login")
    bad = client.post("/login", data={"csrf_token": csrf(client), "email": "owner@example.com", "password": "nope-nope"})
    assert bad.status_code == 401 and "don't match" in bad.page
    ok = client.post("/login", data={"csrf_token": csrf(client), "email": "OWNER@example.com", "password": "s3cure-pass"})
    assert ok.status_code == 303 and ok.headers["location"] == "/dashboard"


def test_register_validation_and_duplicates(client):
    r = client.post("/register", data={"csrf_token": csrf(client, "/register"), "business_name": "",
                                       "name": "", "email": "bad", "password": "short"})
    assert r.status_code == 422
    assert "Enter your business name" in r.text and "valid email" in r.text and "8 characters" in r.text
    register(client)
    client.cookies.clear()
    r = client.post("/register", data={"csrf_token": csrf(client, "/register"), "business_name": "Other",
                                       "name": "B", "email": "owner@example.com", "password": "s3cure-pass"})
    assert r.status_code == 422 and "already exists" in r.text


def test_csrf_required(client):
    register(client)
    r = client.post("/quotes/new", data={"title": "x"})
    assert r.status_code == 403


def test_open_redirect_blocked(client):
    register(client)
    client.post("/logout", data={"csrf_token": csrf(client, "/dashboard")})
    r = client.post("/login", data={"csrf_token": csrf(client), "email": "owner@example.com",
                                    "password": "s3cure-pass", "next": "https://evil.example/"})
    assert r.headers["location"] == "/dashboard"


def test_forgot_password_is_honest_without_email_and_reset_works(client, caplog):
    register(client)
    client.cookies.clear()
    r = client.post("/forgot", data={"csrf_token": csrf(client, "/forgot"), "email": "owner@example.com"})
    assert "no email was sent" in r.text
    line = next(rec.getMessage() for rec in caplog.records if rec.getMessage().startswith("Password reset link"))
    raw = line.rsplit("/reset/", 1)[1].split()[0]
    r = client.post(f"/reset/{raw}", data={"csrf_token": csrf(client, f"/reset/{raw}"),
                                           "password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert r.status_code == 303
    # the link works once only
    assert client.get(f"/reset/{raw}").status_code == 400
    client.cookies.clear()
    r = client.post("/login", data={"csrf_token": csrf(client), "email": "owner@example.com", "password": "brand-new-pass"})
    assert r.status_code == 303


def test_unknown_email_gets_same_answer(client):
    r = client.post("/forgot", data={"csrf_token": csrf(client, "/forgot"), "email": "nobody@example.com"})
    assert r.status_code == 200 and "no email was sent" in r.text


def test_login_rate_limit(client):
    register(client)
    client.cookies.clear()
    for _ in range(8):
        client.post("/login", data={"csrf_token": csrf(client), "email": "owner@example.com", "password": "wrong-pass"})
    r = client.post("/login", data={"csrf_token": csrf(client), "email": "owner@example.com", "password": "s3cure-pass"})
    assert r.status_code == 429


def test_password_change_signs_out_other_sessions(client, app_env):
    from fastapi.testclient import TestClient
    from quotechaser.app import create_app
    register(client)
    with TestClient(create_app(), follow_redirects=False) as other:
        other.post("/login", data={"csrf_token": csrf(other), "email": "owner@example.com", "password": "s3cure-pass"})
        assert other.get("/dashboard").status_code == 200
        r = client.post("/settings/password", data={"csrf_token": csrf(client, "/settings"), "old_password": "s3cure-pass",
                                                    "new_password": "another-pass", "confirm_password": "another-pass"})
        assert r.status_code == 303
        assert client.get("/dashboard").status_code == 200
        assert other.get("/dashboard").status_code == 303


def test_passwords_are_hashed(client):
    register(client)
    from quotechaser.models import User
    with session() as s:
        u = s.exec(select(User)).one()
        assert u.password_hash.startswith("scrypt$") and "s3cure-pass" not in u.password_hash
