"""Form checks for quotes and customers. Each returns (clean data, errors by field)."""
from __future__ import annotations

import re
from datetime import date, timedelta

from sqlmodel import Session, select

from .models import QUOTE_STATUSES, Business, Customer
from .money import parse_money
from .whatsapp import normalize_phone

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _s(form, key: str, limit: int = 500) -> str:
    return str(form.get(key, "") or "").strip()[:limit]


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def check_customer(form, b: Business, prefix: str = "") -> tuple[dict, dict]:
    d = {k: _s(form, prefix + k, 2000 if k == "notes" else 200)
         for k in ("name", "phone", "email", "company", "notes")}
    d["email"] = d["email"].lower()
    e = {}
    if not 2 <= len(d["name"]) <= 120:
        e[prefix + "name"] = "Enter the customer's name."
    if d["phone"] and not normalize_phone(d["phone"], b.country_code):
        e[prefix + "phone"] = "Enter a phone number like 082 123 4567 or +27 82 123 4567."
    if d["email"] and not EMAIL_RE.match(d["email"]):
        e[prefix + "email"] = "Enter a valid email address."
    if not d["phone"] and not d["email"] and not e:
        e[prefix + "phone"] = "Add a phone number or an email so you can follow up."
    if len(d["company"]) > 120:
        e[prefix + "company"] = "Keep the company name under 120 characters."
    return d, e


def find_existing_customer(s: Session, b: Business, phone: str, email: str) -> Customer | None:
    """Reuse a customer already on file with the same phone number or email."""
    rows = s.exec(select(Customer).where(Customer.business_id == b.id)).all()
    want = normalize_phone(phone, b.country_code) if phone else None
    for c in rows:
        if email and c.email and c.email.lower() == email.lower():
            return c
        if want and c.phone and normalize_phone(c.phone, b.country_code) == want:
            return c
    return None


def check_quote(form, today: date) -> tuple[dict, dict]:
    d = {"title": _s(form, "title", 150), "description": _s(form, "description", 5000),
         "status": _s(form, "status", 20) or "draft"}
    e = {}
    if not 2 <= len(d["title"]) <= 150:
        e["title"] = "Give the quote a short title, like 'Geyser replacement'."
    cents, err = parse_money(_s(form, "amount", 30))
    d["amount_raw"] = _s(form, "amount", 30)
    if err:
        e["amount"] = err
    d["amount_cents"] = cents
    if d["status"] not in QUOTE_STATUSES:
        e["status"] = "Choose a status."
    created = _date(_s(form, "created_on", 10))
    if not created:
        e["created_on"] = "Enter the date the quote was made."
    elif created > today:
        e["created_on"] = "The quote date can't be in the future."
    elif created < today - timedelta(days=3 * 365):
        e["created_on"] = "That date is more than three years ago."
    d["created_on"] = created
    exp_raw = _s(form, "expires_on", 10)
    expires = _date(exp_raw) if exp_raw else None
    if exp_raw and not expires:
        e["expires_on"] = "Enter a valid date."
    elif expires and created and expires < created:
        e["expires_on"] = "The expiry date must be on or after the quote date."
    d["expires_on"] = expires
    return d, e
