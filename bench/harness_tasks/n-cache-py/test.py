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

class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def new(capacity=3, **kw):
    import cache
    clock = Clock()
    return cache.Cache(capacity, clock, **kw), clock


def logged(capacity=3):
    log = []
    c, clock = new(capacity, on_evict=lambda *a: log.append(a))
    return c, clock, log


@check("古く使ったものから追い出す")
def _():
    c, _ = new()
    for k in "abc":
        c.put(k, k.upper())
    eq(c.get("a"), "A")
    c.put("d", 4)
    eq(c.keys(), ["c", "a", "d"])


@check("偽の値も当たり")
def _():
    c, _ = new()
    for k, v in (("a", 0), ("b", None), ("c", "")):
        c.put(k, v)
    eq([c.get("a", "d"), c.get("b", "d"), c.get("c", "d"), c.get("z", "d")], [0, None, "", "d"])
    eq([c.stats()["hits"], c.stats()["misses"]], [3, 1])


@check("期限の境目")
def _():
    c, clock = new()
    c.put("a", 1, ttl=10)
    clock.t += 9.5
    eq(c.get("a"), 1)
    clock.t += 0.5
    eq(c.get("a"), None)
    for bad in (0, -1):
        raises(ValueError, lambda: c.put("b", 1, ttl=bad))
    eq(len(c), 0)


@check("期限切れはどこからも見えない")
def _():
    c, clock = new()
    c.put("a", 1, ttl=1)
    c.put("b", 2, ttl=5)
    c.put("c", 3)
    clock.t += 2
    eq(("a" in c, len(c), c.keys(), c.delete("a")), (False, 2, ["b", "c"], False))
    clock.t += 10
    eq((c.stats()["size"], c.stats()["expirations"]), (1, 2))


@check("期限切れを先に空ける")
def _():
    c, clock, log = logged(2)
    c.put("low", 1)
    c.put("high", 2, ttl=1, priority=9)
    clock.t += 1
    c.put("new", 3)
    eq(c.keys(), ["low", "new"])
    eq(log, [("high", 2, "expired")])


@check("優先度の低い順")
def _():
    c, _, log = logged(3)
    c.put("a", 1, priority=5)
    c.put("b", 2, priority=1)
    c.put("c", 3, priority=1)
    c.get("b")
    c.put("d", 4, priority=-1)
    eq(c.keys(), ["d", "b", "a"])
    eq(log, [("c", 3, "capacity")])
    c.put("e", 5)
    eq(c.keys(), ["e", "b", "a"])


@check("大きさと複数の追い出し")
def _():
    c, _, log = logged(5)
    for k in "abcde":
        c.put(k, k)
    c.put("x", "X", size=3)
    eq([a[0] for a in log], ["a", "b", "c"])
    eq((len(c), c.stats()["size"], c.stats()["evictions"]), (3, 5, 3))


@check("置き換えの大きさと既定値")
def _():
    c, clock, log = logged(4)
    c.put("a", 1, size=2, ttl=1, priority=5)
    c.put("b", 2, size=2)
    c.put("a", 10, size=2)
    eq((c.stats()["size"], log, c.keys()), (4, [], ["b", "a"]))
    clock.t += 5
    eq(c.get("a"), 10)
    c.put("a", 11)
    eq(c.stats()["size"], 3)


@check("大きすぎる put は何も変えない")
def _():
    c, _, log = logged(3)
    c.put("a", 1)
    c.put("b", 2)
    for bad in (4, 0, 1.5):
        raises(ValueError, lambda: c.put("a", 9, size=bad))
    eq((c.keys(), c.get("a"), c.stats()["size"], log), (["a", "b"], 1, 2, []))


@check("capacity の誤り")
def _():
    import cache
    for bad in (0, -1, 2.0):
        raises(ValueError, lambda: cache.Cache(bad))
    c, _ = new()
    c.put("a", 1)
    raises(ValueError, lambda: c.resize(0))
    eq(c.get("a"), 1)


@check("順番を変えない操作")
def _():
    c, _ = new(2)
    c.put("a", 1)
    c.put("b", 2)
    eq(("a" in c, c.touch("a", 100), len(c), c.keys()), (True, True, 2, ["a", "b"]))
    c.put("c", 3)
    eq(c.keys(), ["b", "c"])


@check("delete と通知")
def _():
    c, _, log = logged()
    c.put("a", 1, size=2)
    eq((c.delete("a"), c.delete("a"), c.stats()["size"], log), (True, False, 0, []))
    c.put("b", 1, size=3)
    eq((c.keys(), c.stats()["evictions"]), (["b"], 0))


@check("touch")
def _():
    c, clock = new()
    c.put("a", 1, ttl=5)
    c.put("b", 2, ttl=5)
    clock.t += 4
    eq(c.touch("a", 5), True)
    raises(ValueError, lambda: c.touch("a", 0))
    eq(c.touch("b", None), True)
    clock.t += 4
    eq((c.get("a"), c.get("b")), (1, 2))
    clock.t += 1
    eq((c.touch("a", 5), c.touch("zz", 5), c.get("a"), c.get("b")), (False, False, None, 2))


@check("get_or_load")
def _():
    c, clock = new(2)
    calls = []

    def load():
        calls.append(1)
        clock.t += 3
        return "v"

    eq((c.get_or_load("a", load, ttl=5), len(calls)), ("v", 1))
    clock.t += 4
    eq((c.get_or_load("a", load, ttl=5), len(calls)), ("v", 1))
    c.put("b", 2)
    c.get_or_load("a", load)
    c.put("c", 3)
    eq(c.keys(), ["a", "c"])
    eq([c.stats()["hits"], c.stats()["misses"]], [2, 1])


@check("loader の失敗")
def _():
    c, _ = new(1)
    c.put("a", 1)

    def bad():
        raise KeyError("x")

    raises(KeyError, lambda: c.get_or_load("b", bad))
    eq((c.keys(), c.stats()["misses"], c.stats()["evictions"]), (["a"], 1, 0))


@check("resize の順番")
def _():
    c, _, log = logged(10)
    c.put("big", 1, size=5, priority=9)
    c.put("a", 2, size=2)
    c.put("b", 3, size=2, priority=1)
    c.resize(3)
    eq([x[0] for x in log], ["big", "a"])
    eq((c.keys(), c.stats()["size"]), (["b"], 2))
    c.resize(10)
    c.put("z", 1, size=8)
    eq(len(c), 2)


@check("通知は取り除いたあと")
def _():
    seen = []
    c, _ = new(1, on_evict=lambda k, v, r: seen.append((k, k in c, len(c))))
    c.put("a", 1)
    c.put("b", 2)
    eq(seen[0][:2], ("a", False))


@check("purge と統計の形")
def _():
    c, clock, log = logged()
    c.put("a", 1, ttl=1)
    c.put("b", 2, ttl=1)
    c.put("c", 3, ttl=9)
    clock.t += 1
    eq((c.purge(), c.purge()), (2, 0))
    eq(sorted(log), [("a", 1, "expired"), ("b", 2, "expired")])
    eq(c.stats(), {"hits": 0, "misses": 0, "evictions": 0, "expirations": 2, "size": 1})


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
