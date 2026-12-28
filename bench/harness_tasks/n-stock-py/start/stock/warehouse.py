from .models import Lot


class Warehouse:
    def __init__(self):
        self.lots = []

    def receive(self, sku, qty, lot_date, expires=None):
        lot = Lot(len(self.lots) + 1, sku, qty, lot_date, expires)
        self.lots.append(lot)
        return lot.id

    def available(self, sku, on):
        return sum(lot.remaining for lot in self.lots if lot.sku == sku)
