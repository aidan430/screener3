"""Plan and billing pages, Paystack checkout, callback and webhook."""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, select

from .. import billing
from ..config import get_settings
from ..db import get_session
from ..deps import Ctx, get_ctx, require_owner
from ..models import PaymentEvent, User
from ..plans import PLANS
from ..security import read_form
from ..web import flash, redirect, render

router = APIRouter()
log = logging.getLogger("quotechaser.billing")


@router.get("/billing")
def billing_page(request: Request, ctx: Ctx = Depends(get_ctx)):
    st = get_settings()
    events = ctx.s.exec(select(PaymentEvent).where(PaymentEvent.business_id == ctx.business.id,
                                                   PaymentEvent.event == "charge.success")
                        .order_by(PaymentEvent.received_at.desc()).limit(12)).all()
    payments = []
    for e in events:
        try:
            d = json.loads(e.payload)
        except ValueError:
            d = {}
        payments.append({"date": e.received_at, "amount": int(d.get("amount") or 0), "reference": e.reference,
                         "channel": d.get("channel", "")})
    seats = len(ctx.s.exec(select(User.id).where(User.business_id == ctx.business.id, User.is_active == True)).all())  # noqa: E712
    return render(request, "billing/index.html", ready={k: st.paystack_ready(k) for k in PLANS},
                  any_ready=bool(st.paystack_secret), payments=payments, seats=seats)


@router.post("/billing/subscribe")
async def subscribe(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    form = await read_form(request)
    plan = str(form.get("plan", ""))
    if ctx.business.is_demo:
        flash(request, "Payments are switched off in the demo.", "error")
        return redirect("/billing")
    if plan not in PLANS:
        flash(request, "Choose a plan.", "error")
        return redirect("/billing")
    seats = len(ctx.s.exec(select(User.id).where(User.business_id == ctx.business.id, User.is_active == True)).all())  # noqa: E712
    if seats > PLANS[plan].seats:
        flash(request, f"You have {seats} team members. Remove some before moving to {PLANS[plan].name}.", "error")
        return redirect("/billing")
    try:
        url = billing.start_checkout(ctx.business, ctx.user, plan)
    except billing.NotConfigured:
        flash(request, "Online payments aren't connected yet, so no payment was taken. "
                       "The site administrator needs to finish the Paystack setup.", "error")
        return redirect("/billing")
    except billing.PaystackError as exc:
        log.error("Paystack checkout failed for business %s: %s", ctx.business.id, exc)
        flash(request, "We couldn't start the payment with Paystack. Nothing was charged. Please try again.", "error")
        return redirect("/billing")
    return redirect(url)


@router.get("/billing/callback")
def callback(request: Request, reference: str = "", ctx: Ctx = Depends(get_ctx)):
    """Paystack sends the customer back here. We confirm with Paystack before changing anything."""
    if not reference:
        return redirect("/billing")
    try:
        data = billing.verify_transaction(reference)
    except billing.PaystackError as exc:
        log.error("Verify %s failed: %s", reference, exc)
        flash(request, "We couldn't confirm the payment with Paystack yet. If you were charged, your plan "
                       "will switch on as soon as Paystack notifies us.", "error")
        return redirect("/billing")
    meta = data.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    if data.get("status") != "success" or str(meta.get("business_id")) != str(ctx.business.id):
        flash(request, "That payment wasn't completed, so your plan hasn't changed.", "error")
        return redirect("/billing")
    billing.apply_event(ctx.s, "charge.success", data)
    ctx.s.refresh(ctx.business)
    flash(request, f"Payment confirmed by Paystack. You're on the {PLANS[ctx.business.plan].name} plan.")
    return redirect("/billing")


@router.post("/billing/cancel")
async def cancel(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    await read_form(request)
    try:
        billing.disable_subscription(ctx.business)
    except billing.PaystackError as exc:
        flash(request, f"We couldn't cancel with Paystack: {exc}", "error")
        return redirect("/billing")
    ctx.business.sub_status = "non_renewing"
    ctx.s.add(ctx.business)
    ctx.s.commit()
    flash(request, "Your subscription won't renew. You keep your plan until the end of the period you paid for.")
    return redirect("/billing")


@router.post("/billing/card")
async def update_card(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    await read_form(request)
    try:
        link = billing.manage_link(ctx.business)
    except billing.PaystackError as exc:
        flash(request, f"We couldn't open Paystack's card page: {exc}", "error")
        return redirect("/billing")
    return redirect(link)


@router.post("/api/paystack")
async def paystack_webhook(request: Request, s: Session = Depends(get_session)):
    body = await request.body()
    if not billing.signature_ok(body, request.headers.get("x-paystack-signature", "")):
        raise HTTPException(401, "bad signature")
    try:
        evt = json.loads(body)
    except ValueError:
        raise HTTPException(400, "bad json")
    result = billing.apply_event(s, str(evt.get("event", "")), evt.get("data") or {})
    log.info("Paystack %s: %s", evt.get("event"), result)
    return {"ok": True, "result": result}
