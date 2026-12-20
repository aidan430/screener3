"""Follow-ups: today's list, overdue, upcoming and done; mark done; reschedule; WhatsApp opened."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlmodel import select

from .. import followups
from ..deps import Ctx, get_ctx, owned, require_feature, require_write
from ..models import Customer, FollowUp, Quote, utcnow
from ..security import read_form
from ..web import flash, redirect, render, safe_next
from .shared import wa_builder

router = APIRouter()
TABS = ("today", "overdue", "upcoming", "done")


@router.get("/followups")
def list_followups(request: Request, tab: str = "", ctx: Ctx = Depends(get_ctx)):
    bid = ctx.business.id
    lists = {t: followups.due_rows(ctx.s, bid, ctx.today, t) for t in TABS}
    if tab not in TABS:
        tab = "overdue" if lists["overdue"] and not lists["today"] else "today"
    rows = lists[tab]
    cust_ids = {q.customer_id for _, q in rows} or {0}
    customers = {c.id: c for c in ctx.s.exec(select(Customer).where(Customer.id.in_(cust_ids))).all()}
    counts = {t: len(v) for t, v in lists.items()}
    return render(request, "followups/list.html", tab=tab, rows=rows, customers=customers, counts=counts,
                  wa=wa_builder(ctx), bucket=followups.bucket)


def _back(form, f: FollowUp) -> str:
    return safe_next(str(form.get("back", "")), "/followups")


@router.post("/followups/{fu_id}/done")
async def mark_done(request: Request, fu_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    form = await read_form(request)
    f = owned(ctx, FollowUp, fu_id)
    if f.status == "pending":
        f.status, f.completed_at = "done", utcnow()
        note = str(form.get("note", "")).strip()[:300]
        if note:
            f.note = note
        ctx.s.add(f)
        ctx.s.commit()
        flash(request, "Follow-up marked as done. Nice work.")
    return redirect(_back(form, f))


@router.post("/followups/{fu_id}/undo")
async def undo(request: Request, fu_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    form = await read_form(request)
    f = owned(ctx, FollowUp, fu_id)
    q = ctx.s.get(Quote, f.quote_id)
    if f.status == "done" and q and q.status in ("sent", "viewed"):
        f.status, f.completed_at = "pending", None
        ctx.s.add(f)
        ctx.s.commit()
        flash(request, "Follow-up moved back to your to-do list.")
    return redirect(_back(form, f))


@router.post("/followups/{fu_id}/reschedule")
async def reschedule(request: Request, fu_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    require_feature(ctx, "advanced_reminders")
    form = await read_form(request)
    f = owned(ctx, FollowUp, fu_id)
    choice = str(form.get("when", ""))
    if choice.isdigit():
        due = ctx.today + timedelta(days=int(choice))
    else:
        try:
            due = date.fromisoformat(choice)
        except ValueError:
            due = None
    if not due or due < ctx.today or due > ctx.today + timedelta(days=366):
        flash(request, "Choose a date between today and a year from now.", "error")
    elif f.status == "pending":
        f.due_on = due
        ctx.s.add(f)
        ctx.s.commit()
        flash(request, f"Moved to {due.strftime('%-d %b %Y')}.")
    return redirect(_back(form, f))


@router.post("/followups/{fu_id}/whatsapp")
async def whatsapp_opened(request: Request, fu_id: int, ctx: Ctx = Depends(get_ctx)):
    """Called when the person taps the WhatsApp button. Records 'opened', never 'sent'."""
    await read_form(request)
    f = owned(ctx, FollowUp, fu_id)
    f.whatsapp_opened_at = utcnow()
    ctx.s.add(f)
    ctx.s.commit()
    return JSONResponse({"ok": True, "recorded": "opened"})
