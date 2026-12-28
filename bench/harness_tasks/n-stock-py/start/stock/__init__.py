"""在庫の引当。決まりは RULES.md。"""
from .errors import StockError
from .warehouse import Warehouse

__all__ = ["StockError", "Warehouse"]
