"""Each test gets a fresh SQLite database and app."""
from __future__ import annotations

import re
from datetime import date

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("DEMO_ENABLED", "false")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    for k in ("PAYSTACK_SECRET_KEY", "PAYSTACK_PLAN_STARTER", "PAYSTACK_PLAN_PROFESSIONAL",
              "PAYSTACK_PLAN_BUSINESS", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    from quotechaser import config, db
    from quotechaser.security import login_limiter, reset_limiter
    config.get_settings.cache_clear()
    db.reset_engine()
    login_limiter.hits.clear()
    reset_limiter.hits.clear()
    yield monkeypatch
    db.reset_engine()
    config.get_settings.cache_clear()


@pytest.fixture()
def client(app_env):
    from quotechaser.app import create_app
    with TestClient(create_app(), follow_redirects=False) as c:
        yield c


def csrf(client: TestClient, path: str = "/login") -> str:
    html = client.get(path).text
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


def register(client: TestClient, email="owner@example.com", business="Acme Plumbing", name="Ann Owner",
             password="s3cure-pass") -> None:
    r = client.post("/register", data={"csrf_token": csrf(client, "/register"), "business_name": business,
                                       "name": name, "email": email, "password": password})
    assert r.status_code == 303, r.text[:500]


def new_quote(client: TestClient, **overrides) -> int:
    data = {"csrf_token": csrf(client, "/dashboard"), "customer_id": "", "c_name": "Thabo Nkosi",
            "c_phone": "082 123 4567", "c_email": "", "c_company": "", "title": "Geyser replacement",
            "description": "150L", "amount": "8 450.00", "status": "sent",
            "created_on": date.today().isoformat(), "expires_on": ""}
    data.update(overrides)
    r = client.post("/quotes/new", data=data)
    assert r.status_code == 303, r.text[:800]
    return int(r.headers["location"].rsplit("/", 1)[1])


def session():
    from quotechaser.db import session_scope
    return session_scope()


# Page text with HTML entities decoded, so assertions can use normal apostrophes.
import html as _html  # noqa: E402
from httpx import Response as _Response  # noqa: E402

_Response.page = property(lambda r: _html.unescape(r.text))
