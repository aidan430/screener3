"""Customers: list and search, add, view with quote history and totals, edit, delete."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlmodel import func, or_, select

from ..deps import Ctx, get_ctx, owned, require_write
from ..forms import check_customer, find_existing_customer
from ..models import Customer, Quote
from ..security import read_form
from ..web import flash, redirect, render

router = APIRouter()


@router.get("/customers")
def list_customers(request: Request, q: str = "", ctx: Ctx = Depends(get_ctx)):
    bid = ctx.business.id
    stmt = (select(Customer, func.count(Quote.id), func.coalesce(func.sum(Quote.amount_cents), 0),
                   func.max(Quote.created_on))
            .join(Quote, Quote.customer_id == Customer.id, isouter=True)
            .where(Customer.business_id == bid).group_by(Customer.id))
    term = q.strip()[:100]
    if term:
        like = f"%{term}%"
        stmt = stmt.where(or_(Customer.name.ilike(like), Customer.phone.ilike(like), Customer.email.ilike(like),
                              Customer.company.ilike(like), Customer.notes.ilike(like)))
    rows = ctx.s.exec(stmt.order_by(Customer.name)).all()
    won = dict(ctx.s.exec(select(Quote.customer_id, func.sum(Quote.amount_cents))
                          .where(Quote.business_id == bid, Quote.status == "accepted")
                          .group_by(Quote.customer_id)).all())
    return render(request, "customers/list.html", rows=rows, q=term, won=won)


@router.get("/customers/new")
def new_customer(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    return render(request, "customers/form.html", customer=None, data={}, errors={})


@router.post("/customers/new")
async def create_customer(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    form = await read_form(request)
    data, errors = check_customer(form, ctx.business)
    if not errors and (dup := find_existing_customer(ctx.s, ctx.business, data["phone"], data["email"])):
        errors["phone" if data["phone"] else "email"] = f"{dup.name} already has this phone number or email."
    if errors:
        return render(request, "customers/form.html", 422, customer=None, data=data, errors=errors)
    c = Customer(business_id=ctx.business.id, **data)
    ctx.s.add(c)
    ctx.s.commit()
    flash(request, f"{c.name} added to your customers.")
    return redirect(f"/customers/{c.id}")


@router.get("/customers/{customer_id}")
def view_customer(request: Request, customer_id: int, ctx: Ctx = Depends(get_ctx)):
    c = owned(ctx, Customer, customer_id)
    quotes = ctx.s.exec(select(Quote).where(Quote.customer_id == c.id, Quote.business_id == ctx.business.id)
                        .order_by(Quote.created_on.desc())).all()
    totals = {"count": len(quotes), "value": sum(q.amount_cents for q in quotes),
              "won": sum(q.amount_cents for q in quotes if q.status == "accepted"),
              "open": sum(q.amount_cents for q in quotes if q.status in ("sent", "viewed"))}
    return render(request, "customers/detail.html", customer=c, quotes=quotes, totals=totals)


@router.get("/customers/{customer_id}/edit")
def edit_customer(request: Request, customer_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    c = owned(ctx, Customer, customer_id)
    data = {k: getattr(c, k) for k in ("name", "phone", "email", "company", "notes")}
    return render(request, "customers/form.html", customer=c, data=data, errors={})


@router.post("/customers/{customer_id}/edit")
async def update_customer(request: Request, customer_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    c = owned(ctx, Customer, customer_id)
    form = await read_form(request)
    data, errors = check_customer(form, ctx.business)
    dup = None if errors else find_existing_customer(ctx.s, ctx.business, data["phone"], data["email"])
    if dup and dup.id != c.id:
        errors["phone" if data["phone"] else "email"] = f"{dup.name} already has this phone number or email."
    if errors:
        return render(request, "customers/form.html", 422, customer=c, data=data, errors=errors)
    for k, v in data.items():
        setattr(c, k, v)
    ctx.s.add(c)
    ctx.s.commit()
    flash(request, "Customer updated.")
    return redirect(f"/customers/{c.id}")


@router.post("/customers/{customer_id}/delete")
async def delete_customer(request: Request, customer_id: int, ctx: Ctx = Depends(get_ctx)):
    require_write(ctx)
    await read_form(request)
    c = owned(ctx, Customer, customer_id)
    n = len(ctx.s.exec(select(Quote.id).where(Quote.customer_id == c.id)).all())
    if n:
        flash(request, f"{c.name} has {n} quote{'s' if n != 1 else ''}. Delete those first, so you don't lose your history.", "error")
        return redirect(f"/customers/{c.id}")
    ctx.s.delete(c)
    ctx.s.commit()
    flash(request, f"{c.name} deleted.")
    return redirect("/customers")
