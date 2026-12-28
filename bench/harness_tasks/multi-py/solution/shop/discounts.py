"""割引率を決めて、行の金額を出す。"""
from .settings import max_discount, settings


def rates_for(order):
    """この注文に効く割引率の一覧。"""
    conf = settings()
    rates = list(conf["rank_discounts"].get(order.rank, conf["rank_discounts"]["none"]))
    for code in order.coupons:
        rate = conf["coupons"].get(code)
        if rate:
            rates.append(rate)
    return rates


def total_rate(order):
    return min(sum(rates_for(order)), max_discount())


def discounted(unit_price, quantity, rate):
    return unit_price * quantity * (100 - rate) // 100
