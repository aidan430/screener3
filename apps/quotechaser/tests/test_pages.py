"""Every page renders, for a new account and for the demo."""
from .conftest import csrf, new_quote, register


def test_public_pages(client):
    for path in ("/", "/pricing", "/login", "/register", "/forgot", "/healthz"):
        assert client.get(path).status_code == 200, path
    r = client.get("/no-such-page")
    assert r.status_code == 404 and "couldn't find" in r.page
    assert "R149" in client.get("/pricing").text and "R299" in client.get("/pricing").text and "R499" in client.get("/pricing").text


def test_empty_account_pages(client):
    register(client)
    for path in ("/dashboard", "/quotes", "/quotes/new", "/customers", "/customers/new", "/followups",
                 "/followups?tab=done", "/reports", "/settings", "/settings?tab=account", "/settings?tab=followups",
                 "/settings?tab=team", "/billing"):
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    assert "Add your first quote" in client.get("/dashboard").text


def test_quote_crud_search_and_filter(client):
    register(client)
    qid = new_quote(client, title="Geyser replacement", c_name="Thabo Nkosi")
    new_quote(client, title="DB board upgrade", c_name="Karen Botha", c_phone="083 555 0000", status="draft")
    assert "DB board" not in client.get("/quotes?q=geyser").text
    assert "Geyser" in client.get("/quotes?q=thabo").text
    assert "Geyser" not in client.get("/quotes?status=draft").text
    token = csrf(client, "/dashboard")
    r = client.post(f"/quotes/{qid}/edit", data={"csrf_token": token, "customer_id": "", "c_name": "Thabo Nkosi",
                                                 "c_phone": "0821234567", "title": "Geyser replacement 200L",
                                                 "amount": "9999", "status": "viewed", "created_on": "2026-01-01",
                                                 "expires_on": "2025-01-01"})
    assert r.status_code == 422 and "on or after the quote date" in r.text
    assert client.post(f"/quotes/{qid}/delete", data={"csrf_token": token}).status_code == 303
    assert client.get(f"/quotes/{qid}").status_code == 404


def test_existing_customer_is_reused_and_cannot_be_deleted_with_quotes(client):
    register(client)
    new_quote(client, c_name="Thabo Nkosi", c_phone="082 123 4567")
    new_quote(client, c_name="T. Nkosi", c_phone="+27 82 123 4567", title="Second job")
    page = client.get("/customers").text
    assert page.count('data-href="/customers/') == 1
    cid = int(page.split('data-href="/customers/')[1].split('"')[0])
    r = client.post(f"/customers/{cid}/delete", data={"csrf_token": csrf(client, "/customers")})
    assert r.status_code == 303 and client.get(f"/customers/{cid}").status_code == 200


def test_demo_pages(client, app_env):
    app_env.setenv("DEMO_ENABLED", "true")
    from quotechaser import config
    config.get_settings.cache_clear()
    r = client.post("/demo", data={"csrf_token": csrf(client)})
    assert r.status_code == 303
    dash = client.get("/dashboard").text
    assert "Demo account" in dash and "sample data" in dash
    for path in ("/quotes", "/customers", "/followups", "/followups?tab=upcoming", "/reports", "/reports?months=6",
                 "/reports/quotes.csv", "/settings", "/billing", "/quotes/1", "/customers/1"):
        assert client.get(path).status_code == 200, path
    r = client.post("/settings/password", data={"csrf_token": csrf(client, "/settings"), "old_password": "demo-quotechaser",
                                                "new_password": "hijacked-pass", "confirm_password": "hijacked-pass"})
    assert "can't be changed" in client.get("/settings?tab=account").page
