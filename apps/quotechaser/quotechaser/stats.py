"""Numbers for the dashboard and reports, always for one business."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlmodel import Session, func, select

from .models import Customer, FollowUp, Quote


def month_starts(today: date, n: int) -> list[date]:
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def kpis(s: Session, bid: int) -> dict:
    rows = s.exec(select(Quote.status, func.count(), func.coalesce(func.sum(Quote.amount_cents), 0))
                  .where(Quote.business_id == bid).group_by(Quote.status)).all()
    by = {st: (int(c), int(v)) for st, c, v in rows}
    get = lambda *sts: (sum(by.get(x, (0, 0))[0] for x in sts), sum(by.get(x, (0, 0))[1] for x in sts))  # noqa: E731
    total = get(*by.keys())
    out, acc, rej, exp = get("sent", "viewed"), get("accepted"), get("rejected"), get("expired")
    sent = total[0] - by.get("draft", (0, 0))[0]
    decided = acc[0] + rej[0] + exp[0]
    return {
        "total": total[0], "total_value": total[1], "drafts": by.get("draft", (0, 0))[0],
        "outstanding": out[0], "outstanding_value": out[1],
        "accepted": acc[0], "accepted_value": acc[1], "rejected": rej[0], "rejected_value": rej[1],
        "expired": exp[0], "expired_value": exp[1], "lost": rej[0] + exp[0], "lost_value": rej[1] + exp[1],
        "sent": sent, "acceptance_rate": round(100 * acc[0] / sent) if sent else None,
        "win_rate": round(100 * acc[0] / decided) if decided else None,
        "avg_value": round(total[1] / total[0]) if total[0] else 0,
    }


def monthly(s: Session, bid: int, today: date, n: int = 6) -> list[dict]:
    starts = month_starts(today, n)
    first = starts[0]
    rows = s.exec(select(Quote.created_on, Quote.sent_on, Quote.closed_on, Quote.status, Quote.amount_cents)
                  .where(Quote.business_id == bid)).all()
    agg = {d: defaultdict(int) for d in starts}
    key = lambda d: date(d.year, d.month, 1) if d and d >= first else None  # noqa: E731
    for created, sent, closed, status, cents in rows:
        if (k := key(created)) in agg:
            agg[k]["created"] += 1
            agg[k]["created_value"] += cents
        if (k := key(sent)) in agg:
            agg[k]["sent"] += 1
        if status == "accepted" and (k := key(closed)) in agg:
            agg[k]["accepted"] += 1
            agg[k]["accepted_value"] += cents
        if status in ("rejected", "expired") and (k := key(closed)) in agg:
            agg[k]["lost"] += 1
            agg[k]["lost_value"] += cents
    out = []
    for d in starts:
        a = agg[d]
        decided = a["accepted"] + a["lost"]
        out.append({"label": d.strftime("%b"), "month": d.strftime("%B %Y"), **{k: a[k] for k in (
            "created", "created_value", "sent", "accepted", "accepted_value", "lost", "lost_value")},
            "win_rate": round(100 * a["accepted"] / decided) if decided else None})
    return out


def advanced(s: Session, bid: int) -> dict:
    """Business-plan extras: speed to yes, best customers, and whether follow-ups pay off."""
    accepted = s.exec(select(Quote).where(Quote.business_id == bid, Quote.status == "accepted")).all()
    days = [(q.closed_on - q.sent_on).days for q in accepted if q.closed_on and q.sent_on]
    chased = set(s.exec(select(FollowUp.quote_id).where(FollowUp.business_id == bid,
                                                        FollowUp.status == "done")).all())
    won_after = sum(1 for q in accepted if q.id in chased)
    top = s.exec(select(Customer.id, Customer.name, func.count(Quote.id), func.sum(Quote.amount_cents))
                 .join(Quote, Quote.customer_id == Customer.id)
                 .where(Customer.business_id == bid, Quote.status == "accepted")
                 .group_by(Customer.id).order_by(func.sum(Quote.amount_cents).desc()).limit(5)).all()
    return {
        "avg_days_to_accept": round(sum(days) / len(days), 1) if days else None,
        "won_after_followup": won_after, "won_total": len(accepted),
        "top_customers": [{"id": i, "name": nm, "count": c, "value": v} for i, nm, c, v in top],
    }
