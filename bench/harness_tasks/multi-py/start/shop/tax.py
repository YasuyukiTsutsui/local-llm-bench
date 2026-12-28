"""消費税。"""

TAX_RATES = {"standard": 10, "reduced": 8}


def rate_of(tax_class):
    return TAX_RATES[tax_class]


def tax_on(amount, tax_class):
    return amount * rate_of(tax_class) // 100
