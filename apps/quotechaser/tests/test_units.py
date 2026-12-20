from quotechaser.money import fmt_money, parse_money
from quotechaser.routes.reports import _cell
from quotechaser.whatsapp import DEFAULT_TEMPLATE, normalize_phone, render_message, whatsapp_url


def test_parse_money():
    assert parse_money("12500") == (1250000, None)
    assert parse_money("R 12 500,50") == (1250050, None)
    assert parse_money("12,500.50") == (1250050, None)
    assert parse_money("12,500") == (1250000, None)
    assert parse_money("8450.5") == (845050, None)
    for bad in ("", "abc", "-5", "0", "1.234", "99999999999"):
        assert parse_money(bad)[0] is None, bad
    assert fmt_money(1250050) == "R12,500.50" and fmt_money(1250050, False) == "R12,501"


def test_normalize_phone():
    assert normalize_phone("082 123 4567") == "27821234567"
    assert normalize_phone("+27 82 123 4567") == "27821234567"
    assert normalize_phone("0027821234567") == "27821234567"
    assert normalize_phone("(082) 123-4567") == "27821234567"
    assert normalize_phone("821234567") == "27821234567"
    assert normalize_phone("+44 7700 900123") == "447700900123"
    assert normalize_phone("07700 900123", "44") == "447700900123"
    for bad in ("", "abc", "123", "+0123456789"):
        assert normalize_phone(bad) is None, bad


def test_message_matches_spec_and_placeholders_are_safe():
    assert render_message("", {"customer_name": "Thabo"}) == (
        "Hi Thabo, I hope you're doing well. I just wanted to follow up on the quotation we sent you. "
        "Please let us know if you have any questions. We'd be happy to help!")
    assert DEFAULT_TEMPLATE.startswith("Hi {customer_name}")
    out = render_message("Hi {first_name} re {quote_title} {0.__class__} {secret}", {"first_name": "T", "quote_title": "Job"})
    assert out == "Hi T re Job {0.__class__} {secret}"
    url = whatsapp_url("082 123 4567", "Hi & bye?")
    assert url == "https://wa.me/27821234567?text=Hi%20%26%20bye%3F"
    assert whatsapp_url("not a number", "x") is None


def test_csv_cells_cannot_run_formulas():
    assert _cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _cell("+27 82") == "'+27 82" and _cell("Plain") == "Plain"
