from .discounts import discounted, total_rate
from .models import Line
from .tax import rate_of, tax_on


def price_order(order, catalog):
    """注文の明細と合計を返す。"""
    rate = total_rate(order)
    lines, bases = [], {}
    for sku, quantity in order.items:
        if quantity <= 0:
            raise ValueError(f"{order.id}: 数量が正しくありません")
        product = catalog[sku]
        amount = discounted(product.price, quantity, rate)
        lines.append(Line(sku, product.name, quantity, product.price, rate, amount, product.tax_class))
        bases[product.tax_class] = bases.get(product.tax_class, 0) + amount
    subtotal = sum(line.amount for line in lines)
    taxes = {rate_of(c): tax_on(base, c) for c, base in bases.items()}
    return {
        "id": order.id,
        "customer": order.customer,
        "lines": lines,
        "subtotal": subtotal,
        "taxes": dict(sorted(taxes.items())),
        "total": subtotal + sum(taxes.values()),
    }
