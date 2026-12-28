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

from datetime import date as D, timedelta


def make(copies=1, price=1000):
    import library
    lib = library.Library()
    lib.add_book("B1", "本1", price, copies)
    lib.add_book("B2", "本2", 1000, 3)
    lib.add_book("B3", "本3", 1000, 3)
    for i in ("m1", "m2", "m3", "m4"):
        lib.add_member(i, i)
    lib.add_member("k1", "こども", "child")
    return lib


def refused(fn):
    import library
    raises(library.LibraryError, fn)


# 2026-06-02 は火曜。貸出期限は 06-16(火)
T = D(2026, 6, 2)


@check("小文字の会員番号で予約して取り置きから借りる")
def _():
    lib = make()
    lib.lend("m1", "B1", T)
    lib.reserve(" m2 ", "B1", T)
    lib.return_book("m1", "B1", D(2026, 6, 3))
    eq(lib.member_summary("M2", D(2026, 6, 3))["ready"], ["B1"])
    lib.lend("m2", "B1", D(2026, 6, 4))
    eq(lib.queue("B1"), [])


@check("順番の表示")
def _():
    lib = make()
    lib.lend("m1", "B1", T)
    lib.reserve("m2", "B1", T)
    lib.reserve("m3", "B1", T)
    eq([lib.position("m2", "B1"), lib.position("M3", "B1")], [1, 2])
    refused(lambda: lib.reserve("M2", "B1", T))


@check("期限切れの取り置きが並んでいても全部取り消して回す")
def _():
    lib = make(copies=2)
    lib.lend("M1", "B1", T)
    lib.lend("M2", "B1", T)
    lib.reserve("M3", "B1", T)
    lib.reserve("M4", "B1", T)
    lib.reserve("K1", "B1", T)
    lib.return_book("M1", "B1", T)
    lib.return_book("M2", "B1", T)
    eq(lib.expire_holds(D(2026, 6, 11)), 2)
    eq([h.member_id for h in lib.queue("B1")], ["K1"])
    eq(lib.queue("B1")[0].ready_until, D(2026, 6, 18))


@check("取り置きは期限の日までは残る")
def _():
    lib = make()
    lib.lend("M1", "B1", T)
    lib.reserve("M2", "B1", T)
    lib.return_book("M1", "B1", T)
    eq(lib.expire_holds(D(2026, 6, 9)), 0)
    lib.lend("M2", "B1", D(2026, 6, 9))


@check("取り置きを取り消したら次の人へ")
def _():
    lib = make()
    lib.lend("M1", "B1", T)
    lib.reserve("M2", "B1", T)
    lib.reserve("M3", "B1", T)
    lib.return_book("M1", "B1", T)
    lib.cancel("m2", "B1", D(2026, 6, 3))
    eq(lib.member_summary("M3", D(2026, 6, 3))["ready"], ["B1"])
    eq(lib.queue("B1")[0].ready_until, D(2026, 6, 10))


@check("延滞金は開館日だけ数える")
def _():
    lib = make()
    lib.lend("M1", "B1", T)
    lib.add_closed_day(D(2026, 6, 18))
    # 17 19 20 21 23 の5日(18は休館、22は月曜)
    eq(lib.return_book("M1", "B1", D(2026, 6, 23)), 50)


@check("延滞金は本の値段まで")
def _():
    lib = make(price=120)
    lib.lend("M1", "B1", T)
    eq(lib.return_book("M1", "B1", D(2026, 8, 1)), 120)
    eq(lib.balance("M1"), 120)


@check("こどもは延滞金なし")
def _():
    lib = make()
    lib.lend("K1", "B1", T)
    eq(lib.return_book("K1", "B1", D(2026, 8, 1)), 0)


@check("払って500円未満になれば借りられる")
def _():
    lib = make(price=2000)
    lib.lend("M1", "B1", T)
    fine = lib.return_book("M1", "B1", D(2026, 9, 1))
    assert fine >= 500, fine
    refused(lambda: lib.lend("M1", "B2", D(2026, 9, 1)))
    lib.pay("M1", fine - 500)
    refused(lambda: lib.lend("M1", "B2", D(2026, 9, 1)))
    lib.pay("M1", 1)
    eq(lib.member_summary("M1", D(2026, 9, 1))["blocked"], None)
    lib.lend("M1", "B2", D(2026, 9, 1))


@check("延長は今の期限の14日後")
def _():
    lib = make()
    lib.lend("M1", "B1", T)
    eq(lib.renew("M1", "B1", D(2026, 6, 4)), D(2026, 6, 30))
    eq(lib.renew("M1", "B1", D(2026, 6, 5)), D(2026, 7, 14))
    refused(lambda: lib.renew("M1", "B1", D(2026, 6, 6)))


@check("期限が休館日なら次の開館日")
def _():
    lib = make()
    lib.add_closed_day(D(2026, 6, 16))
    eq(lib.lend("M1", "B1", T).due, D(2026, 6, 17))


def activity():
    lib = make(copies=5)
    lib.lend("M1", "B2", D(2026, 5, 31))
    lib.lend("M1", "B1", D(2026, 6, 2))
    lib.lend("M2", "B1", D(2026, 6, 2))
    lib.lend("M2", "B3", D(2026, 6, 3))
    lib.renew("M2", "B3", D(2026, 6, 4))
    lib.renew("M2", "B3", D(2026, 6, 5))
    lib.lend("M3", "B2", D(2026, 6, 30))
    lib.lend("M4", "B3", D(2026, 6, 30))
    lib.lend("M4", "B1", D(2026, 7, 1))
    lib.return_book("M1", "B1", D(2026, 6, 30))
    return lib


@check("月の貸出は末日を含み延長を数えない")
def _():
    eq(activity().monthly_report(2026, 6)["loans"], 5)


@check("人気の本の順番")
def _():
    eq(activity().monthly_report(2026, 6)["popular"], [("B1", 2), ("B3", 2), ("B2", 1)])


@check("返却と延滞金の集計")
def _():
    r = activity().monthly_report(2026, 6)
    # 期限 06-16 の翌日から 06-30 まで14日、うち月曜が2日
    eq((r["returns"], r["fines"]), (1, 120))


@check("12月と書式")
def _():
    lib = make()
    lib.lend("M1", "B1", D(2026, 12, 31))
    eq(lib.monthly_report(2026, 12)["loans"], 1)
    eq(lib.format_report(2026, 12), "2026年12月\n貸出 1件 / 返却 0件\n延滞金 0円\n1. 本1 (1件)")


@check("取り置き分はほかの人に貸さない")
def _():
    lib = make()
    lib.lend("M1", "B1", T)
    lib.reserve("M2", "B1", T)
    lib.return_book("M1", "B1", T)
    refused(lambda: lib.lend("M3", "B1", T))


@check("延滞中の貸出停止")
def _():
    lib = make()
    lib.lend("K1", "B1", T)
    refused(lambda: lib.lend("K1", "B2", D(2026, 6, 17)))
    lib.lend("M1", "B2", T)
    lib.lend("M1", "B3", T)
    refused(lambda: lib.lend("M1", "B2", D(2026, 6, 17)))
    eq(len(lib.open_loans("m1")), 2)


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
