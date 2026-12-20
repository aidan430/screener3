"""WhatsApp click-to-chat links. Opening a link is not sending a message, and the app never says it is."""
from __future__ import annotations

import re
from urllib.parse import quote

DEFAULT_TEMPLATE = (
    "Hi {customer_name}, I hope you're doing well. I just wanted to follow up on the quotation "
    "we sent you. Please let us know if you have any questions. We'd be happy to help!"
)
PLACEHOLDERS = ("customer_name", "first_name", "quote_title", "quote_number", "amount", "business_name")


def normalize_phone(phone: str, country_code: str = "27") -> str | None:
    """'082 123 4567' -> '27821234567'; '+44 7700 900123' -> '447700900123'. None if it can't be a number."""
    raw = (phone or "").strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    cc = re.sub(r"\D", "", country_code or "27")
    if raw.startswith("+"):
        pass
    elif digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = cc + digits[1:]
    elif len(digits) <= 9:
        digits = cc + digits
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    return digits


def render_message(template: str, values: dict[str, str]) -> str:
    """Fill {placeholders}. Only known names are replaced, so a template can't reach anything else."""
    text = template or DEFAULT_TEMPLATE

    def sub(m: re.Match) -> str:
        key = m.group(1)
        return values.get(key, m.group(0)) if key in PLACEHOLDERS else m.group(0)

    return re.sub(r"\{(\w+)\}", sub, text)


def whatsapp_url(phone: str, message: str, country_code: str = "27") -> str | None:
    number = normalize_phone(phone, country_code)
    if not number:
        return None
    return f"https://wa.me/{number}?text={quote(message)}"
