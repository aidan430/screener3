"""The public site: landing page and pricing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from ..db import get_session
from ..deps import load_user
from ..web import redirect, render

router = APIRouter()


@router.get("/")
def landing(request: Request, s: Session = Depends(get_session)):
    if load_user(request, s):
        return redirect("/dashboard")
    return render(request, "public/landing.html")


@router.get("/pricing")
def pricing(request: Request):
    return render(request, "public/pricing.html")
