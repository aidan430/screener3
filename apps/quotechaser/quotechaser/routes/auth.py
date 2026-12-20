"""Register, log in and out, forgot and reset password, accept a team invite."""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, select

from ..config import get_settings
from ..db import get_session
from ..deps import load_user, login
from ..mailer import send_mail
from ..models import Business, Token, User, utcnow
from ..plans import PLANS
from ..security import (client_ip, hash_password, hash_token, login_limiter, new_token, password_problem,
                        read_form, reset_limiter, verify_password)
from ..web import flash, redirect, render, safe_next

router = APIRouter()
log = logging.getLogger("quotechaser.auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(v) -> str:
    return str(v or "").strip().lower()


@router.get("/register")
def register_page(request: Request, plan: str = "", s: Session = Depends(get_session)):
    if load_user(request, s):
        return redirect("/dashboard")
    return render(request, "auth/register.html", form={"plan": plan if plan in PLANS else ""}, errors={})


@router.post("/register")
async def register(request: Request, s: Session = Depends(get_session)):
    form = await read_form(request)
    data = {k: str(form.get(k, "")).strip() for k in ("business_name", "name", "email", "plan")}
    data["email"] = clean_email(data["email"])
    password = str(form.get("password", ""))
    errors = {}
    if not 2 <= len(data["business_name"]) <= 120:
        errors["business_name"] = "Enter your business name."
    if not 1 <= len(data["name"]) <= 80:
        errors["name"] = "Enter your name."
    if not EMAIL_RE.match(data["email"]) or len(data["email"]) > 200:
        errors["email"] = "Enter a valid email address."
    elif s.exec(select(User).where(User.email == data["email"])).first():
        errors["email"] = "An account with this email already exists. Log in instead."
    if problem := password_problem(password):
        errors["password"] = problem
    if errors:
        return render(request, "auth/register.html", 422, form=data, errors=errors)
    st = get_settings()
    b = Business(name=data["business_name"], email=data["email"],
                 plan=data["plan"] if data["plan"] in PLANS else "professional",
                 sub_status="trialing", trial_ends_at=utcnow() + timedelta(days=st.trial_days))
    s.add(b)
    s.flush()
    u = User(business_id=b.id, name=data["name"], email=data["email"], password_hash=hash_password(password),
             role="owner", last_login_at=utcnow())
    s.add(u)
    s.commit()
    login(request, u)
    flash(request, f"Welcome to QuoteChaser, {u.name.split()[0]}! Your {st.trial_days}-day free trial has started.")
    return redirect("/dashboard")


@router.get("/login")
def login_page(request: Request, next: str = "", s: Session = Depends(get_session)):
    if load_user(request, s):
        return redirect(safe_next(next))
    return render(request, "auth/login.html", form={"next": next}, error=None)


@router.post("/login")
async def do_login(request: Request, s: Session = Depends(get_session)):
    form = await read_form(request)
    email, password = clean_email(form.get("email")), str(form.get("password", ""))
    nxt = safe_next(str(form.get("next", "")))
    key = f"{client_ip(request)}|{email}"
    if login_limiter.blocked(key):
        return render(request, "auth/login.html", 429, form={"email": email, "next": nxt},
                      error="Too many attempts. Wait 15 minutes, or reset your password.")
    user = s.exec(select(User).where(User.email == email)).first()
    if not user or not user.is_active or not user.password_hash or not verify_password(password, user.password_hash):
        login_limiter.hit(key)
        return render(request, "auth/login.html", 401, form={"email": email, "next": nxt},
                      error="That email and password don't match an account.")
    login_limiter.reset(key)
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    login(request, user)
    return redirect(nxt)


@router.post("/demo")
async def demo_login(request: Request, s: Session = Depends(get_session)):
    await read_form(request)
    st = get_settings()
    if st.demo_enabled:
        from ..demo import ensure_demo
        ensure_demo()  # rebuilds the sample data once a day so dates stay current
    user = s.exec(select(User).where(User.email == st.demo_email)).first() if st.demo_enabled else None
    if not user:
        raise HTTPException(404, "The demo isn't available on this server.")
    login(request, user)
    return redirect("/dashboard")


@router.post("/logout")
async def logout(request: Request):
    await read_form(request)
    request.session.clear()
    flash(request, "You've been logged out.")
    return redirect("/login")


@router.get("/forgot")
def forgot_page(request: Request):
    return render(request, "auth/forgot.html", sent=False, email="")


@router.post("/forgot")
async def forgot(request: Request, s: Session = Depends(get_session)):
    form = await read_form(request)
    email = clean_email(form.get("email"))
    if not EMAIL_RE.match(email):
        return render(request, "auth/forgot.html", 422, sent=False, email=email, error="Enter a valid email address.")
    key = client_ip(request)
    if reset_limiter.blocked(key):
        return render(request, "auth/forgot.html", 429, sent=False, email=email,
                      error="Too many reset requests. Try again in an hour.")
    reset_limiter.hit(key)
    user = s.exec(select(User).where(User.email == email, User.is_active == True)).first()  # noqa: E712
    if user:
        raw, hashed = new_token()
        s.add(Token(user_id=user.id, purpose="reset", token_hash=hashed, expires_at=utcnow() + timedelta(hours=1)))
        s.commit()
        link = f"{get_settings().base_url}/reset/{raw}"
        body = (f"Hi {user.name},\n\nSomeone asked to reset your QuoteChaser password. If it was you, open this "
                f"link within an hour:\n\n{link}\n\nIf it wasn't you, ignore this email.")
        if not send_mail(user.email, "Reset your QuoteChaser password", body):
            log.warning("Password reset link for %s (email not sent): %s", user.email, link)
    return render(request, "auth/forgot.html", sent=True, email=email, smtp_ready=get_settings().smtp_ready)


def _valid_token(s: Session, raw: str, purpose: str) -> Token | None:
    t = s.exec(select(Token).where(Token.token_hash == hash_token(raw), Token.purpose == purpose)).first()
    if not t or t.used_at or t.expires_at < utcnow():
        return None
    return t


@router.get("/reset/{raw}")
def reset_page(request: Request, raw: str, s: Session = Depends(get_session)):
    ok = _valid_token(s, raw, "reset") is not None
    return render(request, "auth/reset.html", 200 if ok else 400, ok=ok, raw=raw, error=None, invite=False)


@router.post("/reset/{raw}")
async def reset(request: Request, raw: str, s: Session = Depends(get_session)):
    return await _set_password(request, raw, "reset", s)


@router.get("/invite/{raw}")
def invite_page(request: Request, raw: str, s: Session = Depends(get_session)):
    t = _valid_token(s, raw, "invite")
    user = s.get(User, t.user_id) if t else None
    biz = s.get(Business, user.business_id) if user else None
    return render(request, "auth/reset.html", 200 if t else 400, ok=bool(t), raw=raw, error=None, invite=True,
                  invitee=user, invite_business=biz)


@router.post("/invite/{raw}")
async def accept_invite(request: Request, raw: str, s: Session = Depends(get_session)):
    return await _set_password(request, raw, "invite", s)


async def _set_password(request: Request, raw: str, purpose: str, s: Session):
    form = await read_form(request)
    t = _valid_token(s, raw, purpose)
    if not t:
        return render(request, "auth/reset.html", 400, ok=False, raw=raw, error=None, invite=purpose == "invite")
    user = s.get(User, t.user_id)
    password = str(form.get("password", ""))
    error = password_problem(password)
    if not error and password != str(form.get("confirm", "")):
        error = "The two passwords don't match."
    if error:
        biz = s.get(Business, user.business_id)
        return render(request, "auth/reset.html", 422, ok=True, raw=raw, error=error, invite=purpose == "invite",
                      invitee=user, invite_business=biz)
    user.password_hash = hash_password(password)
    user.session_version += 1
    user.is_active = True
    user.last_login_at = utcnow()
    t.used_at = utcnow()
    s.add(user)
    s.add(t)
    s.commit()
    login(request, user)
    flash(request, "Welcome to the team!" if purpose == "invite" else "Your password has been changed.")
    return redirect("/dashboard")
