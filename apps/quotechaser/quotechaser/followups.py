"""The follow-up rules: the core of QuoteChaser.

- A quote waiting on the customer (sent or viewed) gets two automatic reminders, by default
  2 and 5 days after it was sent (each business can change these).
- When the quote is accepted, rejected or expires, its open reminders are cancelled.
- Custom reminders can be added for any date.
- A quote past its expiry date that is still waiting is marked expired.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from .models import CLOSED_STATUSES, OPEN_STATUSES, Business, FollowUp, Quote, utcnow


def today_for(b: Business) -> date:
    try:
        return datetime.now(ZoneInfo(b.timezone)).date()
    except Exception:
        return datetime.now(ZoneInfo("Africa/Johannesburg")).date()


def schedule_auto(s: Session, b: Business, q: Quote) -> list[FollowUp]:
    """Create the automatic reminders for an open quote, unless it already has them."""
    existing = s.exec(select(FollowUp).where(FollowUp.quote_id == q.id, FollowUp.kind == "auto")).all()
    if existing:
        return []
    base = q.sent_on or q.created_on
    made = []
    for days in sorted({b.first_followup_days, b.second_followup_days}):
        if days and days > 0:
            f = FollowUp(business_id=b.id, quote_id=q.id, due_on=base + timedelta(days=days), kind="auto")
            s.add(f)
            made.append(f)
    return made


def cancel_pending(s: Session, q: Quote) -> int:
    rows = s.exec(select(FollowUp).where(FollowUp.quote_id == q.id, FollowUp.status == "pending")).all()
    for f in rows:
        f.status = "cancelled"
        s.add(f)
    return len(rows)


def apply_status(s: Session, b: Business, q: Quote, new: str, today: date, is_new: bool = False) -> None:
    """Change a quote's status and keep its reminders in step. Caller commits.

    A new quote entered as sent counts from its quote date; a draft sent later counts from today."""
    old = q.status
    q.status = new
    q.updated_at = utcnow()
    if new in OPEN_STATUSES:
        if not q.sent_on:
            q.sent_on = q.created_on if is_new else today
        q.closed_on = None
        s.add(q)
        s.flush()
        if old not in OPEN_STATUSES:
            reopened = s.exec(select(FollowUp).where(FollowUp.quote_id == q.id,
                                                     FollowUp.status == "cancelled")).all()
            for f in reopened:
                if f.due_on >= today:
                    f.status = "pending"
                    s.add(f)
            schedule_auto(s, b, q)
    elif new in CLOSED_STATUSES:
        q.closed_on = q.closed_on if old == new else today
        cancel_pending(s, q)
    else:  # back to draft
        q.sent_on = None
        q.closed_on = None
        cancel_pending(s, q)
    s.add(q)


def expire_overdue(s: Session, b: Business, today: date) -> int:
    rows = s.exec(select(Quote).where(Quote.business_id == b.id, Quote.status.in_(sorted(OPEN_STATUSES)),
                                      Quote.expires_on.is_not(None), Quote.expires_on < today)).all()
    for q in rows:
        q.status = "expired"
        q.closed_on = q.expires_on
        q.updated_at = utcnow()
        cancel_pending(s, q)
        s.add(q)
    if rows:
        s.commit()
    return len(rows)


def bucket(f: FollowUp, today: date) -> str:
    if f.status != "pending":
        return f.status
    if f.due_on < today:
        return "overdue"
    if f.due_on == today:
        return "today"
    return "upcoming"


def due_rows(s: Session, business_id: int, today: date, which: str):
    """(FollowUp, Quote) pairs for: overdue, today, upcoming, done."""
    stmt = select(FollowUp, Quote).join(Quote, Quote.id == FollowUp.quote_id).where(
        FollowUp.business_id == business_id)
    if which == "overdue":
        stmt = stmt.where(FollowUp.status == "pending", FollowUp.due_on < today).order_by(FollowUp.due_on)
    elif which == "today":
        stmt = stmt.where(FollowUp.status == "pending", FollowUp.due_on == today).order_by(FollowUp.id)
    elif which == "upcoming":
        stmt = stmt.where(FollowUp.status == "pending", FollowUp.due_on > today).order_by(FollowUp.due_on)
    else:
        stmt = stmt.where(FollowUp.status == "done").order_by(FollowUp.completed_at.desc()).limit(50)
    return s.exec(stmt).all()


def counts(s: Session, business_id: int, today: date) -> dict[str, int]:
    rows = s.exec(select(FollowUp.due_on).where(FollowUp.business_id == business_id,
                                                FollowUp.status == "pending", FollowUp.due_on <= today)).all()
    overdue = sum(1 for d in rows if d < today)
    return {"overdue": overdue, "today": len(rows) - overdue, "due": len(rows)}
