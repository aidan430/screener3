# QuoteChaser

Quote tracking and follow-ups for small service businesses: plumbers, electricians,
builders, solar installers. Log a quote and QuoteChaser reminds you to chase it 2 and 5
days after it went out. One tap opens WhatsApp with the follow-up message written.

## Run it

```bash
cd apps/quotechaser
uv sync --python 3.11
cp .env.example .env          # then set SECRET_KEY at least
uv run uvicorn quotechaser.app:app --port 8001
```

Open http://localhost:8001. The first start creates `data/quotechaser.db` and the demo
account. To try the app without signing up, click **Try the demo** on the login page.

Tests: `uv run pytest -q`. Rebuild the demo data now: `uv run python -m quotechaser.demo`.

## What's in it

| Area | What it does |
|---|---|
| Accounts | Register (business plus owner), log in, log out, forgot and reset password, change email and password. Every business sees only its own data. |
| Dashboard | Total, outstanding, accepted and rejected quotes; outstanding value; accepted revenue; follow-ups due today and overdue; acceptance rate; monthly charts; the quotes to chase today. |
| Quotes | Create, edit, delete, search, filter by status, detail page. Statuses: Draft, Sent, Viewed, Accepted, Rejected, Expired. A quote past its expiry date that's still open becomes Expired. |
| Follow-ups | Reminders 2 and 5 days after a quote is sent (intervals set in Settings). Tabs for today, overdue, upcoming and done; mark done or undo; move by 2 days; add a reminder on any date. Accepting or rejecting a quote cancels its pending reminders. |
| WhatsApp | Opens `wa.me` with the message written for the customer. The app records only that the chat was **opened**, never that a message was sent, because it can't know. |
| Customers | Name, company, phone, email, notes; their quotes and totals. A customer with quotes can't be deleted. |
| Reports | Monthly sent, accepted and lost; won vs lost value; where quotes ended up; lost opportunities. Business plan adds time to a yes, wins after a follow-up, top customers and a CSV export. |
| Settings | Business details and logo, account, password, follow-up intervals and WhatsApp message, team members, plan and billing. |

## Plans

| Plan | Price | Includes |
|---|---|---|
| Starter | R149/month | 20 quotes a month, customers, basic reminders (2 and 5 days), dashboard |
| Professional | R299/month | Unlimited quotes, custom reminder dates and intervals, WhatsApp links, reports |
| Business | R499/month | Everything in Professional, up to 10 team members, advanced reporting and CSV export, priority support |

New businesses get a 14-day trial with Professional features (`TRIAL_DAYS`). When a trial
ends or a plan is cancelled, the account becomes read-only: everything stays visible and
exportable, but nothing new can be added until a plan is paid. A feature outside the
current plan shows what it is and which plan has it.

## Payments (Paystack)

Nothing is simulated. Until Paystack is configured, plan buttons read "Payments not
connected yet", and choosing a plan changes nothing. To connect it:

1. In the Paystack dashboard, create three **monthly** plans in ZAR: R149, R299, R499.
2. Put the secret key and the three plan codes (`PLN_...`) in `.env`:
   `PAYSTACK_SECRET_KEY`, `PAYSTACK_PLAN_STARTER`, `PAYSTACK_PLAN_PROFESSIONAL`, `PAYSTACK_PLAN_BUSINESS`.
3. Set the webhook URL in Paystack (Settings, API Keys & Webhooks) to `{BASE_URL}/api/paystack`.
4. Restart the app.

The flow: the owner picks a plan; Paystack's checkout takes the card; Paystack redirects to
`/billing/callback`, where the app checks the payment with Paystack's API before changing
the plan. Signed webhooks keep it in step afterwards: `charge.success`,
`subscription.create`, `subscription.not_renew`, `subscription.disable`,
`invoice.payment_failed` and `invoice.update`. Each event is applied once, even if
Paystack sends it again. Webhooks with a bad signature are refused. Cancelling stops
renewal; the plan runs to the end of the paid month.

## Email (optional)

Set `SMTP_HOST` (and `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`) to send
password-reset and team-invite emails. Without it the app says email isn't set up. Reset
links are written to the server log, and invite links are shown to the owner to pass
on by hand. The app never says an email was sent when it wasn't.

## Settings and defaults

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `production` makes `SECRET_KEY` required |
| `BASE_URL` | `http://localhost:8001` | Used in links, emails and the Paystack callback. `https://` turns on secure cookies |
| `SECRET_KEY` | random per start (dev only) | Signs session cookies. Set it, or everyone is logged out on restart |
| `DATABASE_URL` | `sqlite:///data/quotechaser.db` | SQLite with WAL and foreign keys on |
| `UPLOAD_DIR` | `data/uploads` | Business logos |
| `PAYSTACK_*` | empty | See Payments |
| `SMTP_*`, `MAIL_FROM` | empty, port 587 | See Email |
| `DEMO_ENABLED` | `true` | Shows the demo button and creates the demo account |
| `DEMO_EMAIL` / `DEMO_PASSWORD` | `demo@quotechaser.app` / `demo-quotechaser` | |
| `TRIAL_DAYS` | `14` | |

Other defaults, in code:

- Reminders at 2 and 5 days (per business, in Settings).
- New quotes expire after 30 days unless a date is given.
- Country code 27 for WhatsApp numbers (`082 555 1234` becomes `27825551234`).
- Dates in the business's time zone (Africa/Johannesburg).
- Passwords of at least 8 characters.
- Login limited to 8 tries per 15 minutes per address and email; reset requests to 5 an hour.
- Logos up to 1 MB (PNG, JPEG or WebP, checked by content). Sessions last 14 days.

## Demo data

The demo is its own business, "Mthembu Plumbing & Electrical (demo)", flagged `is_demo`.
It holds 14 made-up customers with placeholder numbers (`+27 00 000 00..`) and
`@example.com` addresses, and 42 quotes over the last six months. It is never mixed with
real accounts and is rebuilt each day. A yellow banner marks it on every page. In the demo,
email, password, team and payment changes are switched off. If a real account ever uses
the demo email, the demo leaves it alone.

## Security

- Passwords hashed with scrypt. A password change signs out every other session.
- Signed, HTTP-only, SameSite=Lax session cookies (secure under https).
- CSRF token on every form. The Paystack webhook is checked by its HMAC-SHA512 signature instead.
- Every query is scoped to the signed-in business; another business's record returns 404.
- Content-Security-Policy, no framing, no content sniffing, same-origin referrer.
- Login and reset rate limits. Reset links (1 hour) and invite links (7 days) are stored only as hashes and work once.
- CSV export guards against spreadsheet formula injection. Redirects after login stay on this site.

## Deploying

Run it behind a reverse proxy (Caddy or nginx) that terminates https, for example:

```bash
APP_ENV=production uv run uvicorn quotechaser.app:app --host 127.0.0.1 --port 8001
```

Uvicorn trusts `X-Forwarded-For` only from 127.0.0.1 by default. That gives the rate
limits the real client address when the proxy is on the same machine; if it isn't, set
`--forwarded-allow-ips`. Back up `data/` (the database and logos). The rate limiter keeps
its counts in memory, so run one worker process, or put the limits in Redis before scaling out.
