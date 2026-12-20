import hashlib
import hmac
import json
from datetime import timedelta

from sqlmodel import select

from .conftest import csrf, new_quote, register, session


def _business():
    from quotechaser.models import Business
    with session() as s:
        return s.exec(select(Business)).first()


def _set(**fields):
    from quotechaser.models import Business
    with session() as s:
        b = s.exec(select(Business)).first()
        for k, v in fields.items():
            setattr(b, k, v)
        s.add(b)
        s.commit()


def test_trial_has_professional_features(client):
    register(client)
    b = _business()
    assert b.sub_status == "trialing" and b.trial_ends_at is not None
    assert client.get("/reports").status_code == 200
    assert "Free trial" in client.get("/dashboard").text


def test_trial_ended_is_read_only(client):
    register(client)
    qid = new_quote(client)
    from quotechaser.models import utcnow
    _set(trial_ends_at=utcnow() - timedelta(days=1))
    assert client.get(f"/quotes/{qid}").status_code == 200          # data still visible
    r = client.get("/quotes/new")
    assert r.status_code == 303 and r.headers["location"] == "/billing"
    r = client.post(f"/quotes/{qid}/status", data={"csrf_token": csrf(client, "/dashboard"), "status": "accepted"})
    assert r.headers["location"] == "/billing"
    assert "trial has ended" in client.get("/dashboard").text


def test_starter_limits(client):
    register(client)
    _set(plan="starter", sub_status="active")
    for i in range(20):
        new_quote(client, title=f"Job {i}", c_phone=f"082 000 {i:04d}")
    r = client.post("/quotes/new", data={"csrf_token": csrf(client, "/dashboard"), "c_name": "Late", "c_phone": "082 999 0000",
                                         "title": "One too many", "amount": "100", "status": "sent",
                                         "created_on": __import__("datetime").date.today().isoformat()})
    assert r.status_code == 422 and "used all the quotes" in r.text
    assert client.get("/reports").status_code == 403                 # reports are Professional
    page = client.get("/quotes").text
    qid = int(page.split('data-href="/quotes/')[1].split('"')[0])
    assert "wa.me" not in client.get(f"/quotes/{qid}").text          # WhatsApp links are Professional


def test_team_needs_business_plan_and_respects_seats(client):
    register(client)
    token = csrf(client, "/settings")
    r = client.post("/settings/team/invite", data={"csrf_token": token, "name": "Bo", "email": "bo@example.com"})
    assert r.status_code == 403
    _set(plan="business", sub_status="active")
    r = client.post("/settings/team/invite", data={"csrf_token": token, "name": "Bo", "email": "bo@example.com"})
    assert r.status_code == 303
    page = client.get("/settings?tab=team").text
    assert "/invite/" in page and "nothing was sent" in page


def test_subscribe_without_paystack_takes_no_payment(client):
    register(client)
    r = client.post("/billing/subscribe", data={"csrf_token": csrf(client, "/billing"), "plan": "professional"})
    assert r.headers["location"] == "/billing"
    page = client.get("/billing").page
    assert "Online payments aren't connected yet" in page and "no payment was taken" in page
    assert _business().sub_status == "trialing"


def _post_webhook(client, secret, event, data):
    body = json.dumps({"event": event, "data": data}).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return client.post("/api/paystack", content=body, headers={"x-paystack-signature": sig, "content-type": "application/json"})


def test_webhook_activates_plan_only_when_signed(client, app_env):
    app_env.setenv("PAYSTACK_SECRET_KEY", "sk_test_x")
    app_env.setenv("PAYSTACK_PLAN_STARTER", "PLN_s")
    app_env.setenv("PAYSTACK_PLAN_PROFESSIONAL", "PLN_p")
    app_env.setenv("PAYSTACK_PLAN_BUSINESS", "PLN_b")
    from quotechaser import config
    config.get_settings.cache_clear()
    register(client)
    bid = _business().id
    data = {"reference": "ref1", "status": "success", "amount": 29900, "channel": "card",
            "metadata": {"business_id": bid}, "plan": {"plan_code": "PLN_p"},
            "customer": {"customer_code": "CUS_1", "email": "owner@example.com"}}
    bad = client.post("/api/paystack", content=json.dumps({"event": "charge.success", "data": data}),
                      headers={"x-paystack-signature": "forged"})
    assert bad.status_code == 401 and _business().sub_status == "trialing"
    assert _post_webhook(client, "sk_test_x", "charge.success", data).json()["result"].endswith("professional/active")
    assert _post_webhook(client, "sk_test_x", "charge.success", data).json()["result"] == "duplicate"
    sub = {"subscription_code": "SUB_1", "email_token": "tok", "plan": {"plan_code": "PLN_p"},
           "customer": {"customer_code": "CUS_1"}, "next_payment_date": "2027-01-20T00:00:00.000Z"}
    _post_webhook(client, "sk_test_x", "subscription.create", sub)
    b = _business()
    assert (b.paystack_subscription_code, b.paystack_email_token, b.plan) == ("SUB_1", "tok", "professional")
    _post_webhook(client, "sk_test_x", "invoice.payment_failed", {"invoice_code": "INV_1", "customer": {"customer_code": "CUS_1"}})
    assert _business().sub_status == "past_due"
    _post_webhook(client, "sk_test_x", "subscription.disable", {"subscription_code": "SUB_1", "customer": {"customer_code": "CUS_1"}})
    assert _business().sub_status == "cancelled"
    assert "R299.00" in client.get("/billing").text                    # payment history shows the real charge
