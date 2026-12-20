"""Subscription plans and what each one unlocks."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .models import Business, utcnow


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    price_cents: int
    monthly_quotes: int | None          # None = unlimited
    seats: int
    features: frozenset = field(default_factory=frozenset)
    bullets: tuple = ()

    @property
    def price_rand(self) -> int:
        return self.price_cents // 100


_STARTER = {"dashboard", "customers", "reminders"}
_PRO = _STARTER | {"advanced_reminders", "whatsapp", "reports"}
_BUSINESS = _PRO | {"team", "advanced_reports", "priority_support"}

PLANS: dict[str, Plan] = {
    "starter": Plan("starter", "Starter", 14900, 20, 1, frozenset(_STARTER), (
        "Up to 20 quotes per month", "Customer management", "Basic reminders (2 and 5 days)", "Dashboard")),
    "professional": Plan("professional", "Professional", 29900, None, 1, frozenset(_PRO), (
        "Unlimited quotes", "Advanced reminders: custom dates and intervals", "WhatsApp follow-up links",
        "Reports and analytics")),
    "business": Plan("business", "Business", 49900, None, 10, frozenset(_BUSINESS), (
        "Everything in Professional", "Up to 10 team members", "Advanced reporting and CSV export",
        "Priority support")),
}
TRIAL_PLAN = "professional"

FEATURE_NAMES = {
    "advanced_reminders": ("Custom reminder dates and intervals", "professional"),
    "whatsapp": ("WhatsApp follow-up links", "professional"),
    "reports": ("Reports and analytics", "professional"),
    "team": ("Team members", "business"),
    "advanced_reports": ("Advanced reporting", "business"),
}


@dataclass
class Access:
    plan: Plan | None          # the plan whose features apply now (None = no active plan)
    status: str                # trialing, active, non_renewing, past_due, trial_ended, cancelled, inactive
    can_write: bool            # may create and change data
    days_left: int | None = None

    def has(self, feature: str) -> bool:
        return bool(self.plan and feature in self.plan.features)

    @property
    def label(self) -> str:
        if self.status == "trialing":
            return f"Free trial: {self.days_left} day{'s' if self.days_left != 1 else ''} left"
        if self.plan and self.status in {"active", "non_renewing", "past_due"}:
            return f"{self.plan.name} plan"
        return "No active plan"


def access_for(b: Business, now: datetime | None = None) -> Access:
    now = now or utcnow()
    if b.is_demo:
        return Access(PLANS["business"], "active", True)
    if b.sub_status == "trialing":
        if b.trial_ends_at and b.trial_ends_at > now:
            left = (b.trial_ends_at - now).days + 1
            return Access(PLANS[TRIAL_PLAN], "trialing", True, left)
        return Access(None, "trial_ended", False)
    plan = PLANS.get(b.plan)
    if b.sub_status in {"active", "past_due"} and plan:
        return Access(plan, b.sub_status, True)
    if b.sub_status == "non_renewing" and plan and b.current_period_end and b.current_period_end > now:
        return Access(plan, "non_renewing", True)
    return Access(None, b.sub_status if b.sub_status == "cancelled" else "inactive", False)
