"""The dashboard: where the money is, and who to chase today."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlmodel import select

from .. import followups, stats
from ..charts import bar_chart
from ..deps import Ctx, get_ctx
from ..models import Customer, Quote
from ..web import render

router = APIRouter()


def quota_used(ctx: Ctx) -> tuple[int, int | None]:
    """Quotes created this calendar month, and the plan's monthly limit (None = unlimited)."""
    start = ctx.today.replace(day=1)
    used = len(ctx.s.exec(select(Quote.id).where(Quote.business_id == ctx.business.id,
                                                  Quote.created_on >= start)).all())
    limit = ctx.access.plan.monthly_quotes if ctx.access.plan else None
    return used, limit


def greeting(ctx: Ctx) -> str:
    try:
        hour = datetime.now(ZoneInfo(ctx.business.timezone)).hour
    except Exception:
        hour = 12
    return "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"


@router.get("/dashboard")
def dashboard(request: Request, ctx: Ctx = Depends(get_ctx)):
    bid = ctx.business.id
    k = stats.kpis(ctx.s, bid)
    months = stats.monthly(ctx.s, bid, ctx.today, 6)
    chart = bar_chart([m["label"] for m in months], [
        ("Quotes sent", [m["sent"] for m in months], "#c9d6f2"),
        ("Accepted", [m["accepted"] for m in months], "#0f9f63"),
        ("Lost", [m["lost"] for m in months], "#f3b4ad"),
    ])
    value_chart = bar_chart([m["label"] for m in months], [
        ("Won", [m["accepted_value"] for m in months], "#0f9f63"),
    ], money=True, height=200)
    due = followups.due_rows(ctx.s, bid, ctx.today, "overdue") + followups.due_rows(ctx.s, bid, ctx.today, "today")
    customers = {c.id: c for c in ctx.s.exec(select(Customer).where(
        Customer.id.in_({q.customer_id for _, q in due} or {0}))).all()}
    recent = ctx.s.exec(select(Quote, Customer).join(Customer, Customer.id == Quote.customer_id)
                        .where(Quote.business_id == bid).order_by(Quote.updated_at.desc()).limit(6)).all()
    used, limit = quota_used(ctx)
    return render(request, "dashboard.html", k=k, months=months, chart=chart, value_chart=value_chart,
                  due=due[:8], due_total=len(due), customers=customers, recent=recent,
                  quota_used=used, quota_limit=limit, greeting=greeting(ctx))
