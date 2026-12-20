"""Rand amounts: stored as integer cents, parsed from what people actually type."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_CENTS = 100_000_000_00  # R100 million: anything above is almost certainly a typo


def parse_money(text: str) -> tuple[int | None, str | None]:
    """'R12 500', '12,500.50' or '12500,50' -> cents. Returns (cents, error)."""
    s = re.sub(r"[Rr\s\u00a0]", "", (text or "").strip())
    if not s:
        return None, "Enter the quote amount."
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else s.replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", s):
        return None, "Enter an amount like 12500 or 12 500.50."
    try:
        cents = int((Decimal(s) * 100).to_integral_value())
    except InvalidOperation:
        return None, "Enter an amount like 12500 or 12 500.50."
    if cents <= 0:
        return None, "The amount must be more than R0."
    if cents > MAX_CENTS:
        return None, "That amount looks too large. Check the number."
    return cents, None


def fmt_money(cents: int | None, decimals: bool = True) -> str:
    cents = cents or 0
    rand = (Decimal(cents) / 100).quantize(Decimal("0.01") if decimals else Decimal("1"), rounding=ROUND_HALF_UP)
    return f"R{rand:,.2f}" if decimals else f"R{rand:,.0f}"


def cents_to_input(cents: int | None) -> str:
    if not cents:
        return ""
    return f"{cents / 100:.2f}".removesuffix(".00")
