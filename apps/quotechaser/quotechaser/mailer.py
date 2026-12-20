"""Email through the standard library. Returns False (and logs) when SMTP isn't configured,
so callers can tell the person the truth instead of claiming an email went out."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import get_settings

log = logging.getLogger("quotechaser.mail")


def send_mail(to: str, subject: str, body: str) -> bool:
    st = get_settings()
    if not st.smtp_ready:
        log.warning("SMTP not configured; email to %s not sent. Subject: %s\n%s", to, subject, body)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = st.mail_from, to, subject
    msg.set_content(body)
    try:
        if st.smtp_port == 465:
            with smtplib.SMTP_SSL(st.smtp_host, st.smtp_port, context=ssl.create_default_context(), timeout=20) as s:
                if st.smtp_user:
                    s.login(st.smtp_user, st.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(st.smtp_host, st.smtp_port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                if st.smtp_user:
                    s.login(st.smtp_user, st.smtp_password)
                s.send_message(msg)
        return True
    except (smtplib.SMTPException, OSError) as exc:
        log.error("Email to %s failed: %s", to, exc)
        return False
