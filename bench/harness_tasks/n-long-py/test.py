import copy
import io
import os
import signal
import sys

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

# 2026-06-01 は月曜


def at(day, hour, minute=0, month=6):
    return datetime(2026, month, day, hour, minute)


def mod():
    import helpdesk
    return helpdesk


def desk(agents=3, holidays=()):
    d = mod().Desk()
    d.add_customer("c1", "山田")
    d.add_customer("v1", "佐藤", vip=True)
    for h in holidays:
        d.add_holiday(h)
    for i in range(agents):
        d.add_agent("abcd"[i], "担当" + "abcd"[i], ["pc", "net"], capacity=10)
    return d


def new(d, now=None, priority="normal", category="pc", customer="c1"):
    return d.open_ticket(customer, "困っています", category, now or at(1, 9), priority)


@check("営業時間の中と外")
def _():
    d = desk()
    eq(new(d, at(1, 10), "high").response_due, at(1, 11))
    eq(new(d, at(1, 7), "high").response_due, at(1, 10))
    eq(new(d, at(5, 18), "high").response_due, at(8, 10))
    eq(new(d, at(6, 12), "high").resolve_due, at(8, 17))
    eq(new(d, at(1, 17), "high").response_due, at(1, 18))


@check("期限が祝日をまたぐ")
def _():
    d = desk(holidays=["2026-06-03"])
    t = new(d, at(2, 17, 30), "high")
    eq((t.response_due, t.resolve_due), (at(4, 9, 30), at(4, 16, 30)))


@check("連休と週末をまたぐ")
def _():
    d = desk(holidays=["2026-06-08", "2026-06-09"])
    eq(new(d, at(5, 9), "normal").resolve_due, at(11, 15))
    eq(new(d, at(5, 17), "normal").response_due, at(10, 12))


@check("祝日に受け付ける")
def _():
    d = desk(holidays=["2026-06-01"])
    eq(new(d, at(1, 12), "high").response_due, at(2, 10))


@check("返事待ちは営業分だけ延びる")
def _():
    d = desk()
    t = new(d, at(1, 9), "high")
    eq(t.resolve_due, at(1, 17))
    d.wait(t.id, at(1, 16))
    d.customer_reply(t.id, "はい", at(2, 10))
    eq((t.resolve_due, t.status), (at(2, 11), "open"))


@check("週末をはさむ返事待ち")
def _():
    d = desk()
    t = new(d, at(5, 9), "high")
    d.wait(t.id, at(5, 17))
    d.resume(t.id, at(8, 9))
    eq((t.resolve_due, t.response_due), (at(5, 18), at(5, 10)))


@check("祝日と2回の返事待ち")
def _():
    d = desk(holidays=["2026-06-02"])
    t = new(d, at(1, 9), "high")
    d.wait(t.id, at(1, 10))
    d.wait(t.id, at(1, 12))
    d.resume(t.id, at(1, 13))
    eq(t.resolve_due, at(3, 11))
    d.wait(t.id, at(1, 20))
    d.resume(t.id, at(3, 8))
    eq(t.resolve_due, at(3, 11))


@check("待ちのまま解決")
def _():
    d = desk()
    t = new(d, at(1, 9), "high")
    d.wait(t.id, at(1, 16))
    eq(d.resolve_breached(t.id, at(9, 9)), False)
    d.resolve(t.id, at(3, 16))
    eq((t.resolve_due, d.resolve_breached(t.id, at(9, 9))), (at(3, 17), False))


@check("順番どおりの割り当て")
def _():
    d = desk()
    eq([new(d).assignee for _ in range(5)], ["a", "b", "c", "a", "b"])


@check("休みの人を飛ばして順番を保つ")
def _():
    d = desk(4)
    eq(new(d).assignee, "a")
    eq(new(d).assignee, "b")
    d.set_away("a")
    eq([new(d).assignee for _ in range(3)], ["c", "d", "b"])
    d.set_away("a", False)
    eq([new(d).assignee for _ in range(2)], ["c", "d"])


@check("分類と上限")
def _():
    d = mod().Desk()
    d.add_customer("c1", "山田")
    d.add_agent("a", "A", ["pc"], capacity=1)
    d.add_agent("b", "B", ["pc", "net"])
    d.add_agent("c", "C", ["net"])
    got = [new(d, category=c).assignee for c in ("pc", "pc", "pc", "net", "net", "pc", "mail")]
    eq(got, ["a", "b", "b", "c", "b", "b", None])


@check("手の割り当ては順番を進めない")
def _():
    d = desk()
    t = new(d)
    d.assign(t.id, "c", at(1, 10))
    eq((t.assignee, new(d).assignee), ("c", "b"))


@check("重ねたまとめへの返事")
def _():
    d = desk()
    a, b, c = new(d), new(d), new(d)
    d.merge(a.id, b.id, at(1, 10))
    d.merge(b.id, c.id, at(1, 11))
    before = len(d.notices)
    eq(d.customer_reply(a.id, "まだですか", at(1, 12)), c.id)
    eq((c.messages[-1].body, a.messages, b.messages), ("まだですか", [], []))
    eq([n.to for n in d.notices[before:]], [c.assignee])


@check("重ねたまとめへの操作")
def _():
    d = desk()
    ids = [new(d).id for _ in range(4)]
    for x, y in zip(ids, ids[1:]):
        d.merge(x, y, at(1, 10))
    d.add_tag(ids[0], "VPN")
    d.wait(ids[0], at(1, 11))
    last = d.get(ids[3])
    eq((last.tags, last.status, d.get(ids[0]).status, d.get(ids[0]).merged_into), (["vpn"], "waiting", "merged", ids[1]))
    d.resolve(ids[1], at(1, 12))
    eq(last.status, "resolved")


@check("まとめ先の優先度と期限")
def _():
    d = desk()
    a = new(d, at(1, 9), "high")
    b = new(d, at(1, 10), "low")
    d.merge(a.id, b.id, at(1, 11))
    eq((b.priority, b.response_due, b.resolve_due), ("high", at(1, 10), at(1, 17)))
    raises(mod().BadState, lambda: d.merge(a.id, b.id, at(1, 12)))


@check("VIP と優先度の変更")
def _():
    d = desk()
    eq((new(d, customer="v1").priority, new(d, customer="v1", priority="high").priority), ("high", "high"))
    t = new(d, at(1, 9), "normal")
    d.wait(t.id, at(1, 10))
    d.resume(t.id, at(1, 12))
    d.set_priority(t.id, "high", at(1, 13))
    eq((t.response_due, t.resolve_due), (at(1, 10), at(2, 10)))


@check("超過の知らせと再開")
def _():
    d = desk()
    t = new(d, at(1, 9), "high")
    eq((d.escalate(at(1, 10)), d.escalate(at(1, 10, 1)), d.escalate(at(1, 18))), ([], [t.id], []))
    d.agent_reply(t.id, "a", "確認します", at(1, 11))
    d.resolve(t.id, at(1, 12))
    d.customer_reply(t.id, "直っていません", at(5, 17))
    eq((t.status, t.resolve_due, t.responded_at), ("open", at(8, 16), at(1, 11)))


@check("保存と読み込み")
def _():
    d = desk()
    a, b = new(d), new(d)
    d.merge(a.id, b.id, at(1, 10))
    e = mod().Desk.import_json(d.export_json())
    eq((e.workload(), new(e).assignee, e.get(a.id).merged_into), ({"a": 0, "b": 1, "c": 0}, "c", b.id))


def _alarm(*_):
    raise TimeoutError("時間切れ")


def _main():
    real = sys.stdout
    lines, ok = [], True
    sys.stdout = sys.stderr = io.StringIO()
    signal.signal(signal.SIGALRM, _alarm)
    for name, fn in _CHECKS:
        signal.alarm(8)
        try:
            fn()
            lines.append(f"CHECK ok {name}")
        except BaseException as e:
            ok = False
            why = f"{type(e).__name__}: {e}".replace("\n", " ")[:90]
            lines.append(f"CHECK ng {name}: {why}")
        finally:
            signal.alarm(0)
    lines.append("ALL_OK" if ok else "SOME_NG")
    real.write("\n" + "\n".join(lines) + "\n")
    real.flush()
    os._exit(0 if ok else 1)


_main()
