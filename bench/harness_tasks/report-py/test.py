import json
import signal
import sys

sys.path.insert(0, "/w")
CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


def eq(a, b, m):
    assert a == b, f"{m}: 期待 {b!r} / 実際 {a!r}"


P = {"P1": {"name": "pen", "category": "b", "price": 100}, "P2": {"name": "note", "category": "b", "price": 200},
     "P3": {"name": "消しゴム", "category": "a", "price": 50}, "P4": {"name": "超高級万年筆セット限定版", "category": "a", "price": 30000},
     "P5": {"name": "ABCDEFGHIJKLMNOPQ", "category": "a", "price": 1}, "P6": {"name": "one", "category": "b", "price": 1}}


def run(sales, targets="", month="2026-11", products=P, header="date,store,sku,qty,price"):
    from report import build_report
    s = header + "\n" + "".join(x + "\n" for x in sales)
    out = build_report(s, json.dumps(products, ensure_ascii=False), "store,month,target\n" + targets, month)
    assert isinstance(out, str), "文字列でない"
    return out


def sale(store, sku, qty, price="", day="2026-11-05"):
    return f"{day},{store},{sku},{qty},{price}"


def block(out, store):
    lines = out.split("\n")
    assert f"■ {store}" in lines, f"{store} がない"
    i = lines.index(f"■ {store}") + 1
    return lines[i:lines.index("", i)]


def row(lines, label):
    for line in lines:
        t = line.split()
        if t and t[0] == label:
            return t[1:]
    raise AssertionError(f"{label} の行がない")


def stores(out):
    return [x[2:] for x in out.split("\n") if x.startswith("■ ")]


def tail(out):
    return out.rstrip("\n").split("\n")[-1]


@check("基本の出力が全部一致")
def _():
    out = run([sale("A店", "P1", 3), sale("A店", "P3", 2)], "A店,2026-11,1000\n")
    want = ["月次売上レポート 2026-11", "", "■ A店", "[a]", "  消しゴム             2         100   25.0%", "  小計                 2         100   25.0%",
            "[b]", "  pen                  3         300   75.0%", "  小計                 3         300   75.0%",
            "合計                   5         400  100.0%", "目標                           1,000", "達成率                         40.0%", "",
            "総合計                 5         400", "除外: 不正な行 0件 / 不明な商品 0件"]
    eq(out.split("\n"), want + [""], "出力")


@check("長い名前の省略と桁揃え")
def _():
    b = block(run([sale("A", "P4", 1), sale("A", "P5", 1)]), "A")
    eq(b[1], "  超高級万年筆セ…      1      30,000  100.0%", "全角")
    eq(b[2], "  ABCDEFGHIJKLMNO…     1           1    0.0%", "半角")


@check("ちょうど16幅の名前は切らない")
def _():
    p = {"X": {"name": "あいうえおかきく", "category": "c", "price": 10}, "Y": {"name": "a" + "あ" * 8, "category": "c", "price": 5}}
    b = block(run([sale("A", "X", 1), sale("A", "Y", 1)], products=p), "A")
    eq(b[1], "  あいうえおかきく     1          10   66.7%", "16")
    eq(b[2], "  aあああああああ…     1           5   33.3%", "17")


@check("店舗の順")
def _():
    out = run([sale("b", "P1", 2), sale("a", "P1", 2), sale("c", "P1", 5), sale("Z", "P1", 2)])
    eq(stores(out), ["c", "Z", "a", "b"], "順")


@check("分類と商品の順")
def _():
    b = block(run([sale("A", "P6", 200), sale("A", "P2", 1), sale("A", "P1", 3), sale("A", "P3", 1)]), "A")
    eq([x.split()[0] for x in b], ["[a]", "消しゴム", "小計", "[b]", "pen", "note", "one", "小計", "合計", "目標", "達成率"], "順")


@check("単価の上書きと返品の合算")
def _():
    b = block(run([sale("A", "P1", 5), sale("A", "P1", -2, "80"), sale("A", "P1", "1", "0"), sale("A", "P2", 1, " 150 ")]), "A")
    eq(row(b, "pen")[:2], ["4", "340"], "pen")
    eq(row(b, "note")[:2], ["1", "150"], "note")


@check("打ち消しあった商品と分類は出さない")
def _():
    out = run([sale("A", "P3", 2), sale("A", "P3", -2), sale("A", "P1", 1), sale("B", "P1", 1), sale("B", "P1", -1)])
    assert "消しゴム" not in out and "[a]" not in out, "0 の商品か分類が出た"
    eq(stores(out), ["A", "B"], "0 の店も出す")
    eq(row(block(out, "B"), "合計"), ["0", "0", "0.0%"], "B の合計")


@check("数量0でも金額があれば出す")
def _():
    b = block(run([sale("A", "P1", 1, "300"), sale("A", "P1", -1, "100")]), "A")
    eq(row(b, "pen"), ["0", "200", "100.0%"], "pen")


@check("不正な行を数える")
def _():
    rows = [sale("A", "P1", 1), sale("A", "P1", 1, day="2026-11-31"), sale("A", "P1", 1, day="2026/11/05"), sale("A", "P1", 1, day="20261105"),
            sale("", "P1", 1), sale("A", "", 1), sale("A", "P1", "1.5"), sale("A", "P1", ""), sale("A", "P1", 1, "-5"), sale("A", "P1", 1, "abc"),
            sale("A", "P1", "x", day="2025-01-01")]
    out = run(rows)
    eq(tail(out), "除外: 不正な行 10件 / 不明な商品 0件", "件数")
    eq(row(block(out, "A"), "合計")[:2], ["1", "100"], "合計")


@check("不明な商品と他の月")
def _():
    rows = [sale("A", "P1", 1), sale("A", "ZZ", 1), sale("B", "ZZ", 1), sale("A", "ZZ", 1, day="2026-10-31"), sale("C", "P1", 9, day="2025-11-05"), sale("A", "P1", 9, day="2026-12-01")]
    out = run(rows)
    eq(tail(out), "除外: 不正な行 0件 / 不明な商品 2件", "件数")
    eq(stores(out), ["A"], "店舗")
    eq(row(block(out, "A"), "合計")[:2], ["1", "100"], "合計")


@check("比率は四捨五入")
def _():
    b = block(run([sale("A", "P6", 1), sale("A", "P5", 15)]), "A")
    eq(row(b, "one")[-1], "6.3%", "6.25")
    eq(row(b, "ABCDEFGHIJKLMNO…")[-1], "93.8%", "93.75")


@check("店舗の構成比と総合計")
def _():
    out = run([sale("A", "P1", 3), sale("B", "P1", 1)])
    eq(row(block(out, "A"), "合計")[-1], "75.0%", "A")
    eq(row(block(out, "B"), "合計")[-1], "25.0%", "B")
    eq(out.split("\n")[-3], "総合計                 4         400", "総合計")


@check("達成率と目標なし")
def _():
    out = run([sale("A", "P6", 1001), sale("B", "P1", 1)], "A,2026-11,2000\nB,2026-10,500\n")
    eq(row(block(out, "A"), "達成率"), ["50.1%"], "50.05 は切り上げ")
    eq(row(block(out, "A"), "目標"), ["2,000"], "目標")
    eq(row(block(out, "B"), "目標"), ["-"], "別の月の目標")
    eq(row(block(out, "B"), "達成率"), ["-"], "達成率")


@check("目標だけの店")
def _():
    out = run([sale("A", "P1", 1)], "無人店,2026-11,100\n")
    eq(block(out, "無人店"), ["合計                   0           0    0.0%", "目標                             100", "達成率                          0.0%"], "中身")


@check("目標の上書きと不正な目標")
def _():
    out = run([sale("A", "P1", 1), sale("B", "P1", 1)], "A,2026-11,100\nA,2026-11,400\nB,2026-11,100\nB,2026-11,\nC,2026-11,0\nD,2026-11,abc\n")
    eq(row(block(out, "A"), "目標"), ["400"], "後の行")
    eq(row(block(out, "B"), "目標"), ["-"], "後の行が空")
    eq(stores(out), ["A", "B"], "目標なしの店は出ない")


@check("合計が0以下のときの比率とマイナスの書式")
def _():
    out = run([sale("A", "P2", -6), sale("A", "P1", 1)], "A,2026-11,2000\n")
    b = block(out, "A")
    eq(row(b, "note"), ["-6", "-1,200", "-"], "note")
    eq(row(b, "合計"), ["-5", "-1,100", "-"], "合計")
    eq(row(b, "達成率"), ["-55.0%"], "達成率")


@check("マイナスの比率と -0.0")
def _():
    b = block(run([sale("A", "P4", 1), sale("A", "P6", -1)]), "A")
    eq(row(b, "one"), ["-1", "-1", "0.0%"], "-0.0")
    b = block(run([sale("A", "P1", 17), sale("A", "P6", -100)]), "A")
    eq(row(b, "one")[-1], "-6.3%", "-6.25")


@check("大きい数のカンマ")
def _():
    out = run([sale("A", "P6", 1234567)])
    eq(row(block(out, "A"), "one")[:2], ["1,234,567", "1,234,567"], "数量と金額")


@check("列の順と引用符と空白")
def _():
    out = run(['"東口, 2号店", 2 ,P1,2026-11-05,', 'x, 1,"P1", 2026-11-06 ,"70"'], header="store,qty,sku,date,price")
    eq(stores(out), ["東口, 2号店", "x"], "店舗")
    eq(row(block(out, "x"), "pen")[:2], ["1", "70"], "x")


@check("何もないとき")
def _():
    eq(run([]), "月次売上レポート 2026-11\n\n総合計                 0           0\n除外: 不正な行 0件 / 不明な商品 0件\n", "出力")


def alarm(*_):
    raise TimeoutError("時間切れ")


signal.signal(signal.SIGALRM, alarm)
out = []
for name, fn in CHECKS:
    signal.alarm(3)
    try:
        fn()
        out.append(f"CHECK ok {name}")
    except BaseException as e:  # noqa
        out.append(f"CHECK ng {name}: " + (f"{type(e).__name__}: {e}".splitlines() or [""])[0][:160])
    finally:
        signal.alarm(0)
good = all(x.startswith("CHECK ok") for x in out)
print("\n".join(out))
print("ALL_OK" if good else "SOME_NG")
sys.exit(0 if good else 1)
