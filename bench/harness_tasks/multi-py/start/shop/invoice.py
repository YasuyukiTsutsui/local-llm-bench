from .money import yen


def render_invoice(priced):
    out = [f"請求書 {priced['id']}  {priced['customer']} 様"]
    for line in priced["lines"]:
        mark = "※" if line.tax_class == "reduced" else ""
        off = f" ({line.rate}%引)" if line.rate else ""
        out.append(f"  {line.name}{mark} {yen(line.unit_price)} x {line.quantity}{off} = {yen(line.amount)}")
    out.append(f"小計 {yen(priced['subtotal'])}")
    for rate, tax in priced["taxes"].items():
        out.append(f"消費税({rate}%) {yen(tax)}")
    out.append(f"お支払い {yen(priced['total'])}")
    return "\n".join(out)
