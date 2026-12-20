"""Who is asking, which business they belong to, and what they may do.

Every page that shows business data takes `ctx = Depends(get_ctx)` and loads rows with
`owned(ctx, Model, id)`, so one business can never read or change another's data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from fastapi import Depends, HTTPException, Request
from sqlmodel import Session

from . import followups
from .db import get_session
from .models import Business, User
from .plans import Access, access_for


class LoginRequired(Exception):
    def __init__(self, next_url: str = "/dashboard") -> None:
        self.next_url = next_url


class PlanRequired(Exception):
    """The account has no active plan (trial over, or cancelled): data is read-only."""


class FeatureLocked(Exception):
    def __init__(self, feature: str) -> None:
        self.feature = feature


@dataclass
class Ctx:
    s: Session
    user: User
    business: Business
    access: Access
    today: date

    @property
    def is_owner(self) -> bool:
        return self.user.role == "owner"


def login(request: Request, user: User) -> None:
    csrf = request.session.get("csrf")
    request.session.clear()
    request.session.update({"uid": user.id, "ver": user.session_version})
    if csrf:
        request.session["csrf"] = csrf


def load_user(request: Request, s: Session) -> User | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    user = s.get(User, uid)
    if not user or not user.is_active or user.session_version != request.session.get("ver"):
        request.session.pop("uid", None)
        return None
    return user


def get_ctx(request: Request, s: Session = Depends(get_session)) -> Ctx:
    user = load_user(request, s)
    if not user:
        nxt = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise LoginRequired(nxt)
    b = s.get(Business, user.business_id)
    today = followups.today_for(b)
    followups.expire_overdue(s, b, today)
    ctx = Ctx(s, user, b, access_for(b), today)
    request.state.ctx = ctx
    return ctx


def owned(ctx: Ctx, model, row_id: int):
    row = ctx.s.get(model, row_id)
    if row is None or getattr(row, "business_id", None) != ctx.business.id:
        raise HTTPException(404, "Not found")
    return row


def require_write(ctx: Ctx) -> None:
    if not ctx.access.can_write:
        raise PlanRequired()


def require_feature(ctx: Ctx, feature: str) -> None:
    if not ctx.access.has(feature):
        raise FeatureLocked(feature)


def require_owner(ctx: Ctx) -> None:
    if not ctx.is_owner:
        raise HTTPException(403, "Only the account owner can do that.")
