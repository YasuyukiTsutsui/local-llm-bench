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

ACC = {"100": "asset", "110": "asset", "200": "liability", "300": "equity", "400": "revenue", "410": "revenue", "500": "expense", "510": "expense"}


def mod():
    import ledger
    return ledger


def new():
    return mod().Ledger(dict(ACC))


def code(want, fn):
    e = raises(mod().LedgerError, fn, want)
    eq(e.code, want)


def two(led, date, d, c, n, memo=""):
    return led.post(date, [(d, "D", n), (c, "C", n)], memo)


@check("記帳と残高の符号")
def _():
    a = new()
    eq([two(a, "2026-01-05", "100", "300", 1000), two(a, "2026-01-06", "500", "200", 300)], [1, 2])
    eq([a.balance("100"), a.balance("300"), a.balance("500"), a.balance("200"), a.balance("400")], [1000, 1000, 300, 300, 0])
    two(a, "2026-01-07", "200", "100", 1400)
    eq([a.balance("100"), a.balance("200")], [-400, -1100])


@check("日付と行数の誤り")
def _():
    a = new()
    for d in ("2026-02-30", "2026-1-05", "20260105", "2026/01/05", None):
        code("E_DATE", lambda: two(a, d, "100", "300", 1))
    code("E_LINES", lambda: a.post("2026-01-05", [("100", "D", 1)]))
    code("E_DATE", lambda: a.post("x", []))


@check("行の誤り")
def _():
    a = new()
    code("E_ACCOUNT", lambda: a.post("2026-01-05", [("999", "X", 0), ("100", "C", 1)]))
    code("E_SIDE", lambda: a.post("2026-01-05", [("100", "X", 0), ("300", "C", 1)]))
    for n in (0, -5, 1.0, True, "3"):
        code("E_AMOUNT", lambda: a.post("2026-01-05", [("100", "D", n), ("300", "C", n)]))
    code("E_ACCOUNT", lambda: a.post("2026-01-05", [("100", "D", 1), ("999", "C", 1)]))


@check("同じ勘定と貸借の不一致")
def _():
    a = new()
    code("E_SAME", lambda: a.post("2026-01-05", [("100", "D", 5), ("100", "C", 3)]))
    two(a, "2026-01-05", "100", "300", 1)
    code("E_UNBALANCED", lambda: a.post("2026-01-05", [("100", "D", 5), ("300", "C", 3)]))
    eq(a.post("2026-01-05", [("100", "D", 2), ("100", "D", 3), ("300", "C", 5)]), 2)


@check("失敗は番号を使わない")
def _():
    a = new()
    code("E_UNBALANCED", lambda: a.post("2026-01-05", [("100", "D", 5), ("300", "C", 3)]))
    code("E_ACCOUNT", lambda: two(a, "2026-01-05", "999", "300", 1))
    eq(two(a, "2026-01-05", "100", "300", 1), 1)
    eq(a.balance("100"), 1)


@check("渡した行と戻り値は別物")
def _():
    a = new()
    lines = [("100", "D", 10), ("300", "C", 10)]
    i = a.post("2026-01-05", lines, "元手")
    lines.append(("100", "D", 99))
    e = a.entry(i)
    e["lines"].clear()
    e["memo"] = "x"
    eq(a.entry(i), {"id": 1, "date": "2026-01-05", "memo": "元手", "lines": [("100", "D", 10), ("300", "C", 10)], "kind": "normal", "reverses": None})
    eq(a.balance("100"), 10)
    code("E_NOT_FOUND", lambda: a.entry(2))


@check("取消仕訳の中身")
def _():
    a = new()
    two(a, "2026-01-05", "100", "400", 700, "売上")
    i = a.reverse(1, "2026-01-05")
    eq(a.entry(i), {"id": 2, "date": "2026-01-05", "memo": "取消: 売上", "lines": [("100", "C", 700), ("400", "D", 700)], "kind": "reversal", "reverses": 1})
    eq([a.balance("100"), a.balance("400"), a.entry(1)["kind"]], [0, 0, "normal"])


@check("取消の誤り")
def _():
    a = new()
    two(a, "2026-01-05", "100", "400", 700)
    code("E_NOT_FOUND", lambda: a.reverse(9, "bad"))
    code("E_DATE", lambda: a.reverse(1, "2026-01-04"))
    code("E_DATE", lambda: a.reverse(1, "2026-13-01"))
    a.reverse(1, "2026-01-06")
    code("E_REVERSED", lambda: a.reverse(1, "2026-01-01"))
    code("E_KIND", lambda: a.reverse(2, "2026-01-07"))


@check("日付を指定した残高と試算表")
def _():
    a = new()
    two(a, "2026-01-20", "500", "100", 40)
    two(a, "2026-01-05", "100", "300", 100)
    eq([a.balance("100", "2026-01-04"), a.balance("100", "2026-01-05"), a.balance("100", "2026-01-20")], [0, 100, 60])
    eq(a.trial_balance("2026-01-10"), [("100", 100, 0), ("300", 0, 100)])
    two(a, "2026-01-25", "200", "100", 60)
    eq(a.trial_balance(), [("200", 60, 0), ("300", 0, 100), ("500", 40, 0)])


def month1():
    a = new()
    two(a, "2026-01-05", "100", "400", 1000)
    two(a, "2026-01-10", "100", "410", 200)
    two(a, "2026-01-15", "500", "100", 300)
    return a


@check("締め仕訳の中身")
def _():
    a = month1()
    i = a.close("2026-01", "300")
    eq(i, 4)
    eq(a.entry(i), {"id": 4, "date": "2026-01-31", "memo": "締め: 2026-01", "lines": [("400", "D", 1000), ("410", "D", 200), ("500", "C", 300), ("300", "C", 900)], "kind": "closing", "reverses": None})
    eq([a.balance("400"), a.balance("500"), a.balance("300"), a.balance("400", "2026-01-30")], [0, 0, 900, 1000])
    code("E_KIND", lambda: a.reverse(i, "2026-02-01"))


@check("損失と差額なしの締め")
def _():
    a = new()
    two(a, "2028-02-01", "500", "100", 50)
    eq(a.entry(a.close("2028-02", "300"))["lines"], [("500", "C", 50), ("300", "D", 50)])
    eq(a.entry(2)["date"], "2028-02-29")
    two(a, "2028-03-01", "100", "400", 70)
    two(a, "2028-03-02", "510", "100", 70)
    eq(a.entry(a.close("2028-03", "300"))["lines"], [("400", "D", 70), ("510", "C", 70)])


@check("締めの誤り")
def _():
    a = month1()
    two(a, "2026-02-01", "100", "400", 5)
    code("E_DATE", lambda: a.close("2026-13", "300"))
    code("E_ACCOUNT", lambda: a.close("2026-01", "100"))
    code("E_ACCOUNT", lambda: a.close("2026-01", "999"))
    code("E_ORDER", lambda: a.close("2026-02", "300"))
    a.close("2026-01", "300")
    code("E_CLOSED", lambda: a.close("2026-01", "300"))
    code("E_CLOSED", lambda: a.close("2025-12", "300"))


@check("締めたあとの記帳")
def _():
    a = month1()
    a.close("2026-01", "300")
    code("E_CLOSED", lambda: two(a, "2026-01-31", "100", "300", 1))
    code("E_CLOSED", lambda: two(a, "2025-06-01", "100", "300", 1))
    code("E_UNBALANCED", lambda: a.post("2026-01-31", [("100", "D", 2), ("300", "C", 1)]))
    eq(two(a, "2026-02-01", "100", "300", 1), 5)


@check("仕訳のない月と飛ばした締め")
def _():
    a = new()
    eq(a.close("2026-03", "300"), None)
    code("E_CLOSED", lambda: two(a, "2026-02-10", "100", "300", 1))
    eq(two(a, "2026-05-10", "100", "300", 1), 1)
    code("E_ORDER", lambda: a.close("2026-07", "300"))
    eq(a.close("2026-05", "300"), None)


@check("締めた月の仕訳を翌月に取り消す")
def _():
    a = month1()
    a.close("2026-01", "300")
    code("E_CLOSED", lambda: a.reverse(1, "2026-01-31"))
    a.reverse(1, "2026-02-03")
    eq([a.balance("400"), a.balance("100")], [-1000, -100])
    eq([a.income("2026-01"), a.income("2026-02")], [900, -1000])


@check("マイナスの残高の締め")
def _():
    a = month1()
    a.close("2026-01", "300")
    a.reverse(1, "2026-02-03")
    eq(a.entry(a.close("2026-02", "300"))["lines"], [("400", "C", 1000), ("300", "D", 1000)])
    eq([a.balance("400"), a.balance("300")], [0, -100])


@check("利益")
def _():
    a = month1()
    two(a, "2026-02-01", "100", "300", 500)
    eq([a.income("2026-01"), a.income("2026-02"), a.income("2026-03")], [900, 0, 0])
    a.close("2026-01", "300")
    eq(a.income("2026-01"), 900)
    code("E_DATE", lambda: a.income("2026-1"))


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
