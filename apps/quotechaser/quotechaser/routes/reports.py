"""Reports and analytics (Professional and up), CSV export (Business)."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlmodel import select

from .. import stats
from ..charts import bar_chart, donut
from ..deps import Ctx, get_ctx, require_feature
from ..models import Customer, Quote
from ..web import render

router = APIRouter()


@router.get("/reports")
def reports(request: Request, months: int = 12, ctx: Ctx = Depends(get_ctx)):
    require_feature(ctx, "reports")
    months = 6 if months == 6 else 12
    bid = ctx.business.id
    k = stats.kpis(ctx.s, bid)
    series = stats.monthly(ctx.s, bid, ctx.today, months)
    labels = [m["label"] for m in series]
    count_chart = bar_chart(labels, [("Sent", [m["sent"] for m in series], "#c9d6f2"),
                                     ("Accepted", [m["accepted"] for m in series], "#0f9f63"),
                                     ("Lost", [m["lost"] for m in series], "#f3b4ad")])
    value_chart = bar_chart(labels, [("Won", [m["accepted_value"] for m in series], "#0f9f63"),
                                     ("Lost", [m["lost_value"] for m in series], "#f3b4ad")], money=True)
    ring = donut([("Accepted", k["accepted"], "#0f9f63"), ("Outstanding", k["outstanding"], "#2563eb"),
                  ("Rejected", k["rejected"], "#d92d20"), ("Expired", k["expired"], "#f79009")])
    adv = stats.advanced(ctx.s, bid) if ctx.access.has("advanced_reports") else None
    return render(request, "reports.html", k=k, series=series, count_chart=count_chart, value_chart=value_chart,
                  ring=ring, adv=adv, months=months)


def _cell(v) -> str:
    """Stop spreadsheet formula injection from customer-entered text."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/reports/quotes.csv")
def export_csv(ctx: Ctx = Depends(get_ctx)):
    require_feature(ctx, "advanced_reports")
    rows = ctx.s.exec(select(Quote, Customer).join(Customer, Customer.id == Quote.customer_id)
                      .where(Quote.business_id == ctx.business.id).order_by(Quote.created_on)).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Quote number", "Title", "Customer", "Company", "Phone", "Email", "Amount (R)", "Status",
                "Created", "Sent", "Closed", "Expires"])
    for q, c in rows:
        w.writerow([_cell(x) for x in (q.number, q.title, c.name, c.company, c.phone, c.email,
                                       f"{q.amount_cents / 100:.2f}", q.status, q.created_on, q.sent_on or "",
                                       q.closed_on or "", q.expires_on or "")])
    name = f"quotechaser-quotes-{ctx.today.isoformat()}.csv"
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
