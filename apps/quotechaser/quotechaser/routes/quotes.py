"""Quotes: list, search, filter, create, view, edit, change status, delete."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from sqlmodel import func, or_, select

from .. import followups
from ..deps import Ctx, get_ctx, owned, require_feature, require_write
from ..forms import check_customer, check_quote, find_existing_customer
from ..models import QUOTE_STATUSES, Customer, FollowUp, Quote, utcnow
from ..security import read_form
from ..web import flash, redirect, render
from .shared import quota_left, wa_builder

router = APIRouter()
PAGE = 25


@router.get("/quotes")
def list_quotes(request: Request, q: str = "", status: str = "", page: int = 1, ctx: Ctx = Depends(get_ctx)):
    bid = ctx.business.id
    term = q.strip()[:100]
    where = [Quote.business_id == bid]
    if term:
        like = f"%{term}%"
        where.append(or_(Quote.title.ilike(like), Quote.number.ilike(like), Quote.description.ilike(like),
                         Customer.name.ilike(like), Customer.phone.ilike(like), Customer.email.ilike(like),
                         Customer.company.ilike(like)))
    by_status = dict(ctx.s.exec(select(Quote.status, func.count(Quote.id)).join(Customer, Customer.id == Quote.customer_id)
                                .where(*where).group_by(Quote.status)).all())
    if status in QUOTE_STATUSES:
        where.append(Quote.status == status)
    elif status == "open":
        where.append(Quote.status.in_(["sent", "viewed"]))
    total = ctx.s.exec(select(func.count(Quote.id)).join(Customer, Customer.id == Quote.customer_id).where(*where)).one()
    page = max(1, page)
    rows = ctx.s.exec(select(Quote, Customer).join(Customer, Customer.id == Quote.customer_id).where(*where)
                      .order_by(Quote.created_on.desc(), Quote.id.desc()).offset((page - 1) * PAGE).limit(PAGE)).all()
    next_due = {}
    ids = [qt.id for qt, _ in rows]
    if ids:
        for qid, due in ctx.s.exec(select(FollowUp.quote_id, func.min(FollowUp.due_on)).where(
                FollowUp.quote_id.in_(ids), FollowUp.status == "pending").group_by(FollowUp.quote_id)).all():
            next_due[qid] = due
    return render(request, "quotes/list.html", rows=rows, q=term, status=status, by_status=by_status,
                  total=total, page=page, pages=max(1, -(-total // PAGE)), next_due=next_due)


def _customers(ctx: Ctx):
    return ctx.s.exec(select(Customer).where(Customer.business_id == ctx.business.id).order_by(Customer.name)).all()


def _form_page(request, ctx, quote=None, data=None, errors=None, cust=None, status_code=200):
    return render(request, "quotes/form.html", status_code, quote=quote, data=data or {}, errors=errors or {},
                  cust=cust or {}, customers=_customers(ctx), quota=quota_left(ctx))


@router.get("/quotes/new")
def new_quote(request: Request, customer_id: int | None = None, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    data = {"created_on": ctx.today, "expires_on": ctx.today + timedelta(days=30), "status": "sent",
            "customer_id": customer_id or ""}
    return _form_page(request, ctx, data=data)


async def _save(request: Request, ctx: Ctx, quote: Quote | None):
    form = await read_form(request)
    data, errors = check_quote(form, ctx.today)
    cid = str(form.get("customer_id", "") or "")
    data["customer_id"] = cid
    customer, cust = None, {}
    if cid:
        customer = ctx.s.get(Customer, int(cid)) if cid.isdigit() else None
        if not customer or customer.business_id != ctx.business.id:
            errors["customer_id"] = "Choose a customer from the list."
    else:
        cust, cerr = check_customer(form, ctx.business, prefix="c_")
        errors.update(cerr)
    if quote is None and (left := quota_left(ctx)) is not None and left <= 0:
        errors["_form"] = "You've used all the quotes on your Starter plan this month. Upgrade for unlimited quotes."
    if errors:
        return None, _form_page(request, ctx, quote, data, errors, cust, 422)
    if customer is None:
        customer = find_existing_customer(ctx.s, ctx.business, cust["phone"], cust["email"])
        if customer:
            flash(request, f"Linked to your existing customer {customer.name}.", "success")
        else:
            customer = Customer(business_id=ctx.business.id, **cust)
            ctx.s.add(customer)
            ctx.s.flush()
    is_new = quote is None
    if is_new:
        ctx.business.quote_seq += 1
        quote = Quote(business_id=ctx.business.id, customer_id=customer.id, created_by_id=ctx.user.id,
                      number=f"Q-{ctx.business.quote_seq:04d}", title=data["title"], created_on=data["created_on"])
        ctx.s.add(ctx.business)
    quote.customer_id = customer.id
    for k in ("title", "description", "amount_cents", "created_on", "expires_on"):
        setattr(quote, k, data[k])
    ctx.s.add(quote)
    ctx.s.flush()
    if data["status"] != quote.status:
        followups.apply_status(ctx.s, ctx.business, quote, data["status"], ctx.today, is_new=is_new)
    elif quote.status in ("sent", "viewed"):
        followups.schedule_auto(ctx.s, ctx.business, quote)
    quote.updated_at = utcnow()
    ctx.s.commit()
    return quote, None


@router.post("/quotes/new")
async def create_quote(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    quote, page = await _save(request, ctx, None)
    if page:
        return page
    msg = "Quote saved."
    if quote.status in ("sent", "viewed"):
        msg += f" We'll remind you to follow up after {ctx.business.first_followup_days} and {ctx.business.second_followup_days} days."
    flash(request, msg)
    return redirect(f"/quotes/{quote.id}")


@router.get("/quotes/{quote_id}")
def view_quote(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    quote = owned(ctx, Quote, quote_id)
    customer = ctx.s.get(Customer, quote.customer_id)
    fus = ctx.s.exec(select(FollowUp).where(FollowUp.quote_id == quote.id)
                     .order_by(FollowUp.due_on, FollowUp.id)).all()
    return render(request, "quotes/detail.html", quote=quote, customer=customer, fus=fus,
                  bucket=followups.bucket, wa=wa_builder(ctx))


@router.get("/quotes/{quote_id}/edit")
def edit_quote(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    quote = owned(ctx, Quote, quote_id)
    data = {k: getattr(quote, k) for k in ("title", "description", "created_on", "expires_on", "status")}
    data["amount_raw"] = f"{quote.amount_cents / 100:.2f}"
    data["customer_id"] = quote.customer_id
    return _form_page(request, ctx, quote=quote, data=data)


@router.post("/quotes/{quote_id}/edit")
async def update_quote(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    quote = owned(ctx, Quote, quote_id)
    saved, page = await _save(request, ctx, quote)
    if page:
        return page
    flash(request, "Quote updated.")
    return redirect(f"/quotes/{saved.id}")


@router.post("/quotes/{quote_id}/status")
async def set_status(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    form = await read_form(request)
    quote = owned(ctx, Quote, quote_id)
    new = str(form.get("status", ""))
    if new not in QUOTE_STATUSES:
        flash(request, "That status isn't valid.", "error")
        return redirect(f"/quotes/{quote.id}")
    followups.apply_status(ctx.s, ctx.business, quote, new, ctx.today)
    ctx.s.commit()
    msgs = {"accepted": "Nice one! Quote marked as accepted. Its reminders have been cleared.",
            "rejected": "Quote marked as rejected. Its reminders have been cleared.",
            "sent": "Quote marked as sent. Follow-up reminders are scheduled.",
            "viewed": "Quote marked as viewed by the customer."}
    flash(request, msgs.get(new, "Status updated."))
    return redirect(f"/quotes/{quote.id}")


@router.post("/quotes/{quote_id}/delete")
async def delete_quote(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    await read_form(request)
    quote = owned(ctx, Quote, quote_id)
    for f in ctx.s.exec(select(FollowUp).where(FollowUp.quote_id == quote.id)).all():
        ctx.s.delete(f)
    ctx.s.delete(quote)
    ctx.s.commit()
    flash(request, f"Quote {quote.number} deleted.")
    return redirect("/quotes")


@router.post("/quotes/{quote_id}/followups")
async def add_followup(request: Request, quote_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    require_feature(ctx, "advanced_reminders")
    form = await read_form(request)
    quote = owned(ctx, Quote, quote_id)
    try:
        due = date.fromisoformat(str(form.get("due_on", "")))
    except ValueError:
        flash(request, "Pick a date for the reminder.", "error")
        return redirect(f"/quotes/{quote.id}#followups")
    if due < ctx.today or due > ctx.today + timedelta(days=366):
        flash(request, "Choose a date between today and a year from now.", "error")
        return redirect(f"/quotes/{quote.id}#followups")
    ctx.s.add(FollowUp(business_id=ctx.business.id, quote_id=quote.id, due_on=due, kind="custom",
                       note=str(form.get("note", "")).strip()[:300]))
    ctx.s.commit()
    flash(request, f"Reminder added for {due.strftime('%-d %b %Y')}.")
    return redirect(f"/quotes/{quote.id}#followups")
