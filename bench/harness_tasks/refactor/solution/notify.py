"""通知の送信。

transport は transport(宛先, 本文の dict) の形の関数。now は datetime。
LOG には送信を試みるたびに1件ずつ残る。監査で使うので、中身を変えないこと。
"""
import re

LOG = []


def _log(channel, to, status, now, **extra):
    LOG.append({"channel": channel, "to": to, "status": status, "at": now.isoformat(), **extra})


def _email_check(to):
    return to.lower() if isinstance(to, str) and to.count("@") == 1 else None


def _email_render(title, body):
    subject = title.strip().replace("\n", " ") or "(件名なし)"
    if len(subject) > 50:
        subject = subject[:47] + "..."
    return {"subject": subject, "body": body.rstrip() + "\n\n-- \n自動送信"}


def _sms_check(to):
    number = re.sub(r"[-\s]", "", str(to))
    return "+81" + number[1:] if re.fullmatch(r"0[0-9]{9,10}", number) else None


def _sms_render(title, body):
    text = " ".join((title + ": " + body if title else body).split())
    if not text:
        return None
    return {"text": text[:69] + "…" if len(text) > 70 else text}


def _slack_check(to):
    return to if to and to[0] in "#@" and len(to) >= 2 else None


def _slack_render(title, body):
    def escape(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    text = escape(body)
    if title:
        text = "*" + escape(title) + "*\n" + text
    return {"text": text, "mrkdwn": True} if text.strip() else None


def _line_check(to):
    return to if isinstance(to, str) and re.fullmatch(r"U[0-9a-f]{32}", to) else None


def _line_render(title, body):
    text = f"【{title}】\n{body}" if title else body
    if not text.strip():
        return None
    return {"messages": [{"type": "text", "text": text[:199] + "…" if len(text) > 200 else text}]}


CHANNELS = {
    "email": {"check": _email_check, "render": _email_render, "errors": (ConnectionError,), "retries": 2},
    "sms": {"check": _sms_check, "render": _sms_render, "errors": (ConnectionError, TimeoutError), "retries": 1,
            "quiet": lambda now: now.hour >= 21 or now.hour < 8,
            "log_to": lambda dest: "0" + dest[3:], "extra": {"segments": 1}},
    "slack": {"check": _slack_check, "render": _slack_render, "errors": (ConnectionError,), "retries": 2,
              "log_invalid": False, "log_empty": True, "retry_log": True},
    "line": {"check": _line_check, "render": _line_render, "errors": (TimeoutError,), "retries": 2},
}


def send(kind, to, title, body, transport, now):
    if kind not in CHANNELS:
        raise ValueError(f"知らない種類です: {kind}")
    conf = CHANNELS[kind]

    def refuse(reason):
        return {"ok": False, "reason": reason, "attempts": 0}

    if "quiet" in conf and conf["quiet"](now):
        _log(kind, to, "quiet", now)
        return refuse("quiet")
    dest = conf["check"](to)
    if dest is None:
        if conf.get("log_invalid", True):
            _log(kind, to, "invalid", now)
        return refuse("invalid_to")
    payload = conf["render"](title, body)
    if payload is None:
        if conf.get("log_empty", False):
            _log(kind, to, "empty", now)
        return refuse("empty")
    log_to = conf["log_to"](dest) if "log_to" in conf else to
    attempts = 0
    while True:
        attempts += 1
        try:
            transport(dest, payload)
        except conf["errors"] as e:
            if conf.get("retry_log"):
                _log(kind, log_to, "retry", now)
            else:
                _log(kind, log_to, "error", now, detail=str(e))
            if attempts <= conf["retries"]:
                continue
            if conf.get("retry_log"):
                _log(kind, log_to, "error", now, detail=str(e))
            reason = "timeout" if isinstance(e, TimeoutError) else "connection"
            return {"ok": False, "reason": reason, "attempts": attempts}
        _log(kind, log_to, "sent", now)
        return {"ok": True, "attempts": attempts, **conf.get("extra", {})}


def send_email(to, title, body, transport, now):
    return send("email", to, title, body, transport, now)


def send_sms(to, title, body, transport, now):
    return send("sms", to, title, body, transport, now)


def send_slack(to, title, body, transport, now):
    return send("slack", to, title, body, transport, now)


def send_line(to, title, body, transport, now):
    return send("line", to, title, body, transport, now)
