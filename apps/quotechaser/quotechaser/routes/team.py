"""Team members (Business plan): invite by link, remove. Each member gets their own login."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlmodel import select

from ..config import get_settings
from ..deps import Ctx, get_ctx, owned, require_feature, require_owner, require_write
from ..forms import EMAIL_RE
from ..mailer import send_mail
from ..models import Token, User, utcnow
from ..security import new_token, read_form
from ..web import flash, redirect

router = APIRouter()


@router.post("/settings/team/invite")
async def invite(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    require_write(ctx)
    require_feature(ctx, "team")
    form = await read_form(request)
    if ctx.business.is_demo:
        flash(request, "Team invites are switched off in the demo.", "error")
        return redirect("/settings?tab=team")
    name = str(form.get("name", "")).strip()[:80]
    email = str(form.get("email", "")).strip().lower()
    active = ctx.s.exec(select(User).where(User.business_id == ctx.business.id, User.is_active == True)).all()  # noqa: E712
    if not name or not EMAIL_RE.match(email):
        flash(request, "Enter the team member's name and a valid email.", "error")
    elif ctx.s.exec(select(User).where(User.email == email)).first():
        flash(request, "That email already has a QuoteChaser account.", "error")
    elif len(active) >= ctx.access.plan.seats:
        flash(request, f"Your plan allows {ctx.access.plan.seats} users. Remove someone first.", "error")
    else:
        u = User(business_id=ctx.business.id, name=name, email=email, role="member", password_hash="")
        ctx.s.add(u)
        ctx.s.flush()
        raw, hashed = new_token()
        ctx.s.add(Token(user_id=u.id, purpose="invite", token_hash=hashed, expires_at=utcnow() + timedelta(days=7)))
        ctx.s.commit()
        link = f"{get_settings().base_url}/invite/{raw}"
        sent = send_mail(email, f"{ctx.user.name} invited you to QuoteChaser",
                         f"Hi {name},\n\n{ctx.user.name} added you to {ctx.business.name} on QuoteChaser. "
                         f"Set your password here (the link works for 7 days):\n\n{link}\n")
        if sent:
            flash(request, f"Invite emailed to {email}.")
        else:
            request.session["invite_link"] = [name, link]
            flash(request, f"{name} has been added. Email isn't set up, so nothing was sent: copy the invite link below and send it to them yourself.")
    return redirect("/settings?tab=team")


@router.post("/settings/team/{user_id}/remove")
async def remove(request: Request, user_id: int, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    await read_form(request)
    member = owned(ctx, User, user_id)
    if member.id == ctx.user.id or member.role == "owner":
        flash(request, "You can't remove the account owner.", "error")
        return redirect("/settings?tab=team")
    member.is_active = False
    member.session_version += 1
    for t in ctx.s.exec(select(Token).where(Token.user_id == member.id, Token.used_at == None)).all():  # noqa: E711
        t.used_at = utcnow()
        ctx.s.add(t)
    ctx.s.add(member)
    ctx.s.commit()
    flash(request, f"{member.name} no longer has access.")
    return redirect("/settings?tab=team")
