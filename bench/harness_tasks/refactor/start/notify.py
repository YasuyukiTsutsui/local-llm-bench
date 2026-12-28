"""通知の送信。メール、SMS、Slack。

transport は transport(宛先, 本文の dict) の形の関数。now は datetime。
LOG には送信を試みるたびに1件ずつ残る。監査で使うので、中身を変えないこと。
"""
import re

LOG = []


def send_email(to, title, body, transport, now):
    if not isinstance(to, str) or to.count("@") != 1:
        LOG.append({"channel": "email", "to": to, "status": "invalid", "at": now.isoformat()})
        return {"ok": False, "reason": "invalid_to", "attempts": 0}
    subject = title.strip().replace("\n", " ")
    if not subject:
        subject = "(件名なし)"
    if len(subject) > 50:
        subject = subject[:47] + "..."
    payload = {"subject": subject, "body": body.rstrip() + "\n\n-- \n自動送信"}
    attempts = 0
    while True:
        attempts += 1
        try:
            transport(to.lower(), payload)
        except ConnectionError as e:
            LOG.append({"channel": "email", "to": to, "status": "error", "at": now.isoformat(), "detail": str(e)})
            if attempts > 2:
                return {"ok": False, "reason": "connection", "attempts": attempts}
            continue
        LOG.append({"channel": "email", "to": to, "status": "sent", "at": now.isoformat()})
        return {"ok": True, "attempts": attempts}


def send_sms(to, title, body, transport, now):
    if now.hour >= 21 or now.hour < 8:
        LOG.append({"channel": "sms", "to": to, "status": "quiet", "at": now.isoformat()})
        return {"ok": False, "reason": "quiet", "attempts": 0}
    number = re.sub(r"[-\s]", "", str(to))
    if not re.fullmatch(r"0[0-9]{9,10}", number):
        LOG.append({"channel": "sms", "to": to, "status": "invalid", "at": now.isoformat()})
        return {"ok": False, "reason": "invalid_to", "attempts": 0}
    text = title + ": " + body if title else body
    text = " ".join(text.split())
    if not text:
        return {"ok": False, "reason": "empty", "attempts": 0}
    if len(text) > 70:
        text = text[:69] + "…"
    attempts = 0
    while True:
        attempts += 1
        try:
            transport("+81" + number[1:], {"text": text})
        except (ConnectionError, TimeoutError) as e:
            LOG.append({"channel": "sms", "to": number, "status": "error", "at": now.isoformat(), "detail": str(e)})
            if attempts > 1:
                reason = "timeout" if isinstance(e, TimeoutError) else "connection"
                return {"ok": False, "reason": reason, "attempts": attempts}
            continue
        LOG.append({"channel": "sms", "to": number, "status": "sent", "at": now.isoformat()})
        return {"ok": True, "attempts": attempts, "segments": 1}


def send_slack(to, title, body, transport, now):
    if not to or to[0] not in "#@" or len(to) < 2:
        return {"ok": False, "reason": "invalid_to", "attempts": 0}

    def escape(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    text = escape(body)
    if title:
        text = "*" + escape(title) + "*\n" + text
    if not text.strip():
        LOG.append({"channel": "slack", "to": to, "status": "empty", "at": now.isoformat()})
        return {"ok": False, "reason": "empty", "attempts": 0}
    attempts = 0
    while attempts < 3:
        attempts += 1
        try:
            transport(to, {"text": text, "mrkdwn": True})
        except ConnectionError as e:
            LOG.append({"channel": "slack", "to": to, "status": "retry", "at": now.isoformat()})
            last = str(e)
            continue
        LOG.append({"channel": "slack", "to": to, "status": "sent", "at": now.isoformat()})
        return {"ok": True, "attempts": attempts}
    LOG.append({"channel": "slack", "to": to, "status": "error", "at": now.isoformat(), "detail": last})
    return {"ok": False, "reason": "connection", "attempts": attempts}
