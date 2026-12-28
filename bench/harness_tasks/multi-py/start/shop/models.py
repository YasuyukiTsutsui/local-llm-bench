from dataclasses import dataclass, field


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price: int
    tax_class: str = "standard"


@dataclass(frozen=True)
class Order:
    id: str
    customer: str
    rank: str
    items: tuple
    coupons: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class Line:
    sku: str
    name: str
    quantity: int
    unit_price: int
    rate: int
    amount: int
    tax_class: str
