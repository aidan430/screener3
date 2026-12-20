"""The demo business: realistic sample data, kept apart from real accounts.

It lives in its own business (is_demo=True), every page shows a "Demo account" banner, phone numbers
are placeholders (+27 00 ...) that WhatsApp can't reach, and emails use example.com. Dates are relative
to today, so the data is rebuilt once a day to keep follow-ups looking current.
"""
from __future__ import annotations

import random
from datetime import timedelta

from sqlmodel import Session, delete, select

from . import followups
from .config import get_settings
from .db import session_scope
from .models import Business, Customer, FollowUp, Quote, Token, User, utcnow
from .security import hash_password

CUSTOMERS = [
    ("Thabo Nkosi", "", "Prefers WhatsApp. Two dogs, call before arriving."),
    ("Lerato Mokoena", "Mokoena Guesthouse", "Six-room guesthouse in Melville. Pays on time."),
    ("Pieter van der Merwe", "", "Gate code given on the day."),
    ("Ayesha Patel", "Patel Dental Studio", "Practice closed Wednesdays."),
    ("Sipho Dlamini", "Dlamini Property Group", "Manages 12 rental units in Randburg."),
    ("Karen Botha", "", ""),
    ("Nomvula Khumalo", "Khumalo Bakery", "Early mornings only, ovens on from 4am."),
    ("David Smith", "Smith & Co Accountants", "Office park, sign in at security."),
    ("Zanele Mthembu", "", "Referred by Lerato Mokoena."),
    ("Johan Pretorius", "Pretorius Panelbeaters", "Workshop has a 3-phase supply."),
    ("Fatima Adams", "", ""),
    ("Bongani Zulu", "Zulu Logistics", "Warehouse in Germiston."),
    ("Michelle Naidoo", "", "New build, contractor on site until March."),
    ("Kagiso Molefe", "", ""),
]
JOBS = [
    ("Geyser replacement, 150L", "Remove old geyser, supply and fit 150L Kwikot geyser, drip tray, vacuum breakers and pressure valve. COC included.", 9800, 13500),
    ("Burst pipe repair", "Locate and repair burst copper pipe in ceiling, replace damaged section and pressure test.", 1450, 3200),
    ("DB board upgrade", "Replace old distribution board with new 24-way board, earth leakage and surge protection.", 7800, 12900),
    ("Electrical COC certificate", "Full inspection and Certificate of Compliance for property transfer.", 1650, 2800),
    ("Solar inverter installation, 5kW", "Supply and install 5kW hybrid inverter with 5kWh lithium battery, changeover and commissioning.", 48000, 68000),
    ("Bathroom renovation plumbing", "Re-route waste and supply lines, fit new shower mixer, basin and toilet.", 14500, 26000),
    ("Blocked drain clearing", "High-pressure jet the main drain line and camera inspection.", 950, 2400),
    ("Kitchen rewiring", "Rewire kitchen circuits, add 6 double plugs and a dedicated stove circuit.", 6500, 11800),
    ("Leak detection", "Non-invasive leak detection on the water supply line, written report.", 1800, 3500),
    ("LED lighting upgrade", "Replace 24 downlights with LED fittings and add dimmer switches.", 4200, 7900),
    ("Borehole pump repair", "Pull pump, replace motor and control box, re-commission.", 8500, 16500),
    ("Office plumbing maintenance contract", "Monthly maintenance visit for restrooms and kitchenette, call-outs included.", 3500, 5500),
    ("Emergency call-out: no hot water", "After-hours call-out, replace element and thermostat.", 1250, 2100),
    ("Pool pump and electrics", "Install new pool pump, timer and dedicated circuit with earth leakage.", 5200, 8800),
]


def _rand_amount(rng: random.Random, lo: int, hi: int) -> int:
    return int(round(rng.uniform(lo, hi) / 50.0) * 50) * 100


def _wipe(s: Session, b: Business) -> None:
    for model in (FollowUp, Quote, Customer):
        s.exec(delete(model).where(model.business_id == b.id))
    users = s.exec(select(User).where(User.business_id == b.id)).all()
    for u in users:
        s.exec(delete(Token).where(Token.user_id == u.id))


def build(s: Session, b: Business) -> None:
    rng = random.Random(7)
    today = followups.today_for(b)
    custs = []
    for i, (name, company, notes) in enumerate(CUSTOMERS):
        first = name.split()[0].lower()
        c = Customer(business_id=b.id, name=name, company=company, notes=notes,
                     phone=f"+27 00 000 {i + 1:04d}", email=f"{first}@example.com",
                     created_at=utcnow() - timedelta(days=200 - i * 9))
        s.add(c)
        custs.append(c)
    s.flush()
    # (days ago created, status); open quotes sit at 0-12 days so follow-ups are due, overdue and upcoming.
    plan = ([(rng.randint(20, 175), rng.choice(["accepted"] * 5 + ["rejected"] * 2 + ["expired"])) for _ in range(30)]
            + [(d, "sent") for d in (2, 5, 1, 7, 9, 3, 12)] + [(d, "viewed") for d in (4, 6, 2)]
            + [(0, "draft"), (1, "draft")])
    plan.sort(key=lambda p: -p[0])
    for n, (ago, status) in enumerate(plan, start=1):
        title, desc, lo, hi = rng.choice(JOBS)
        created = today - timedelta(days=ago)
        q = Quote(business_id=b.id, customer_id=rng.choice(custs).id, number=f"Q-{n:04d}", title=title,
                  description=desc, amount_cents=_rand_amount(rng, lo, hi), created_on=created,
                  expires_on=created + timedelta(days=30), status="draft")
        s.add(q)
        s.flush()
        if status == "draft":
            continue
        followups.apply_status(s, b, q, "sent", created, is_new=True)
        if status == "viewed":
            q.status = "viewed"
        if status in ("accepted", "rejected", "expired"):
            if status == "expired" and ago <= 30:
                status = "rejected"
            closed = min(today, created + timedelta(days=rng.randint(1, 12) if status != "expired" else 30))
            for f in s.exec(select(FollowUp).where(FollowUp.quote_id == q.id)).all():
                if f.due_on < closed and rng.random() < 0.8:
                    f.status, f.completed_at = "done", utcnow() - timedelta(days=(today - f.due_on).days)
                    s.add(f)
            followups.apply_status(s, b, q, status, closed)
        elif ago >= 6:
            for f in s.exec(select(FollowUp).where(FollowUp.quote_id == q.id, FollowUp.due_on < today)).all():
                if rng.random() < 0.5:
                    f.status, f.completed_at = "done", utcnow() - timedelta(days=1)
                    s.add(f)
        s.add(q)
    b.quote_seq = len(plan)
    s.add(b)
    s.commit()


def ensure_demo(force: bool = False) -> None:
    st = get_settings()
    with session_scope() as s:
        user = s.exec(select(User).where(User.email == st.demo_email)).first()
        if user:
            b = s.get(Business, user.business_id)
            if not b.is_demo:
                return  # never touch a real account that happens to use this email
            fresh = b.created_at.date() == utcnow().date()
            if fresh and not force:
                return
            _wipe(s, b)
            b.created_at = utcnow()
            b.first_followup_days, b.second_followup_days, b.whatsapp_template = 2, 5, ""
            user.name = "Sam Mthembu"
            s.add(user)
        else:
            b = Business(is_demo=True, name="Mthembu Plumbing & Electrical (demo)", plan="business",
                         sub_status="active")
            s.add(b)
            s.flush()
            s.add(User(business_id=b.id, name="Sam Mthembu", email=st.demo_email, role="owner",
                       password_hash=hash_password(st.demo_password)))
        b.phone, b.email, b.address = "+27 00 000 0000", "office@example.com", "12 Example Street, Johannesburg"
        s.add(b)
        s.flush()
        build(s, b)


if __name__ == "__main__":
    from .db import init_db
    init_db()
    ensure_demo(force=True)
    print("Demo business rebuilt.")
