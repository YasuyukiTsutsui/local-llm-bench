import csv
import json
from pathlib import Path

from .models import Order, Product
from .settings import DATA


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_catalog(data_dir=DATA):
    """商品表を読み、価格改定表があれば単価を差し替える。"""
    data_dir = Path(data_dir)
    catalog = {}
    for row in _read_csv(data_dir / "products.csv"):
        catalog[row["sku"]] = Product(row["sku"], row["name"], int(row["price"]), row["tax_class"])
    overrides = data_dir / "price_overrides.csv"
    if overrides.exists():
        for row in _read_csv(overrides):
            old = catalog.get(row["sku"])
            if old:
                catalog[old.sku] = Product(old.sku, old.name, int(row["price"]), old.tax_class)
    return catalog


def load_orders(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        Order(
            id=o["id"],
            customer=o["customer"],
            rank=o.get("rank", "none"),
            items=tuple((i["sku"], i["quantity"]) for i in o["items"]),
            coupons=tuple(o.get("coupons", ())),
        )
        for o in raw
    ]
