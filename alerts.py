"""Email alerts for new leads, sent through Brevo's HTTPS API.

Railway blocks outbound SMTP on its Trial/Hobby plans, so mail goes over HTTPS instead.
Settings (environment variables); alerts are skipped if any is missing:
  BREVO_API_KEY     API key from Brevo (SMTP & API -> API keys)
  ALERT_EMAIL_FROM  a sender address verified in Brevo (Senders, domains & IPs)
  ALERT_EMAIL_TO    who gets alerts; comma-separated for several people

Sending happens on a background thread so the customer's chat reply is never delayed,
and a failed email never loses the lead (it's already saved to leads.jsonl).
"""

import html
import os
import re
import threading

import httpx

BREVO_URL = "https://api.brevo.com/v3/smtp/email"

LABELS = {
    "sell_quote": "Sell/trade quote",
    "iso_request": "ISO (want list) request",
    "showroom_appointment": "Showroom appointment",
}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _settings() -> tuple[str, str, list[str]] | None:
    key = os.environ.get("BREVO_API_KEY", "").strip()
    sender = os.environ.get("ALERT_EMAIL_FROM", "").strip()
    to = [a.strip() for a in os.environ.get("ALERT_EMAIL_TO", "").split(",") if a.strip()]
    return (key, sender, to) if key and sender and to else None


def build_email(lead: dict, sender: str, to: list[str]) -> dict:
    """Brevo request body for one lead. All customer text is HTML-escaped."""
    kind = LABELS.get(lead.get("request_type", ""), "New request")
    name = lead.get("name", "").strip() or "Someone"
    contact = lead.get("contact", "").strip()
    details = lead.get("details", "").strip()
    when = lead.get("received_at", "")

    rows = [("Type", kind), ("Name", name), ("Contact", contact), ("Details", details), ("Received", when)]
    text = "\n".join(f"{k}: {v}" for k, v in rows) + "\n\nSent by your website chat assistant."
    html_rows = "".join(
        f'<tr><td style="padding:6px 12px 6px 0;color:#666;vertical-align:top">{k}</td>'
        f'<td style="padding:6px 0;white-space:pre-wrap">{html.escape(v)}</td></tr>'
        for k, v in rows
    )
    body = {
        "sender": {"name": "VS. Resell Website Chat", "email": sender},
        "to": [{"email": a} for a in to],
        "subject": f"New {kind.lower()}: {name}"[:150],
        "textContent": text,
        "htmlContent": (
            f'<div style="font-family:system-ui,sans-serif;font-size:15px">'
            f"<h2 style=\"margin:0 0 12px\">New {html.escape(kind.lower())}</h2>"
            f"<table>{html_rows}</table>"
            f'<p style="color:#888;font-size:13px">Sent by your website chat assistant.</p></div>'
        ),
    }
    if EMAIL_RE.match(contact):
        body["replyTo"] = {"email": contact, "name": name}  # hitting Reply emails the customer
    return body


def _post(api_key: str, body: dict) -> None:
    r = httpx.post(BREVO_URL, json=body, headers={"api-key": api_key, "accept": "application/json"}, timeout=15)
    if r.status_code >= 300:
        raise RuntimeError(f"Brevo {r.status_code}: {r.text[:300]}")


def _send(api_key: str, body: dict) -> None:
    try:
        _post(api_key, body)
        print(f"[alert sent] {body['subject']}")
    except Exception as e:  # never crash the chat over an email
        print(f"[alert failed] {e}")


def send_lead_alert(lead: dict) -> bool:
    """Email the shop about a new lead in the background. Returns False if alerts aren't set up."""
    s = _settings()
    if not s:
        print("[alert skipped] BREVO_API_KEY / ALERT_EMAIL_FROM / ALERT_EMAIL_TO not set")
        return False
    key, sender, to = s
    threading.Thread(target=_send, args=(key, build_email(lead, sender, to)), daemon=True).start()
    return True
