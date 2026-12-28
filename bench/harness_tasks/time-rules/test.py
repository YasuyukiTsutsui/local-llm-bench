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

from datetime import date, datetime

# 2026-06-01 は月曜。06-03(水) 06-06(土) 06-09(火)
NOW = datetime(2026, 5, 25, 12)


def mod():
    import booking
    return booking


def studio(holidays=None):
    import holidays as h
    return mod().Studio(h.HOLIDAYS if holidays is None else holidays)


def at(day, hour, minute=0, month=6):
    return datetime(2026, month, day, hour, minute)


def code(want, fn):
    e = raises(mod().BookingError, fn, want)
    eq(e.code, want)


def price(day, h1, h2, room="A", member=False, now=NOW, month=6):
    f = lambda h: at(day, int(h), 30 if h % 1 else 0, month)
    return studio().quote(room, f(h1), f(h2), now, member)


@check("平日の昼と夜")
def _():
    eq([price(3, 9, 11), price(3, 17, 19), price(3, 17.5, 18.5, "B"), price(3, 20, 22, "B")], [4000, 4500, 3375, 7500])


@check("土日祝")
def _():
    eq([price(6, 9, 11), price(7, 17, 19, "B"), price(20, 19, 20, month=7)], [6000, 9000, 3000])


@check("長時間割引と会員割引")
def _():
    eq([price(3, 9, 14), price(3, 9, 13.5), price(3, 9, 14, member=True), price(6, 9, 14, member=True)], [9000, 9000, 8100, 13500])
    eq(price(3, 15.5, 21, "B", True), 15187)


@check("当日の追加料金")
def _():
    now = at(3, 8)
    eq([price(3, 9, 11, now=now), price(3, 9, 14, member=True, now=now)], [4500, 8600])


@check("火曜と祝日の振替休館")
def _():
    s = studio()
    closed = [(6, 9), (5, 7), (9, 24), (11, 4), (6, 2), (12, 29), (12, 31)]
    opened = [(6, 10), (5, 5), (5, 6), (5, 8), (9, 22), (9, 23), (9, 25), (11, 3), (11, 5), (12, 28)]
    eq([d for d in closed if not s.is_closed(date(2026, *d))], [], "休館のはず")
    eq([d for d in opened if s.is_closed(date(2026, *d))], [], "開館のはず")
    eq([s.is_closed(date(2027, 1, 3)), s.is_closed(date(2027, 1, 4))], [True, False])


@check("渡した祝日を使う")
def _():
    s = studio({date(2026, 6, 9)})
    eq([s.is_closed(date(2026, 6, 9)), s.is_closed(date(2026, 6, 10)), s.is_closed(date(2026, 5, 7))], [False, True, False])
    eq(s.quote("A", at(9, 10), at(9, 11), NOW), 3000)


@check("時間の誤り")
def _():
    code("E_ROOM", lambda: price(3, 9, 11, "C"))
    code("E_UNIT", lambda: studio().quote("A", at(3, 9, 15), at(3, 11), NOW))
    code("E_HOURS", lambda: price(3, 8.5, 10))
    code("E_HOURS", lambda: price(3, 21, 22.5))
    code("E_HOURS", lambda: price(3, 11, 11))
    code("E_HOURS", lambda: studio().quote("A", at(3, 21), at(4, 10), NOW))
    code("E_CLOSED", lambda: price(9, 9, 9.5))
    code("E_LENGTH", lambda: price(3, 9, 9.5))
    code("E_LENGTH", lambda: price(3, 9, 17.5))
    eq(price(3, 9, 17), 14400)


@check("過去と60日")
def _():
    code("E_PAST", lambda: price(3, 9, 11, now=at(3, 9)))
    eq(price(24, 9, 10, month=7, now=at(25, 23, month=5)), 2000)
    code("E_TOO_EARLY", lambda: price(25, 9, 10, month=7, now=at(25, 23, month=5)))


@check("清掃の時間")
def _():
    s = studio()
    s.book("u1", "A", at(3, 12), at(3, 14), NOW)
    code("E_OVERLAP", lambda: s.book("u2", "A", at(3, 14), at(3, 15), NOW))
    code("E_OVERLAP", lambda: s.book("u2", "A", at(3, 10), at(3, 12), NOW))
    s.book("u2", "A", at(3, 14, 30), at(3, 15, 30), NOW)
    s.book("u3", "A", at(3, 10), at(3, 11, 30), NOW)
    s.book("u4", "B", at(3, 12), at(3, 14), NOW)


@check("これからの予約は3件まで")
def _():
    s = studio()
    ids = [s.book("u", "A", at(d, 9), at(d, 10), NOW).id for d in (3, 4, 5)]
    code("E_LIMIT", lambda: s.book("u", "A", at(8, 9), at(8, 10), NOW))
    s.book("v", "A", at(8, 9), at(8, 10), NOW)
    s.book("u", "B", at(8, 9), at(8, 10), at(3, 10))
    s.cancel(ids[1], at(3, 10))
    s.book("u", "B", at(10, 9), at(10, 10), at(3, 10))


def cancel_fee(days_before, member=False, booked=NOW, room="B", h2=15):
    s = studio()
    b = s.book("u", room, at(17, 9), at(17, h2), booked, member)
    return s.cancel(b.id, at(17 - days_before, 8))


@check("キャンセル料の日数")
def _():
    # B を 9-15 時: 18000 の1割引き = 16200
    eq([cancel_fee(d) for d in (8, 7, 3, 2, 1, 0)], [0, 4800, 4800, 8100, 8100, 16200])


@check("会員と予約当日の取り消し")
def _():
    eq([cancel_fee(d, True) for d in (7, 3, 2, 0)], [0, 0, 7200, 14500])
    eq(cancel_fee(3, booked=at(14, 7)), 0)
    eq(cancel_fee(2, booked=at(15, 7)), 8100)


@check("当日追加料はキャンセル料に含めない")
def _():
    s = studio()
    b = s.book("u", "A", at(3, 10), at(3, 12), at(3, 8))
    eq(b.price, 4500)
    eq(s.cancel(b.id, at(3, 9)), 4000)


@check("取り消しの誤りと後始末")
def _():
    s = studio()
    b = s.book("u", "A", at(3, 10), at(3, 12), NOW)
    code("E_NOT_FOUND", lambda: s.cancel(99, NOW))
    code("E_STARTED", lambda: s.cancel(b.id, at(3, 10)))
    s.cancel(b.id, NOW)
    eq(s.bookings[b.id].status, "cancelled")
    code("E_NOT_FOUND", lambda: s.cancel(b.id, NOW))
    s.book("v", "A", at(3, 10), at(3, 12), NOW)


@check("日時の変更")
def _():
    s = studio()
    b = s.book("u", "A", at(10, 10), at(10, 12), NOW)
    s.book("u", "A", at(11, 10), at(11, 12), NOW)
    s.book("u", "A", at(12, 10), at(12, 12), NOW)
    r = s.reschedule(b.id, at(10, 11), at(10, 13), at(7, 23))
    eq((r.id, r.start, r.end, r.price), (b.id, at(10, 11), at(10, 13), 4000))
    code("E_ALREADY", lambda: s.reschedule(b.id, at(10, 14), at(10, 16), at(7, 23)))


@check("変更の期限と失敗")
def _():
    s = studio()
    b = s.book("u", "A", at(10, 10), at(10, 12), NOW)
    s.book("v", "A", at(11, 10), at(11, 12), NOW)
    code("E_TOO_LATE", lambda: s.reschedule(b.id, at(12, 10), at(12, 12), at(8, 9)))
    code("E_OVERLAP", lambda: s.reschedule(b.id, at(11, 12), at(11, 13), NOW))
    code("E_CLOSED", lambda: s.reschedule(b.id, at(9, 10), at(9, 12), NOW))
    eq((s.bookings[b.id].start, s.bookings[b.id].price), (at(10, 10), 4000))
    eq(s.reschedule(b.id, at(13, 10), at(13, 12), NOW).price, 6000)
    code("E_STARTED", lambda: s.reschedule(b.id, at(17, 10), at(17, 12), at(13, 10)))


@check("当日への変更と取り消し")
def _():
    s = studio()
    b = s.book("u", "A", at(10, 10), at(10, 12), NOW)
    eq(s.reschedule(b.id, at(5, 15), at(5, 17), at(5, 9)).price, 4500)
    eq(s.cancel(b.id, at(5, 10)), 4000)


@check("予約した日は変更しても同じ")
def _():
    s = studio()
    b = s.book("u", "A", at(17, 10), at(17, 12), NOW)
    s.reschedule(b.id, at(12, 10), at(12, 12), at(8, 9))
    eq(s.cancel(b.id, at(8, 10)), 1200)


@check("誤りの順番")
def _():
    s = studio()
    code("E_ROOM", lambda: s.quote("C", at(9, 8, 15), at(9, 9), NOW))
    code("E_UNIT", lambda: s.quote("A", at(9, 8, 15), at(9, 9), NOW))
    code("E_HOURS", lambda: s.quote("A", at(9, 8), at(9, 9), NOW))
    code("E_CLOSED", lambda: s.quote("A", at(9, 9), at(9, 9, 30), at(20, 0)))
    code("E_LENGTH", lambda: s.quote("A", at(3, 9), at(3, 9, 30), at(20, 0)))
    for d in (3, 4, 5):
        s.book("u", "A", at(d, 9), at(d, 10), NOW)
    code("E_OVERLAP", lambda: s.book("u", "A", at(3, 9), at(3, 10), NOW))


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
