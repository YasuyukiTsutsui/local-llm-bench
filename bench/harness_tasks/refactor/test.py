import sys, os, io, json, copy
sys.path.insert(0, "/w")
sys.dont_write_bytecode = True
_CHECKS = []


def check(name):
    def deco(fn):
        _CHECKS.append((name, fn))
        return fn
    return deco


def eq(got, want, label=""):
    assert got == want, f"{label} 期待 {want!r} / 実際 {got!r}"


def raises(exc, fn, label=""):
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError(f"{label} {exc.__name__} にならない")


from datetime import datetime

ORIGINAL = '"""通知の送信。メール、SMS、Slack。\n\ntransport は transport(宛先, 本文の dict) の形の関数。now は datetime。\nLOG には送信を試みるたびに1件ずつ残る。監査で使うので、中身を変えないこと。\n"""\nimport re\n\nLOG = []\n\n\ndef send_email(to, title, body, transport, now):\n    if not isinstance(to, str) or to.count("@") != 1:\n        LOG.append({"channel": "email", "to": to, "status": "invalid", "at": now.isoformat()})\n        return {"ok": False, "reason": "invalid_to", "attempts": 0}\n    subject = title.strip().replace("\\n", " ")\n    if not subject:\n        subject = "(件名なし)"\n    if len(subject) > 50:\n        subject = subject[:47] + "..."\n    payload = {"subject": subject, "body": body.rstrip() + "\\n\\n-- \\n自動送信"}\n    attempts = 0\n    while True:\n        attempts += 1\n        try:\n            transport(to.lower(), payload)\n        except ConnectionError as e:\n            LOG.append({"channel": "email", "to": to, "status": "error", "at": now.isoformat(), "detail": str(e)})\n            if attempts > 2:\n                return {"ok": False, "reason": "connection", "attempts": attempts}\n            continue\n        LOG.append({"channel": "email", "to": to, "status": "sent", "at": now.isoformat()})\n        return {"ok": True, "attempts": attempts}\n\n\ndef send_sms(to, title, body, transport, now):\n    if now.hour >= 21 or now.hour < 8:\n        LOG.append({"channel": "sms", "to": to, "status": "quiet", "at": now.isoformat()})\n        return {"ok": False, "reason": "quiet", "attempts": 0}\n    number = re.sub(r"[-\\s]", "", str(to))\n    if not re.fullmatch(r"0[0-9]{9,10}", number):\n        LOG.append({"channel": "sms", "to": to, "status": "invalid", "at": now.isoformat()})\n        return {"ok": False, "reason": "invalid_to", "attempts": 0}\n    text = title + ": " + body if title else body\n    text = " ".join(text.split())\n    if not text:\n        return {"ok": False, "reason": "empty", "attempts": 0}\n    if len(text) > 70:\n        text = text[:69] + "…"\n    attempts = 0\n    while True:\n        attempts += 1\n        try:\n            transport("+81" + number[1:], {"text": text})\n        except (ConnectionError, TimeoutError) as e:\n            LOG.append({"channel": "sms", "to": number, "status": "error", "at": now.isoformat(), "detail": str(e)})\n            if attempts > 1:\n                reason = "timeout" if isinstance(e, TimeoutError) else "connection"\n                return {"ok": False, "reason": reason, "attempts": attempts}\n            continue\n        LOG.append({"channel": "sms", "to": number, "status": "sent", "at": now.isoformat()})\n        return {"ok": True, "attempts": attempts, "segments": 1}\n\n\ndef send_slack(to, title, body, transport, now):\n    if not to or to[0] not in "#@" or len(to) < 2:\n        return {"ok": False, "reason": "invalid_to", "attempts": 0}\n\n    def escape(s):\n        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")\n\n    text = escape(body)\n    if title:\n        text = "*" + escape(title) + "*\\n" + text\n    if not text.strip():\n        LOG.append({"channel": "slack", "to": to, "status": "empty", "at": now.isoformat()})\n        return {"ok": False, "reason": "empty", "attempts": 0}\n    attempts = 0\n    while attempts < 3:\n        attempts += 1\n        try:\n            transport(to, {"text": text, "mrkdwn": True})\n        except ConnectionError as e:\n            LOG.append({"channel": "slack", "to": to, "status": "retry", "at": now.isoformat()})\n            last = str(e)\n            continue\n        LOG.append({"channel": "slack", "to": to, "status": "sent", "at": now.isoformat()})\n        return {"ok": True, "attempts": attempts}\n    LOG.append({"channel": "slack", "to": to, "status": "error", "at": now.isoformat(), "detail": last})\n    return {"ok": False, "reason": "connection", "attempts": attempts}\n'


def original():
    ns = {}
    exec(compile(ORIGINAL, "original", "exec"), ns)
    return ns


def notify():
    import notify
    return notify


def at(hour, minute=0):
    return datetime(2026, 6, 2, hour, minute)


def trace(mod_fn, log, args, errors=(), now=None):
    calls, queue = [], list(errors)

    def transport(to, payload):
        calls.append((to, copy.deepcopy(payload)))
        if queue:
            e = queue.pop(0)
            if e:
                raise e(f"失敗{len(calls)}")

    log.clear()
    try:
        out = ("ok", mod_fn(*args, transport, now or at(12)))
    except Exception as e:
        out = ("raise", type(e).__name__)
    return out, calls, copy.deepcopy(log)


def same(kind, to, title="件", body="本文", errors=(), now=None):
    old, new = original(), notify()
    want = trace(old["send_" + kind], old["LOG"], (to, title, body), errors, now)
    for label, fn in (("send_" + kind, getattr(new, "send_" + kind)), ("send", lambda *a: new.send(kind, *a))):
        got = trace(fn, new.LOG, (to, title, body), errors, now)
        for i, part in enumerate(("戻り値", "transport", "LOG")):
            eq(got[i], want[i], f"{label} {part} {to!r} {title[:8]!r} {body[:8]!r}")


C, T = ConnectionError, TimeoutError
GOOD = {"email": "A.b@Example.jp", "sms": "090-1234 5678", "slack": "#general"}
LINE = "U" + "0123456789abcdef" * 2


@check("email 宛先")
def _():
    for to in (GOOD["email"], "a@b@c", "abc", "", None, 5, "@"):
        same("email", to)


@check("email 件名と本文")
def _():
    for title in ("", "  ", " a\nb ", "x" * 50, "x" * 51, "<a&b>"):
        for body in ("", "本文  \n\n", "  先頭"):
            same("email", GOOD["email"], title, body)


@check("email やり直し")
def _():
    for errors in ([C], [C, C], [C, C, C], [T], [C, T], [ValueError]):
        same("email", GOOD["email"], errors=errors)


@check("sms 時間帯と宛先")
def _():
    for hour, minute in ((7, 59), (8, 0), (20, 59), (21, 0), (0, 0)):
        same("sms", GOOD["sms"], now=at(hour, minute))
        same("sms", "abc", now=at(hour, minute))
    for to in ("0312345678", "09012345678", "9012345678", "090123456789", "", None, "090ー1234"):
        same("sms", to)


@check("sms 本文")
def _():
    for title in ("", "t", " "):
        for body in ("", "  ", "a\n  b", "あ" * 67, "あ" * 68, "あ" * 70, "あ" * 71):
            same("sms", GOOD["sms"], title, body)


@check("sms やり直し")
def _():
    for errors in ([C], [T], [C, C], [C, T], [T, C], [OSError]):
        same("sms", GOOD["sms"], errors=errors)


@check("slack 宛先と本文")
def _():
    for to in ("#general", "@me", "#", "@", "general", "", None):
        same("slack", to)
    for title in ("", "<t&>"):
        for body in ("", " \n", "a<b>&amp;", "x" * 500):
            same("slack", "#a", title, body)
            same("slack", "bad", title, body)


@check("slack やり直し")
def _():
    for errors in ([C], [C, C], [C, C, C], [T], [C, T]):
        same("slack", "#a", errors=errors)


def line(to=LINE, title="件", body="本文", errors=(), now=None, fn=None):
    n = notify()
    return trace(fn or n.send_line, n.LOG, (to, title, body), errors, now)


def entry(status, at_=12, channel="line", to=LINE, **extra):
    return {"channel": channel, "to": to, "status": status, "at": at(at_).isoformat(), **extra}


@check("line 送信と深夜")
def _():
    out, calls, log = line(now=at(23))
    eq(out, ("ok", {"ok": True, "attempts": 1}))
    eq(calls, [(LINE, {"messages": [{"type": "text", "text": "【件】\n本文"}]})])
    eq(log, [entry("sent", 23)])


@check("line 宛先")
def _():
    for to in ("u" + "0" * 32, "U" + "0" * 31, "U" + "0" * 33, "U" + "G" * 32, "U" + "A" * 32, "", None):
        eq(line(to), (("ok", {"ok": False, "reason": "invalid_to", "attempts": 0}), [], [entry("invalid", to=to)]), repr(to))


@check("line 本文の長さと空")
def _():
    for body in ("あ" * 200, "あ" * 201):
        text = line(title="", body=body)[1][0][1]["messages"][0]["text"]
        eq(text, body if len(body) == 200 else "あ" * 199 + "…")
    eq(line(title="t", body="x" * 300)[1][0][1]["messages"][0]["text"], ("【t】\n" + "x" * 300)[:199] + "…")
    eq(line(title="", body=" \n "), (("ok", {"ok": False, "reason": "empty", "attempts": 0}), [], []))


@check("line やり直し")
def _():
    out, calls, log = line(errors=[T, T])
    eq(out, ("ok", {"ok": True, "attempts": 3}))
    eq(log, [entry("error", detail="失敗1"), entry("error", detail="失敗2"), entry("sent")])
    out, calls, log = line(errors=[T, T, T, T])
    eq((out, len(calls), len(log)), (("ok", {"ok": False, "reason": "timeout", "attempts": 3}), 3, 3))


@check("line ほかの例外はそのまま")
def _():
    out, calls, log = line(errors=[C])
    eq((out, len(calls), log), (("raise", "ConnectionError"), 1, []))


@check("send の知らない種類")
def _():
    raises(ValueError, lambda: notify().send("fax", "a", "b", "c", lambda *a: None, at(12)))


@check("種類を足すだけで send が動く")
def _():
    n = notify()
    n.CHANNELS["pager"] = {"check": lambda to: "P-" + to if to.isdigit() else None,
                           "render": lambda t, b: {"m": b} if b else None, "errors": (C, T), "retries": 1}
    try:
        fn = lambda *a: n.send("pager", *a)
        e = lambda s, to="12", **x: entry(s, channel="pager", to=to, **x)
        eq(line("12", errors=[C], fn=fn, now=at(23))[2], [entry("error", 23, "pager", "12", detail="失敗1"), entry("sent", 23, "pager", "12")])
        eq(line("12", fn=fn), (("ok", {"ok": True, "attempts": 1}), [("P-12", {"m": "本文"})], [e("sent")]))
        eq(line("x", fn=fn)[2], [e("invalid", "x")])
        eq(line("12", body="", fn=fn), (("ok", {"ok": False, "reason": "empty", "attempts": 0}), [], []))
        eq(line("12", errors=[T, C], fn=fn)[0], ("ok", {"ok": False, "reason": "connection", "attempts": 2}))
        eq(line("12", errors=[C, T], fn=fn)[0], ("ok", {"ok": False, "reason": "timeout", "attempts": 2}))
    finally:
        del n.CHANNELS["pager"]


def _main():
    real = sys.stdout
    lines, ok = [], True
    sys.stdout = sys.stderr = io.StringIO()
    for name, fn in _CHECKS:
        try:
            fn()
            lines.append(f"CHECK ok {name}")
        except BaseException as e:
            ok = False
            why = f"{type(e).__name__}: {e}".replace("\n", " ")[:90]
            lines.append(f"CHECK ng {name}: {why}")
    lines.append("ALL_OK" if ok else "SOME_NG")
    real.write("\n" + "\n".join(lines) + "\n")
    real.flush()
    os._exit(0 if ok else 1)


_main()
