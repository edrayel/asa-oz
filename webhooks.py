"""Outbound webhooks: push site events to Zapier (or any HTTP endpoint).

Configuration lives in settings so it can be changed without a deploy:

  webhook_url     destination URL; empty disables delivery
  webhook_secret  HMAC-SHA256 key; the receiver verifies X-AsaOZ-Signature
  webhook_events  comma-separated event names; empty means every event

Delivery is fire-and-forget on a daemon thread so a slow receiver never
delays a form submission. The signature covers "<timestamp>.<body>".
"""

import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.request

_log = logging.getLogger("asa-oz.webhooks")

EVENTS = (
    "order.created",
    "booking.created",
    "feedback.created",
    "contact.created",
    "waitlist.created",
    "journey.subscribed",
    "testimonial.created",
)

_TIMEOUT = 5.0


def _config():
    import db
    s = db.get_settings()
    return (
        (s.get("webhook_url") or "").strip(),
        (s.get("webhook_secret") or "").strip(),
        (s.get("webhook_events") or "").strip(),
    )


def _wanted(event, configured):
    if not configured:
        return True
    names = [e.strip() for e in configured.split(",") if e.strip()]
    return event in names


def _deliver(url, secret, event, payload):
    body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-AsaOZ-Event": event,
        "X-AsaOZ-Timestamp": ts,
        "User-Agent": "AsaOZ-Webhook/1.0",
    }
    if secret:
        sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + body,
                       hashlib.sha256).hexdigest()
        headers["X-AsaOZ-Signature"] = "sha256=" + sig
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return resp.status


def send(event, payload, *, wait=False):
    """Deliver one event. Returns (ok, detail); never raises.

    ``wait=True`` delivers inline (used by the test endpoint); otherwise the
    request runs on a daemon thread.
    """
    try:
        url, secret, configured = _config()
    except Exception as exc:
        # A webhook must never break the form submission that triggered it.
        _log.warning("webhook config read failed: %s", exc)
        return False, "config read failed"
    if not url:
        return False, "webhook_url is not set"
    if not _wanted(event, configured):
        return False, "event not subscribed"
    envelope = {"event": event, "sent_at": int(time.time()), "data": payload}

    if wait:
        try:
            status = _deliver(url, secret, event, envelope)
            return 200 <= status < 300, "HTTP %s" % status
        except Exception as exc:
            _log.warning("webhook delivery failed: %s", exc)
            return False, str(exc)

    def _run():
        try:
            status = _deliver(url, secret, event, envelope)
            if not 200 <= status < 300:
                _log.warning("webhook %s returned HTTP %s", event, status)
        except Exception as exc:
            _log.warning("webhook delivery failed: %s", exc)

    threading.Thread(target=_run, daemon=True).start()
    return True, "queued"
