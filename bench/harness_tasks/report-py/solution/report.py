"""月次売上レポート。"""
import csv
import io
import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from unicodedata import east_asian_width


def _width(s):
    return sum(2 if east_asian_width(c) in "WF" else 1 for c in s)


def _fit(s, n):
    if _width(s) > n:
        cut = ""
        for c in s:
            if _width(cut + c) > n - 1:
                break
            cut += c
        s = cut + "…"
    return s + " " * (n - _width(s))


def _percent(a, b):
    if b <= 0:
        return "-"
    v = (Decimal(a) * 100 / Decimal(b)).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return f"{v if v else Decimal('0.0')}%"


def _rows(text):
    for row in csv.DictReader(io.StringIO(text, newline="")):
        yield {k: (v or "").strip() for k, v in row.items() if k is not None}


def _valid_date(s):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def build_report(sales_csv: str, products_json: str, targets_csv: str, month: str) -> str:
    products = json.loads(products_json)
    targets = {}
    for r in _rows(targets_csv):
        if r["month"] == month and r["store"]:
            targets[r["store"]] = int(r["target"]) if re.fullmatch(r"[0-9]+", r["target"]) else 0
    targets = {k: v for k, v in targets.items() if v > 0}
    stores = {s: {} for s in targets}
    bad = unknown = 0
    for r in _rows(sales_csv):
        price = r["price"]
        if not (_valid_date(r["date"]) and r["store"] and r["sku"] and re.fullmatch(r"-?[0-9]+", r["qty"])
                and (price == "" or re.fullmatch(r"[0-9]+", price))):
            bad += 1
            continue
        if r["date"][:7] != month:
            continue
        if r["sku"] not in products:
            unknown += 1
            continue
        qty = int(r["qty"])
        unit = int(price) if price else products[r["sku"]]["price"]
        cell = stores.setdefault(r["store"], {}).setdefault(r["sku"], [0, 0])
        cell[0] += qty
        cell[1] += qty * unit

    totals = {s: (sum(q for q, _ in v.values()), sum(a for _, a in v.values())) for s, v in stores.items()}
    grand_qty = sum(q for q, _ in totals.values())
    grand = sum(a for _, a in totals.values())

    def line(label, qty, amount, ratio=None, indent=""):
        s = indent + _fit(label, 18 - len(indent)) + f"{qty:>6}{amount:>12}"
        return s + (f"{ratio:>8}" if ratio is not None else "")

    out = [f"月次売上レポート {month}", ""]
    for store in sorted(stores, key=lambda s: (-totals[s][1], s)):
        total_qty, total = totals[store]
        out.append(f"■ {store}")
        groups = {}
        for sku, (q, a) in stores[store].items():
            if q or a:
                groups.setdefault(products[sku]["category"], []).append((-a, sku, q, a))
        for cat in sorted(groups):
            out.append(f"[{cat}]")
            items = sorted(groups[cat])
            for _, sku, q, a in items:
                out.append(line(products[sku]["name"], f"{q:,}", f"{a:,}", _percent(a, total), "  "))
            a = sum(i[3] for i in items)
            out.append(line("小計", f"{sum(i[2] for i in items):,}", f"{a:,}", _percent(a, total), "  "))
        target = targets.get(store)
        out.append(line("合計", f"{total_qty:,}", f"{total:,}", _percent(total, grand)))
        out.append(line("目標", "", f"{target:,}" if target else "-"))
        out.append(line("達成率", "", _percent(total, target) if target else "-"))
        out.append("")
    out.append(line("総合計", f"{grand_qty:,}", f"{grand:,}"))
    out.append(f"除外: 不正な行 {bad}件 / 不明な商品 {unknown}件")
    return "\n".join(out) + "\n"
