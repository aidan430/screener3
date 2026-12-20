"""The FastAPI app: middleware, routes, error pages. Run: uv run uvicorn quotechaser.app:app --port 8001"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .config import PKG, get_settings
from .db import init_db
from .deps import FeatureLocked, LoginRequired, PlanRequired
from .web import flash, redirect, render

log = logging.getLogger("quotechaser")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
       "form-action 'self' https://checkout.paystack.com https://paystack.com")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if get_settings().demo_enabled:
        from .demo import ensure_demo
        ensure_demo()
    yield


def create_app() -> FastAPI:
    st = get_settings()
    app = FastAPI(title="QuoteChaser", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=st.secret_key, session_cookie="qc_session",
                       max_age=14 * 24 * 3600, same_site="lax", https_only=st.secure_cookies)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Content-Security-Policy", CSP)
        if st.secure_cookies:
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path not in ("/", "/pricing") and not request.url.path.startswith("/static"):
            h.setdefault("Cache-Control", "no-store")
        return response

    app.mount("/static", StaticFiles(directory=str(PKG / "static")), name="static")

    from .routes import auth, billing, customers, dashboard, followups, public, quotes, reports, settings, team
    for r in (public, auth, dashboard, quotes, customers, followups, reports, settings, team, billing):
        app.include_router(r.router)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.exception_handler(LoginRequired)
    async def _login(request: Request, exc: LoginRequired):
        from urllib.parse import quote
        return redirect(f"/login?next={quote(exc.next_url)}")

    @app.exception_handler(PlanRequired)
    async def _plan(request: Request, exc: PlanRequired):
        flash(request, "Choose a plan to add or change quotes. Your data is safe and still visible.", "error")
        return redirect("/billing")

    @app.exception_handler(FeatureLocked)
    async def _locked(request: Request, exc: FeatureLocked):
        return render(request, "errors/locked.html", 403, feature=exc.feature)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return render(request, "errors/error.html", exc.status_code, code=exc.status_code, detail=exc.detail)

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        return render(request, "errors/error.html", 404, code=404, detail="Not found")

    @app.exception_handler(Exception)
    async def _crash(request: Request, exc: Exception):
        log.exception("Unhandled error on %s", request.url.path)
        return render(request, "errors/error.html", 500, code=500, detail="Something went wrong on our side.")

    return app


app = create_app()
