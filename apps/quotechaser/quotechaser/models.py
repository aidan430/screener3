"""Database tables. Every row a customer owns carries business_id; queries are always scoped by it."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel

QUOTE_STATUSES = ["draft", "sent", "viewed", "accepted", "rejected", "expired"]
OPEN_STATUSES = {"sent", "viewed"}          # waiting on the customer: these get follow-ups
CLOSED_STATUSES = {"accepted", "rejected", "expired"}


def utcnow() -> datetime:
    """Timezone-aware UTC now. The database stores and returns aware UTC datetimes."""
    return datetime.now(timezone.utc)


class Business(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    phone: str = ""
    email: str = ""
    address: str = ""
    logo_path: str = ""
    country_code: str = "27"                 # used to turn 082... into 2782... for WhatsApp
    timezone: str = "Africa/Johannesburg"
    first_followup_days: int = 2
    second_followup_days: int = 5
    whatsapp_template: str = ""              # empty means the default message
    is_demo: bool = False                    # sample data, kept apart from real accounts
    quote_seq: int = 0
    # Subscription state. Only a verified Paystack event or verification call changes plan/status.
    plan: str = "professional"
    sub_status: str = "trialing"             # trialing, active, non_renewing, past_due, cancelled, inactive
    trial_ends_at: Optional[datetime] = None
    current_period_end: Optional[datetime] = None
    paystack_customer_code: str = ""
    paystack_subscription_code: str = ""
    paystack_email_token: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    name: str
    email: str = Field(index=True, unique=True)
    password_hash: str = ""
    role: str = "owner"                      # owner or member
    is_active: bool = True
    session_version: int = 0                 # bumped on password change to end other sessions
    created_at: datetime = Field(default_factory=utcnow)
    last_login_at: Optional[datetime] = None


class Customer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    name: str
    phone: str = ""
    email: str = ""
    company: str = ""
    notes: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Quote(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    created_by_id: Optional[int] = Field(default=None, foreign_key="user.id")
    number: str = ""
    title: str
    description: str = ""
    amount_cents: int = 0
    status: str = Field(default="draft", index=True)
    created_on: date
    expires_on: Optional[date] = None
    sent_on: Optional[date] = None
    closed_on: Optional[date] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class FollowUp(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    quote_id: int = Field(foreign_key="quote.id", index=True)
    due_on: date = Field(index=True)
    kind: str = "auto"                       # auto (2 / 5 days) or custom
    status: str = Field(default="pending", index=True)   # pending, done, cancelled
    note: str = ""
    whatsapp_opened_at: Optional[datetime] = None   # opened only; we never know if it was sent
    completed_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)


class Token(SQLModel, table=True):
    """Single-use links: password reset and team invites. Only the hash is stored."""
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    purpose: str                             # reset or invite
    token_hash: str = Field(index=True, unique=True)
    expires_at: datetime
    used_at: Optional[datetime] = None


class PaymentEvent(SQLModel, table=True):
    """Every verified Paystack webhook, kept for audit and to ignore repeats."""
    id: Optional[int] = Field(default=None, primary_key=True)
    business_id: Optional[int] = Field(default=None, foreign_key="business.id", index=True)
    event: str
    reference: str = Field(default="", index=True)
    payload: str = ""
    received_at: datetime = Field(default_factory=utcnow)
