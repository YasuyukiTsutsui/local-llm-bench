import re
from datetime import date

from .errors import StockError
from .models import Lot


def _qty(n):
    if type(n) is not int or n < 1:
        raise StockError("E_QTY")


def _day(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise StockError("E_DATE")
    try:
        date.fromisoformat(s)
    except ValueError:
        raise StockError("E_DATE") from None


def _age(lot):
    return (lot.lot_date, lot.id)


def _expired(lot, on):
    return lot.expires is not None and on > lot.expires


class Warehouse:
    def __init__(self):
        self.lots = {}
        self.holds = {}      # (order_id, sku) -> {lot_id: 数}
        self.log = {}

    def _held(self, lot_id):
        return sum(h.get(lot_id, 0) for h in self.holds.values())

    def _free(self, lot):
        return lot.remaining - self._held(lot.id)

    def _record(self, sku, *row):
        self.log.setdefault(sku, []).append(row)

    def receive(self, sku, qty, lot_date, expires=None):
        _qty(qty)
        _day(lot_date)
        if expires is not None:
            _day(expires)
            if expires < lot_date:
                raise StockError("E_DATE")
        lot = Lot(len(self.lots) + 1, sku, qty, lot_date, expires)
        self.lots[lot.id] = lot
        self._record(sku, "receive", lot.id, qty, None)
        return lot.id

    def _usable(self, sku, on):
        return sorted((x for x in self.lots.values() if x.sku == sku and x.lot_date <= on and not _expired(x, on)), key=_age)

    def available(self, sku, on):
        _day(on)
        return sum(self._free(x) for x in self._usable(sku, on))

    def _pick(self, sku, qty, on):
        picked = []
        for lot in self._usable(sku, on):
            n = min(qty, self._free(lot))
            if n > 0:
                picked.append((lot.id, n))
                qty -= n
        if qty:
            raise StockError("E_SHORT")
        return picked

    def reserve(self, order_id, sku, qty, on):
        _qty(qty)
        _day(on)
        if (order_id, sku) in self.holds:
            raise StockError("E_DUPLICATE")
        picked = self._pick(sku, qty, on)
        self.holds[order_id, sku] = dict(picked)
        return picked

    def ship(self, order_id, sku, on, qty=None):
        if qty is not None:
            _qty(qty)
        _day(on)
        hold = self.holds.get((order_id, sku))
        if hold is None:
            raise StockError("E_NOT_FOUND")
        total = sum(hold.values())
        qty = total if qty is None else qty
        if qty > total:
            raise StockError("E_QTY")
        kept = {i: n for i, n in hold.items() if not _expired(self.lots[i], on)}
        lost = total - sum(kept.values())
        if lost:
            self.holds[order_id, sku] = kept
            try:
                for i, n in self._pick(sku, lost, on):
                    kept[i] = kept.get(i, 0) + n
            except StockError:
                self.holds[order_id, sku] = hold
                raise
            hold = kept
        shipped = []
        for i in sorted(hold, key=lambda i: _age(self.lots[i])):
            n = min(qty, hold[i])
            if not n:
                break
            qty -= n
            hold[i] -= n
            self.lots[i].remaining -= n
            shipped.append((i, n))
            self._record(sku, "ship", i, n, order_id)
        hold = {i: n for i, n in hold.items() if n}
        if hold:
            self.holds[order_id, sku] = hold
        else:
            del self.holds[order_id, sku]
        return shipped

    def cancel(self, order_id, sku=None):
        keys = [k for k in self.holds if k[0] == order_id and (sku is None or k[1] == sku)]
        if not keys:
            raise StockError("E_NOT_FOUND")
        return sum(sum(self.holds.pop(k).values()) for k in keys)

    def reserved(self, order_id):
        return {s: sum(h.values()) for (o, s), h in self.holds.items() if o == order_id}

    def on_hand(self, sku):
        return sum(x.remaining for x in self.lots.values() if x.sku == sku)

    def discard_expired(self, on):
        _day(on)
        out = []
        for i in sorted(self.lots):
            lot = self.lots[i]
            n = self._free(lot) if _expired(lot, on) else 0
            if n:
                lot.remaining -= n
                out.append((i, n))
                self._record(lot.sku, "discard", i, n, None)
        return out

    def history(self, sku):
        return list(self.log.get(sku, []))
