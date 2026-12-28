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

def mod():
    import stock
    return stock


def new():
    return mod().Warehouse()


def code(want, fn):
    e = raises(mod().StockError, fn, want)
    eq(e.code, want)


def D(day, month=5):
    return f"2026-{month:02}-{day:02}"


def two():
    w = new()
    w.receive("tea", 5, D(10))
    w.receive("tea", 5, D(1))
    return w


@check("古い順は入庫日の順")
def _():
    w = two()
    w.receive("tea", 5, D(1))
    eq(w.reserve("o1", "tea", 12, D(20)), [(2, 5), (3, 5), (1, 2)])
    eq((w.available("tea", D(20)), w.on_hand("tea")), (3, 15))


@check("入庫日より前は使えない")
def _():
    w = two()
    eq([w.available("tea", D(1, 4)), w.available("tea", D(1)), w.available("tea", D(9)), w.available("tea", D(10)), w.available("x", D(10))], [0, 5, 5, 10, 0])
    code("E_SHORT", lambda: w.reserve("o", "tea", 6, D(9)))


@check("期限の当日は使える")
def _():
    w = new()
    w.receive("m", 3, D(1), D(10))
    w.receive("m", 3, D(2))
    eq((w.available("m", D(10)), w.available("m", D(11))), (6, 3))
    eq(w.reserve("o", "m", 4, D(10)), [(1, 3), (2, 1)])


@check("数と日付の誤り")
def _():
    w = two()
    for bad in (0, -1, 1.0, True):
        code("E_QTY", lambda: w.receive("tea", bad, D(1)))
        code("E_QTY", lambda: w.reserve("o", "tea", bad, "x"))
    code("E_DATE", lambda: w.receive("tea", 1, "2026-02-30"))
    code("E_DATE", lambda: w.receive("tea", 1, D(5), D(4)))
    code("E_DATE", lambda: w.reserve("o", "tea", 1, "5/1"))
    code("E_DATE", lambda: w.available("tea", "2026-5-1"))
    eq(w.receive("tea", 1, D(5), D(5)), 3)


@check("一部だけの引当はしない")
def _():
    w = two()
    code("E_SHORT", lambda: w.reserve("o", "tea", 11, D(20)))
    eq((w.available("tea", D(20)), w.reserved("o")), (10, {}))


@check("二重の引当")
def _():
    w = two()
    w.receive("cup", 2, D(1))
    w.reserve("o", "tea", 1, D(20))
    code("E_DUPLICATE", lambda: w.reserve("o", "tea", 100, D(20)))
    w.reserve("o", "cup", 2, D(20))
    w.reserve("p", "tea", 1, D(20))
    eq(w.reserved("o"), {"tea": 1, "cup": 2})


@check("分けて出荷")
def _():
    w = two()
    w.reserve("o", "tea", 8, D(20))
    eq(w.ship("o", "tea", D(20), 3), [(2, 3)])
    eq(w.ship("o", "tea", D(20), 3), [(2, 2), (1, 1)])
    eq((w.reserved("o"), w.on_hand("tea"), w.available("tea", D(20))), ({"tea": 2}, 4, 2))
    eq(w.ship("o", "tea", D(20)), [(1, 2)])
    eq(w.reserved("o"), {})


@check("出荷の誤り")
def _():
    w = two()
    code("E_NOT_FOUND", lambda: w.ship("o", "tea", D(20), 1))
    w.reserve("o", "tea", 2, D(20))
    code("E_QTY", lambda: w.ship("o", "tea", D(20), 3))
    code("E_QTY", lambda: w.ship("o", "tea", D(20), 0))
    code("E_NOT_FOUND", lambda: w.ship("o", "cup", D(20)))
    eq((w.reserved("o"), w.on_hand("tea")), ({"tea": 2}, 10))


@check("出荷しきった引当はまた作れる")
def _():
    w = two()
    w.reserve("o", "tea", 2, D(20))
    w.ship("o", "tea", D(20))
    code("E_NOT_FOUND", lambda: w.ship("o", "tea", D(20)))
    code("E_NOT_FOUND", lambda: w.cancel("o"))
    eq(w.reserve("o", "tea", 4, D(20)), [(2, 3), (1, 1)])


@check("取消")
def _():
    w = two()
    w.receive("cup", 5, D(1))
    w.reserve("o", "tea", 6, D(20))
    w.reserve("o", "cup", 2, D(20))
    w.ship("o", "tea", D(20), 2)
    eq(w.cancel("o", "tea"), 4)
    eq((w.available("tea", D(20)), w.reserved("o")), (8, {"cup": 2}))
    code("E_NOT_FOUND", lambda: w.cancel("o", "tea"))
    w.reserve("o", "tea", 1, D(20))
    eq((w.cancel("o"), w.reserved("o")), (3, {}))


def aging():
    w = new()
    w.receive("m", 5, D(1), D(10))
    w.receive("m", 5, D(2), D(30))
    w.receive("m", 5, D(3))
    return w


@check("期限切れの引き当て直し")
def _():
    w = aging()
    eq(w.reserve("o", "m", 7, D(5)), [(1, 5), (2, 2)])
    eq(w.ship("o", "m", D(11), 4), [(2, 4)])
    eq((w.reserved("o"), w.available("m", D(11)), w.on_hand("m")), ({"m": 3}, 3, 11))
    eq(w.ship("o", "m", D(11)), [(2, 1), (3, 2)])


@check("引き当て直せないと何も変えない")
def _():
    w = aging()
    w.reserve("o", "m", 5, D(5))
    w.reserve("p", "m", 8, D(5))
    code("E_SHORT", lambda: w.ship("o", "m", D(11), 1))
    eq((w.reserved("o"), w.on_hand("m"), w.available("m", D(5))), ({"m": 5}, 15, 2))
    eq(w.ship("o", "m", D(10)), [(1, 5)])


@check("他の注文の引当は使わない")
def _():
    w = aging()
    w.reserve("o", "m", 5, D(5))
    w.reserve("p", "m", 5, D(5))
    eq(w.ship("o", "m", D(11)), [(3, 5)])
    eq((w.available("m", D(11)), w.ship("p", "m", D(11))), (0, [(2, 5)]))


@check("廃棄は空きだけ")
def _():
    w = aging()
    w.receive("n", 2, D(1), D(2))
    w.reserve("o", "m", 2, D(5))
    eq(w.discard_expired(D(10)), [(4, 2)])
    eq(w.discard_expired(D(11)), [(1, 3)])
    eq((w.discard_expired(D(11)), w.on_hand("m"), w.reserved("o")), ([], 12, {"m": 2}))
    w.cancel("o")
    eq(w.discard_expired(D(31)), [(1, 2), (2, 5)])


@check("履歴")
def _():
    w = new()
    w.receive("m", 2, D(2), D(10))
    w.receive("m", 3, D(1))
    w.reserve("o", "m", 4, D(5))
    w.ship("o", "m", D(5))
    w.discard_expired(D(11))
    h = w.history("m")
    eq(h, [("receive", 1, 2, None), ("receive", 2, 3, None), ("ship", 2, 3, "o"), ("ship", 1, 1, "o"), ("discard", 1, 1, None)])
    h.clear()
    eq((len(w.history("m")), w.history("zz")), (5, []))


@check("失敗はロット番号を使わない")
def _():
    w = new()
    code("E_DATE", lambda: w.receive("m", 1, D(2), D(1)))
    code("E_QTY", lambda: w.receive("m", 0, D(2)))
    eq((w.receive("m", 1, D(2)), w.history("m")), (1, [("receive", 1, 1, None)]))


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
