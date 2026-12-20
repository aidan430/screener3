"""One business must never see or change another business's data."""
from fastapi.testclient import TestClient

from .conftest import csrf, new_quote, register


def test_businesses_cannot_reach_each_others_rows(client, app_env):
    from quotechaser.app import create_app
    register(client, email="a@example.com", business="A Plumbing")
    qid = new_quote(client, c_name="Alice Customer", title="Secret job for A")
    page = client.get(f"/quotes/{qid}").text
    cid = int(page.split('href="/customers/')[1].split('"')[0])

    with TestClient(create_app(), follow_redirects=False) as b:
        register(b, email="b@example.com", business="B Electrical")
        for path in (f"/quotes/{qid}", f"/quotes/{qid}/edit", f"/customers/{cid}", f"/customers/{cid}/edit"):
            r = b.get(path)
            assert r.status_code == 404, path
            assert "Secret job" not in r.text and "Alice Customer" not in r.text
        token = csrf(b, "/dashboard")
        for path in (f"/quotes/{qid}/delete", f"/quotes/{qid}/status", f"/customers/{cid}/delete"):
            assert b.post(path, data={"csrf_token": token, "status": "rejected"}).status_code == 404, path
        assert "Secret job" not in b.get("/quotes").text
        assert "Alice Customer" not in b.get("/customers").text
        assert "Secret job" not in b.get("/quotes?q=Secret").text
        assert "Secret job" not in b.get("/dashboard").text

    assert "Secret job for A" in client.get(f"/quotes/{qid}").text


def test_pages_need_login(client):
    for path in ("/dashboard", "/quotes", "/quotes/new", "/customers", "/followups", "/reports", "/settings", "/billing"):
        r = client.get(path)
        assert r.status_code == 303 and r.headers["location"].startswith("/login"), path


def test_logo_upload_checks_the_bytes_and_stays_private(client, app_env):
    from quotechaser.app import create_app
    register(client, email="a@example.com", business="A Plumbing")
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
    form = {"csrf_token": csrf(client, "/settings"), "name": "A Plumbing", "country_code": "27",
            "timezone": "Africa/Johannesburg"}
    wav = b"RIFF\x24\0\0\0WAVEfmt " + b"\0" * 32
    r = client.post("/settings/business", data=form, files={"logo": ("logo.webp", wav, "image/webp")})
    assert r.status_code == 422 and "Upload a PNG, JPG or WebP image." in r.page
    r = client.post("/settings/business", data=form, files={"logo": ("logo.png", png, "image/png")})
    assert r.status_code == 303
    got = client.get("/settings/logo")
    assert got.status_code == 200 and got.content == png and got.headers["content-type"] == "image/png"

    with TestClient(create_app(), follow_redirects=False) as b:
        register(b, email="b@example.com", business="B Electrical")
        assert b.get("/settings/logo").status_code == 404
