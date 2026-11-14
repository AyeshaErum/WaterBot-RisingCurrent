"""WhatsApp via Twilio (sandbox or own sender, CLAUDE.md 6.10). Dry-run unless WHATSAPP_DRY_RUN=0.

Every send is logged in messages_log. Sending runs in a background thread so the
worker never waits on (or crashes from) the network.
"""
import json
import os
import threading

import requests

import db

TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


def dry_run():
    return os.getenv("WHATSAPP_DRY_RUN", "1") != "0"


def _log(kind, body, status, error=None, channel="whatsapp"):
    conn = db.connect()
    try:
        conn.execute("INSERT INTO messages_log (ts, channel, kind, body, status, error) VALUES (?,?,?,?,?,?)",
                     (db.utc_iso(), channel, kind, body, status, error))
        conn.commit()
    finally:
        conn.close()


# Twilio error codes that mean "this sender may not send free text right now"
NEEDS_TEMPLATE = {21654, 63016}
HINTS = {
    21654: "This WhatsApp sender only accepts approved templates for messages you start. "
           "Fix: use the Twilio Sandbox (TWILIO_WHATSAPP_FROM=whatsapp:+17372508034 and send the "
           "'join <code>' message from the phone), or set TWILIO_CONTENT_SID to an approved template with {{1}}.",
    63016: "Outside the 24-hour WhatsApp window: message the sender from the phone first, "
           "or set TWILIO_CONTENT_SID to an approved template with {{1}}.",
    63007: "TWILIO_WHATSAPP_FROM is not a WhatsApp-enabled sender on this account.",
    21211: "WHATSAPP_TO is not a valid number (format: whatsapp:+974XXXXXXXX).",
    20003: "Twilio credentials rejected (check TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN).",
}


def _post(sid, token, data):
    r = requests.post(TWILIO_URL.format(sid=sid), auth=(sid, token), data=data, timeout=10)
    try:
        body = r.json()
    except ValueError:
        body = {"message": r.text[:200]}
    return r.status_code, body


def _send_sms(kind, body):
    """Optional SMS copy (works with free-text on a Twilio trial). Enabled by TWILIO_SMS_FROM + SMS_TO."""
    sid, token = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    frm, to = os.getenv("TWILIO_SMS_FROM"), os.getenv("SMS_TO")
    if not (frm and to):
        return
    if not all((sid, token)):
        return _log(kind, body, "error", "missing Twilio settings in .env", channel="sms")
    try:
        code, resp = _post(sid, token, {"From": frm, "To": to, "Body": body[:1500]})
        if code >= 300:
            return _log(kind, body, "error", f"Twilio {resp.get('code')}: {resp.get('message')}", channel="sms")
        _log(kind, body, "sent", f"sid {resp.get('sid')}", channel="sms")
    except Exception as e:
        _log(kind, body, "error", str(e), channel="sms")


def _send(kind, body):
    if dry_run():
        print(f"[whatsapp dry-run] {kind}:\n{body}\n")
        return _log(kind, body, "dry_run")
    _send_sms(kind, body)
    sid, token = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    frm, to = os.getenv("TWILIO_WHATSAPP_FROM"), os.getenv("WHATSAPP_TO")
    if not all((sid, token, frm, to)):
        return _log(kind, body, "error", "missing Twilio settings in .env")
    try:
        code, resp = _post(sid, token, {"From": frm, "To": to, "Body": body})
        content_sid = os.getenv("TWILIO_CONTENT_SID")
        if code >= 300 and resp.get("code") in NEEDS_TEMPLATE and content_sid:
            # Template variables may not contain newlines -> flatten into one line.
            one_line = " · ".join(x.strip() for x in body.splitlines() if x.strip())[:1000]
            code, resp = _post(sid, token, {"From": frm, "To": to, "ContentSid": content_sid,
                                            "ContentVariables": json.dumps({"1": one_line})})
        if code >= 300:
            err = f"Twilio {resp.get('code')}: {resp.get('message')}"
            if resp.get("code") in HINTS:
                err += f" – {HINTS[resp['code']]}"
            return _log(kind, body, "error", err)
        _log(kind, body, "sent", f"sid {resp.get('sid')}")  # queued at Twilio; delivery shows in Twilio logs
    except Exception as e:
        _log(kind, body, "error", str(e))


def send(kind, body, wait=False):
    """kind: alert_open | alert_resolved | action_plan | llm_answer."""
    t = threading.Thread(target=_send, args=(kind, body), daemon=True)
    t.start()
    if wait:
        t.join(15)
