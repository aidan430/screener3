"""Settings: business details and logo, account and password, follow-up defaults."""
from __future__ import annotations

import re
from zoneinfo import available_timezones

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlmodel import select

from ..config import get_settings
from ..deps import Ctx, get_ctx, login, require_feature, require_owner, require_write
from ..forms import EMAIL_RE
from ..models import User
from ..security import hash_password, password_problem, read_form, verify_password
from ..web import flash, redirect, render
from ..whatsapp import DEFAULT_TEMPLATE, PLACEHOLDERS, render_message

router = APIRouter()
TABS = ("business", "account", "followups", "team")
MAX_LOGO = 1024 * 1024


def _logo_ext(data: bytes) -> str | None:
    """The image type from the file's own bytes, never from its name."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
ZONES = ["Africa/Johannesburg", "Africa/Lagos", "Africa/Nairobi", "Africa/Cairo", "Europe/London", "Europe/Dublin",
         "Australia/Sydney", "Pacific/Auckland", "America/New_York", "UTC"]


def _page(request, ctx, tab="business", errors=None, status_code=200, **extra):
    members = ctx.s.exec(select(User).where(User.business_id == ctx.business.id).order_by(User.created_at)).all()
    sample = render_message(ctx.business.whatsapp_template, {
        "customer_name": "Thabo Nkosi", "first_name": "Thabo", "quote_title": "Geyser replacement",
        "quote_number": "Q-0042", "amount": "R8,450.00", "business_name": ctx.business.name})
    return render(request, "settings/index.html", status_code, tab=tab if tab in TABS else "business",
                  errors=errors or {}, members=members, zones=ZONES, sample=sample,
                  default_template=DEFAULT_TEMPLATE, placeholders=PLACEHOLDERS,
                  invite_link=request.session.pop("invite_link", None), **extra)


@router.get("/settings")
def settings_page(request: Request, tab: str = "business", ctx: Ctx = Depends(get_ctx)):
    return _page(request, ctx, tab)


@router.post("/settings/business")
async def save_business(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    form = await read_form(request)
    b, errors = ctx.business, {}
    name = str(form.get("name", "")).strip()
    if not 2 <= len(name) <= 120:
        errors["name"] = "Enter your business name."
    email = str(form.get("email", "")).strip().lower()
    if email and not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    cc = re.sub(r"\D", "", str(form.get("country_code", "27")))
    if not 1 <= len(cc) <= 3:
        errors["country_code"] = "Enter a country code like 27."
    tz = str(form.get("timezone", "Africa/Johannesburg"))
    if tz not in available_timezones():
        errors["timezone"] = "Choose a time zone."
    upload = form.get("logo")
    logo_bytes = None
    if upload is not None and getattr(upload, "filename", ""):
        logo_bytes = await upload.read(MAX_LOGO + 1)
        if len(logo_bytes) > MAX_LOGO:
            errors["logo"] = "The logo must be smaller than 1 MB."
        elif not _logo_ext(logo_bytes):
            errors["logo"] = "Upload a PNG, JPG or WebP image."
    if errors:
        return _page(request, ctx, "business", errors, 422)
    b.name, b.email, b.country_code, b.timezone = name, email, cc, tz
    b.phone = str(form.get("phone", "")).strip()[:30]
    b.address = str(form.get("address", "")).strip()[:300]
    if logo_bytes:
        ext = _logo_ext(logo_bytes)
        folder = get_settings().upload_dir / str(b.id)
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("logo.*"):
            old.unlink()
        (folder / f"logo.{ext}").write_bytes(logo_bytes)
        b.logo_path = f"{b.id}/logo.{ext}"
    ctx.s.add(b)
    ctx.s.commit()
    flash(request, "Business details saved.")
    return redirect("/settings?tab=business")


@router.post("/settings/logo/delete")
async def delete_logo(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    await read_form(request)
    if ctx.business.logo_path:
        path = get_settings().upload_dir / ctx.business.logo_path
        path.unlink(missing_ok=True)
        ctx.business.logo_path = ""
        ctx.s.add(ctx.business)
        ctx.s.commit()
    flash(request, "Logo removed.")
    return redirect("/settings?tab=business")


@router.get("/settings/logo")
def logo(ctx: Ctx = Depends(get_ctx)):
    if not ctx.business.logo_path:
        raise HTTPException(404, "No logo")
    root = get_settings().upload_dir.resolve()
    path = (root / ctx.business.logo_path).resolve()
    if root not in path.parents or not path.exists():
        raise HTTPException(404, "No logo")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})


@router.post("/settings/account")
async def save_account(request: Request, ctx: Ctx = Depends(get_ctx)):
    form = await read_form(request)
    if ctx.business.is_demo:
        flash(request, "Account details can't be changed in the demo.", "error")
        return redirect("/settings?tab=account")
    u, errors = ctx.user, {}
    name = str(form.get("name", "")).strip()
    email = str(form.get("email", "")).strip().lower()
    if not 1 <= len(name) <= 80:
        errors["name"] = "Enter your name."
    if not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    elif email != u.email:
        if ctx.s.exec(select(User).where(User.email == email)).first():
            errors["email"] = "Another account already uses this email."
        elif not verify_password(str(form.get("current_password", "")), u.password_hash):
            errors["current_password"] = "Enter your current password to change your email."
    if errors:
        return _page(request, ctx, "account", errors, 422)
    u.name, u.email = name, email
    ctx.s.add(u)
    ctx.s.commit()
    flash(request, "Account details saved.")
    return redirect("/settings?tab=account")


@router.post("/settings/password")
async def change_password(request: Request, ctx: Ctx = Depends(get_ctx)):
    form = await read_form(request)
    if ctx.business.is_demo:
        flash(request, "The demo password can't be changed.", "error")
        return redirect("/settings?tab=account")
    u, errors = ctx.user, {}
    if not verify_password(str(form.get("old_password", "")), u.password_hash):
        errors["pw_current"] = "That isn't your current password."
    new = str(form.get("new_password", ""))
    if problem := password_problem(new):
        errors["pw_new"] = problem
    elif new != str(form.get("confirm_password", "")):
        errors["pw_confirm"] = "The two passwords don't match."
    if errors:
        return _page(request, ctx, "account", errors, 422)
    u.password_hash = hash_password(new)
    u.session_version += 1          # signs out every other device
    ctx.s.add(u)
    ctx.s.commit()
    login(request, u)
    flash(request, "Password changed. You've been signed out everywhere else.")
    return redirect("/settings?tab=account")


@router.post("/settings/followups")
async def save_followups(request: Request, ctx: Ctx = Depends(get_ctx)):
    require_owner(ctx)
    require_write(ctx)
    form = await read_form(request)
    b, errors = ctx.business, {}
    if ctx.access.has("advanced_reminders"):
        try:
            first, second = int(form.get("first_followup_days", 2)), int(form.get("second_followup_days", 5))
        except (TypeError, ValueError):
            first, second = -1, -1
        if not 1 <= first <= 60:
            errors["first_followup_days"] = "Choose between 1 and 60 days."
        if not 1 <= second <= 90 or second <= first:
            errors["second_followup_days"] = "Choose a number of days after the first reminder (up to 90)."
        if not errors:
            b.first_followup_days, b.second_followup_days = first, second
    if ctx.access.has("whatsapp"):
        tpl = str(form.get("whatsapp_template", "")).strip()
        if len(tpl) > 1000:
            errors["whatsapp_template"] = "Keep the message under 1,000 characters."
        elif not errors:
            b.whatsapp_template = "" if tpl == DEFAULT_TEMPLATE else tpl
    if errors:
        return _page(request, ctx, "followups", errors, 422)
    ctx.s.add(b)
    ctx.s.commit()
    flash(request, "Follow-up settings saved. New reminders will use them.")
    return redirect("/settings?tab=followups")
