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

def shop():
    import shop.loader, shop.order, shop.invoice, shop.models, shop.cli, shop.discounts, shop.settings
    import shop as s
    return s


def order(items, rank="none", coupons=(), oid="T"):
    from shop.models import Order
    return Order(oid, "客", rank, tuple(items), tuple(coupons))


def price(items, rank="none", coupons=()):
    s = shop()
    return s.price_order(order(items, rank, coupons), s.load_catalog("/w/data"))


@check("ランク割引が注文をまたいで増えない")
def _():
    got = [price([("B01", 1)], "gold", ("SUMMER",))["lines"][0].rate]
    got += [price([("B01", 1)], "gold")["lines"][0].rate for _ in range(3)]
    eq(got, [17, 7, 7, 7])


@check("クーポンはその注文だけ")
def _():
    a = price([("B01", 1)], "none", ("STAFF",))["lines"][0].rate
    b = price([("B01", 1)], "none")["lines"][0].rate
    c = price([("B01", 1)], "silver", ("WELCOME",))["lines"][0].rate
    d = price([("B01", 1)], "silver")["lines"][0].rate
    eq([a, b, c, d], [25, 0, 8, 3])


@check("割引の上限30%")
def _():
    eq(price([("B01", 1)], "gold", ("STAFF", "SUMMER"))["lines"][0].rate, 30)


@check("価格改定しても税区分は商品表のまま")
def _():
    cat = shop().load_catalog("/w/data")
    eq((cat["A02"].price, cat["A02"].tax_class), (3200, "reduced"))
    eq((cat["B02"].price, cat["B02"].tax_class), (700, "standard"))


@check("米は8%")
def _():
    eq(price([("A02", 1)])["taxes"], {8: 256})


@check("行の金額は正しく切り捨てる")
def _():
    s = shop()
    from shop.models import Product
    bad = []
    for rank, coupons, rate in (("none", (), 0), ("silver", (), 3), ("gold", (), 7), ("none", ("SUMMER",), 10), ("gold", ("SUMMER",), 17), ("none", ("STAFF", "SUMMER"), 30)):
        for p in range(10, 4001, 10):
            cat = {"X": Product("X", "x", p, "standard")}
            got = s.price_order(order([("X", 3)], rank, coupons), cat)["lines"][0].amount
            if got != p * 3 * (100 - rate) // 100:
                bad.append((p, rate, got))
    eq(bad[:3], [])


@check("消費税は税率ごとの合計に掛ける")
def _():
    r = price([("A01", 1), ("A01", 1), ("A01", 1), ("B01", 1)], "gold")
    eq([l.amount for l in r["lines"]], [139, 139, 139, 1116])
    eq(r["taxes"], {8: 33, 10: 111})
    eq((r["subtotal"], r["total"]), (1533, 1677))


@check("同じ区分の複数商品もまとめて計算")
def _():
    r = price([("A01", 1), ("C01", 1)], "gold")
    eq(([l.amount for l in r["lines"]], r["taxes"]), ([139, 1302], {8: 115}))


@check("数量の誤りはValueError")
def _():
    raises(ValueError, lambda: price([("B01", 0)]))


@check("請求書の表示")
def _():
    s = shop()
    text = s.render_invoice(price([("A02", 2), ("B02", 1)], "silver"))
    eq(text, "請求書 T  客 様\n  米 5kg※ 3,200円 x 2 (3%引) = 6,208円\n  タオル 700円 x 1 (3%引) = 679円\n小計 6,887円\n消費税(8%) 496円\n消費税(10%) 67円\nお支払い 7,450円")


@check("注文ファイル全体の出力")
def _():
    from contextlib import redirect_stdout
    s = shop()
    buf = io.StringIO()
    with redirect_stdout(buf):
        eq(s.cli.main(["/w/data/orders.json"]), 0)
    totals = [l for l in buf.getvalue().splitlines() if l.startswith(("お支払い", "消費税"))]
    eq(totals, ["消費税(8%) 66円", "消費税(10%) 111円", "お支払い 2,130円", "消費税(8%) 222円", "お支払い 3,006円", "消費税(8%) 115円", "お支払い 1,556円"])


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
