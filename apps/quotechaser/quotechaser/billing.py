"""Paystack subscriptions.

Flow: the owner picks a plan -> we ask Paystack for a checkout link (with the plan code) -> they pay on
Paystack -> Paystack sends us signed webhooks (charge.success, subscription.create, ...) and redirects
back to /billing/callback, where we verify the transaction with Paystack's API.
A plan is only ever activated by a verified webhook or a verified transaction. Nothing is simulated.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlmodel import Session, select

from .config import get_settings
from .models import Business, PaymentEvent, User, utcnow
from .plans import PLANS

API = "https://api.paystack.co"
log = logging.getLogger("quotechaser.billing")


class PaystackError(Exception):
    pass


class NotConfigured(PaystackError):
    pass


def _client() -> httpx.Client:
    st = get_settings()
    if not st.paystack_secret:
        raise NotConfigured("Paystack isn't configured: set PAYSTACK_SECRET_KEY.")
    return httpx.Client(base_url=API, timeout=20,
                        headers={"Authorization": f"Bearer {st.paystack_secret}", "Content-Type": "application/json"})


def _call(method: str, path: str, **kwargs) -> dict:
    with _client() as c:
        try:
            r = c.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise PaystackError(f"Couldn't reach Paystack: {exc}") from exc
    try:
        body = r.json()
    except ValueError:
        raise PaystackError(f"Paystack replied {r.status_code} with no JSON")
    if r.status_code >= 400 or not body.get("status"):
        raise PaystackError(body.get("message") or f"Paystack error {r.status_code}")
    return body.get("data") or {}


def plan_key_for_code(code: str | None) -> str | None:
    for key, c in get_settings().paystack_plans.items():
        if c and c == code:
            return key
    return None


def start_checkout(b: Business, user: User, plan_key: str) -> str:
    st = get_settings()
    code = st.paystack_plans.get(plan_key)
    if not st.paystack_secret or not code:
        raise NotConfigured(f"The {plan_key} plan has no Paystack plan code yet.")
    data = _call("POST", "/transaction/initialize", json={
        "email": user.email, "amount": PLANS[plan_key].price_cents, "plan": code, "currency": "ZAR",
        "callback_url": f"{st.base_url}/billing/callback",
        "metadata": {"business_id": b.id, "plan": plan_key, "user_id": user.id},
    })
    url = data.get("authorization_url")
    if not url:
        raise PaystackError("Paystack didn't return a checkout link")
    return url


def verify_transaction(reference: str) -> dict:
    return _call("GET", f"/transaction/verify/{reference}")


def disable_subscription(b: Business) -> None:
    if not b.paystack_subscription_code or not b.paystack_email_token:
        raise PaystackError("No Paystack subscription is on file for this account.")
    _call("POST", "/subscription/disable", json={"code": b.paystack_subscription_code,
                                                 "token": b.paystack_email_token})


def manage_link(b: Business) -> str:
    if not b.paystack_subscription_code:
        raise PaystackError("No Paystack subscription is on file for this account.")
    return _call("GET", f"/subscription/{b.paystack_subscription_code}/manage/link").get("link", "")


def signature_ok(body: bytes, signature: str) -> bool:
    secret = get_settings().paystack_secret
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _find_business(s: Session, data: dict) -> Business | None:
    meta = data.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    if str(meta.get("business_id", "")).isdigit():
        return s.get(Business, int(meta["business_id"]))
    cust = data.get("customer") or {}
    if cust.get("customer_code"):
        b = s.exec(select(Business).where(Business.paystack_customer_code == cust["customer_code"])).first()
        if b:
            return b
    if cust.get("email"):
        u = s.exec(select(User).where(User.email == cust["email"].lower(), User.role == "owner")).first()
        return s.get(Business, u.business_id) if u else None
    return None


def apply_event(s: Session, event: str, data: dict) -> str:
    """Update a business from one verified Paystack event. Returns what happened (for logs)."""
    b = _find_business(s, data)
    ref = str(data.get("reference") or data.get("subscription_code") or data.get("invoice_code") or data.get("id") or "")
    if ref and s.exec(select(PaymentEvent).where(PaymentEvent.event == event, PaymentEvent.reference == ref)).first():
        return "duplicate"
    s.add(PaymentEvent(business_id=b.id if b else None, event=event, reference=ref, payload=json.dumps(data)[:20000]))
    if not b:
        s.commit()
        return "no matching business"
    plan = data.get("plan") or {}
    key = plan_key_for_code(plan.get("plan_code")) if isinstance(plan, dict) else None
    cust = data.get("customer") or {}
    if cust.get("customer_code"):
        b.paystack_customer_code = cust["customer_code"]
    if event == "charge.success" and data.get("status", "success") == "success":
        if key:
            b.plan = key
        b.sub_status = "active"
        b.current_period_end = max(b.current_period_end or utcnow(), utcnow()) + timedelta(days=31)
    elif event == "subscription.create":
        old = b.paystack_subscription_code
        b.paystack_subscription_code = data.get("subscription_code", "")
        b.paystack_email_token = data.get("email_token", "")
        if key:
            b.plan = key
        b.sub_status = "active"
        b.current_period_end = _when(data.get("next_payment_date")) or b.current_period_end
        if old and old != b.paystack_subscription_code:
            _retire_old(old, data)
    elif event == "subscription.not_renew":
        b.sub_status = "non_renewing"
    elif event == "subscription.disable":
        if data.get("subscription_code") in ("", None, b.paystack_subscription_code):
            b.sub_status = "cancelled"
    elif event == "invoice.payment_failed":
        b.sub_status = "past_due"
    elif event == "invoice.update" and (data.get("paid") or data.get("status") == "success"):
        b.sub_status = "active"
        b.current_period_end = _when((data.get("subscription") or {}).get("next_payment_date")) or b.current_period_end
    else:
        s.commit()
        return "ignored"
    s.add(b)
    s.commit()
    return f"business {b.id} now {b.plan}/{b.sub_status}"


def _retire_old(old_code: str, data: dict) -> None:
    """After a plan change, stop the previous subscription so the customer isn't billed twice."""
    try:
        sub = _call("GET", f"/subscription/{old_code}")
        _call("POST", "/subscription/disable", json={"code": old_code, "token": sub.get("email_token", "")})
    except PaystackError as exc:
        log.error("Could not disable old subscription %s after plan change: %s", old_code, exc)
