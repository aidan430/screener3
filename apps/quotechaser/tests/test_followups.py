from datetime import date, timedelta

from sqlmodel import select

from .conftest import csrf, new_quote, register, session


def _fus(qid):
    from quotechaser.models import FollowUp
    with session() as s:
        return sorted(((f.due_on, f.status, f.kind) for f in
                       s.exec(select(FollowUp).where(FollowUp.quote_id == qid)).all()))


def test_sent_quote_gets_reminders_after_2_and_5_days(client):
    register(client)
    created = date.today() - timedelta(days=3)
    qid = new_quote(client, created_on=created.isoformat())
    assert _fus(qid) == [(created + timedelta(days=2), "pending", "auto"),
                         (created + timedelta(days=5), "pending", "auto")]
    page = client.get("/followups?tab=overdue").text
    assert "Geyser replacement" in page and "Overdue" in page


def test_answer_clears_reminders_and_reopen_restores_future_ones(client):
    register(client)
    qid = new_quote(client)
    token = csrf(client, "/dashboard")
    client.post(f"/quotes/{qid}/status", data={"csrf_token": token, "status": "accepted"})
    assert {st for _, st, _ in _fus(qid)} == {"cancelled"}
    client.post(f"/quotes/{qid}/status", data={"csrf_token": token, "status": "sent"})
    assert {st for _, st, _ in _fus(qid)} == {"pending"}


def test_draft_gets_no_reminders_until_sent(client):
    register(client)
    qid = new_quote(client, status="draft", created_on=(date.today() - timedelta(days=10)).isoformat())
    assert _fus(qid) == []
    client.post(f"/quotes/{qid}/status", data={"csrf_token": csrf(client, "/dashboard"), "status": "sent"})
    today = date.today()
    assert [d for d, _, _ in _fus(qid)] == [today + timedelta(days=2), today + timedelta(days=5)]


def test_mark_done_custom_date_and_reschedule(client):
    register(client)
    qid = new_quote(client)
    token = csrf(client, "/dashboard")
    custom = date.today() + timedelta(days=9)
    r = client.post(f"/quotes/{qid}/followups", data={"csrf_token": token, "due_on": custom.isoformat(), "note": "After site meeting"})
    assert r.status_code == 303
    assert (custom, "pending", "custom") in _fus(qid)
    from quotechaser.models import FollowUp
    with session() as s:
        first = s.exec(select(FollowUp).where(FollowUp.quote_id == qid).order_by(FollowUp.due_on)).first().id
    client.post(f"/followups/{first}/done", data={"csrf_token": token})
    assert sum(1 for _, st, _ in _fus(qid) if st == "done") == 1
    r = client.post(f"/quotes/{qid}/followups", data={"csrf_token": token, "due_on": "2000-01-01"})
    assert r.status_code == 303 and (date(2000, 1, 1), "pending", "custom") not in _fus(qid)


def test_open_quotes_past_expiry_are_marked_expired(client):
    register(client)
    old = date.today() - timedelta(days=40)
    qid = new_quote(client, created_on=old.isoformat(), expires_on=(old + timedelta(days=30)).isoformat())
    client.get("/dashboard")
    from quotechaser.models import Quote
    with session() as s:
        assert s.get(Quote, qid).status == "expired"
    assert {st for _, st, _ in _fus(qid)} == {"cancelled"}


def test_whatsapp_link_and_opened_is_not_sent(client):
    register(client)
    qid = new_quote(client)
    page = client.get(f"/quotes/{qid}").text
    assert "https://wa.me/27821234567?text=Hi%20Thabo%20Nkosi" in page
    assert "Nothing is sent until you press send" in page
    from quotechaser.models import FollowUp
    with session() as s:
        fid = s.exec(select(FollowUp).where(FollowUp.quote_id == qid)).first().id
    r = client.post(f"/followups/{fid}/whatsapp", data={"csrf_token": csrf(client, "/dashboard")})
    assert r.json() == {"ok": True, "recorded": "opened"}
    with session() as s:
        f = s.get(FollowUp, fid)
        assert f.whatsapp_opened_at is not None and f.status == "pending"
