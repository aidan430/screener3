"""Templates, flash messages and the render helper every page uses."""
from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import followups
from .config import PKG, get_settings
from .icons import icon
from .models import QUOTE_STATUSES
from .money import cents_to_input, fmt_money
from .plans import FEATURE_NAMES, PLANS
from .security import csrf_token

templates = Jinja2Templates(directory=str(PKG / "templates"))

STATUS_LABELS = {s: s.capitalize() for s in QUOTE_STATUSES}


def fmt_date(d: date | datetime | None, long: bool = False) -> str:
    if not d:
        return ""
    return d.strftime("%-d %B %Y" if long else "%-d %b %Y")


def rel_day(d: date | None, today: date) -> str:
    if not d:
        return ""
    n = (d - today).days
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n == -1:
        return "yesterday"
    return f"in {n} days" if n > 0 else f"{-n} days ago"


templates.env.filters.update(money=fmt_money, date=fmt_date, money_input=cents_to_input)
templates.env.globals.update(STATUS_LABELS=STATUS_LABELS, QUOTE_STATUSES=QUOTE_STATUSES, PLANS=PLANS,
                             FEATURE_NAMES=FEATURE_NAMES, rel_day=rel_day, icon=icon,
                             now_year=datetime.now().year)


def flash(request: Request, message: str, kind: str = "success") -> None:
    request.session.setdefault("flash", [])
    request.session["flash"] = request.session["flash"] + [[kind, message]]


def render(request: Request, name: str, status_code: int = 200, **context):
    ctx = getattr(request.state, "ctx", None)
    base = {
        "csrf": csrf_token(request),
        "flashes": request.session.pop("flash", []),
        "settings": get_settings(),
        "ctx": ctx,
        "nav": request.url.path.split("/")[1] if request.url.path != "/" else "",
    }
    if ctx is not None:
        base.update(user=ctx.user, business=ctx.business, access=ctx.access, today=ctx.today,
                    fu_counts=followups.counts(ctx.s, ctx.business.id, ctx.today))
    base.update(context)
    return templates.TemplateResponse(request, name, base, status_code=status_code)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def safe_next(url: str | None, default: str = "/dashboard") -> str:
    """Only allow redirects back into this app (no open redirects)."""
    if not url:
        return default
    p = urlparse(url)
    if p.scheme or p.netloc or not url.startswith("/") or url.startswith("//"):
        return default
    return url
