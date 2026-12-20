"""Helpers shared by several pages."""
from __future__ import annotations

from sqlmodel import select

from ..deps import Ctx
from ..models import Customer, Quote
from ..money import fmt_money
from ..whatsapp import render_message, whatsapp_url


def quota_left(ctx: Ctx) -> int | None:
    """Quotes still allowed this month on the current plan (None = unlimited)."""
    plan = ctx.access.plan
    if not plan or plan.monthly_quotes is None:
        return None
    start = ctx.today.replace(day=1)
    used = len(ctx.s.exec(select(Quote.id).where(Quote.business_id == ctx.business.id,
                                                  Quote.created_on >= start)).all())
    return max(0, plan.monthly_quotes - used)


def wa_builder(ctx: Ctx):
    """Returns f(quote, customer) -> WhatsApp link, or None if the plan or the number doesn't allow it."""
    b = ctx.business
    allowed = ctx.access.has("whatsapp")

    def build(quote: Quote, customer: Customer | None) -> str | None:
        if not allowed or not customer or not customer.phone:
            return None
        text = render_message(b.whatsapp_template, {
            "customer_name": customer.name, "first_name": customer.name.split()[0],
            "quote_title": quote.title, "quote_number": quote.number,
            "amount": fmt_money(quote.amount_cents), "business_name": b.name,
        })
        return whatsapp_url(customer.phone, text, b.country_code)

    build.allowed = allowed
    return build
