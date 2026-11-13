"""WhatsApp via Twilio sandbox (CLAUDE.md 6.10). Dry-run unless WHATSAPP_DRY_RUN=0.

Every send is logged in messages_log. Sending runs in a background thread so the
worker never waits on (or crashes from) the network.
"""
import os
import threading

import requests

import db

TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


def dry_run():
    return os.getenv("WHATSAPP_DRY_RUN", "1") != "0"


def _log(kind, body, status, error=None):
    conn = db.connect()
    try:
        conn.execute("INSERT INTO messages_log (ts, channel, kind, body, status, error) VALUES (?,?,?,?,?,?)",
                     (db.utc_iso(), "whatsapp", kind, body, status, error))
        conn.commit()
    finally:
        conn.close()


def _send(kind, body):
    if dry_run():
        print(f"[whatsapp dry-run] {kind}:\n{body}\n")
        return _log(kind, body, "dry_run")
    sid, token = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    frm, to = os.getenv("TWILIO_WHATSAPP_FROM"), os.getenv("WHATSAPP_TO")
    if not all((sid, token, frm, to)):
        return _log(kind, body, "error", "missing Twilio settings in .env")
    try:
        r = requests.post(TWILIO_URL.format(sid=sid), auth=(sid, token),
                          data={"From": frm, "To": to, "Body": body}, timeout=10)
        if r.status_code >= 300:
            return _log(kind, body, "error", f"HTTP {r.status_code}: {r.text[:300]}")
        _log(kind, body, "sent")
    except Exception as e:
        _log(kind, body, "error", str(e))


def send(kind, body, wait=False):
    """kind: alert_open | alert_resolved | action_plan."""
    t = threading.Thread(target=_send, args=(kind, body), daemon=True)
    t.start()
    if wait:
        t.join(15)
