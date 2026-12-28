from dataclasses import dataclass


@dataclass
class Lot:
    id: int
    sku: str
    remaining: int
    lot_date: str
    expires: str | None = None
