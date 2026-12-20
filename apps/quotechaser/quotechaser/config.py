"""Settings, read from the environment (and an optional .env file beside pyproject.toml).

Every default is listed in README.md. Secrets are never committed.
"""
from __future__ import annotations

import os
import secrets
import warnings
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


class Settings:
    def __init__(self) -> None:
        self.app_env = env("APP_ENV", "development")
        self.base_url = env("BASE_URL", "http://localhost:8001").rstrip("/")
        self.database_url = env("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'quotechaser.db'}")
        self.upload_dir = Path(env("UPLOAD_DIR", str(ROOT / "data" / "uploads")))
        self.secret_key = env("SECRET_KEY")
        if not self.secret_key:
            if self.is_production:
                raise RuntimeError("SECRET_KEY must be set when APP_ENV=production")
            warnings.warn("SECRET_KEY not set: using a random key, sessions end on restart")
            self.secret_key = secrets.token_urlsafe(48)
        # Payments (Paystack). Empty means "not configured": the app says so and never fakes a payment.
        self.paystack_secret = env("PAYSTACK_SECRET_KEY")
        self.paystack_plans = {
            "starter": env("PAYSTACK_PLAN_STARTER"),
            "professional": env("PAYSTACK_PLAN_PROFESSIONAL"),
            "business": env("PAYSTACK_PLAN_BUSINESS"),
        }
        # Email (optional). Without it, reset and invite links are shown or logged, never claimed as sent.
        self.smtp_host = env("SMTP_HOST")
        self.smtp_port = int(env("SMTP_PORT", "587"))
        self.smtp_user = env("SMTP_USER")
        self.smtp_password = env("SMTP_PASSWORD")
        self.mail_from = env("MAIL_FROM", "QuoteChaser <no-reply@quotechaser.local>")
        self.demo_enabled = env("DEMO_ENABLED", "true").lower() == "true"
        self.demo_email = env("DEMO_EMAIL", "demo@quotechaser.app")
        self.demo_password = env("DEMO_PASSWORD", "demo-quotechaser")
        self.trial_days = int(env("TRIAL_DAYS", "14"))

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def smtp_ready(self) -> bool:
        return bool(self.smtp_host)

    def paystack_ready(self, plan: str | None = None) -> bool:
        if not self.paystack_secret:
            return False
        if plan is None:
            return all(self.paystack_plans.values())
        return bool(self.paystack_plans.get(plan))


@lru_cache
def get_settings() -> Settings:
    return Settings()
