"""複式簿記の仕訳帳。決まりは RULES.md。"""
import calendar
import re
from datetime import date as _date


class LedgerError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _day(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise LedgerError("E_DATE")
    try:
        _date.fromisoformat(s)
    except ValueError:
        raise LedgerError("E_DATE") from None
    return s


def _month(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}", s) or not 1 <= int(s[5:]) <= 12 or int(s[:4]) < 1:
        raise LedgerError("E_DATE")
    return s


class Ledger:
    def __init__(self, accounts):
        self.accounts = dict(accounts)
        self.entries = []
        self.closed = ""

    def _add(self, date, lines, memo, kind, reverses=None):
        n = len(self.entries) + 1
        self.entries.append({"id": n, "date": date, "memo": memo, "lines": lines, "kind": kind, "reverses": reverses})
        return n

    def _is_closed(self, date):
        return date[:7] <= self.closed

    def post(self, date, lines, memo=""):
        _day(date)
        lines = [tuple(x) for x in lines]
        if len(lines) < 2:
            raise LedgerError("E_LINES")
        for a, side, amount in lines:
            if a not in self.accounts:
                raise LedgerError("E_ACCOUNT")
            if side not in ("D", "C"):
                raise LedgerError("E_SIDE")
            if type(amount) is not int or amount < 1:
                raise LedgerError("E_AMOUNT")
        d = {a for a, s, _ in lines if s == "D"}
        c = {a for a, s, _ in lines if s == "C"}
        if d & c:
            raise LedgerError("E_SAME")
        if sum(a for _, s, a in lines if s == "D") != sum(a for _, s, a in lines if s == "C"):
            raise LedgerError("E_UNBALANCED")
        if self._is_closed(date):
            raise LedgerError("E_CLOSED")
        return self._add(date, lines, memo, "normal")

    def _get(self, entry_id):
        for e in self.entries:
            if e["id"] == entry_id:
                return e
        raise LedgerError("E_NOT_FOUND")

    def entry(self, entry_id):
        e = self._get(entry_id)
        return {**e, "lines": list(e["lines"])}

    def reverse(self, entry_id, date):
        e = self._get(entry_id)
        if e["kind"] != "normal":
            raise LedgerError("E_KIND")
        if any(x["reverses"] == entry_id for x in self.entries):
            raise LedgerError("E_REVERSED")
        _day(date)
        if date < e["date"]:
            raise LedgerError("E_DATE")
        if self._is_closed(date):
            raise LedgerError("E_CLOSED")
        lines = [(a, "C" if s == "D" else "D", n) for a, s, n in e["lines"]]
        return self._add(date, lines, "取消: " + e["memo"], "reversal", entry_id)

    def _net(self, account, entries):
        return sum(n if s == "D" else -n for e in entries for a, s, n in e["lines"] if a == account)

    def _upto(self, as_of):
        if as_of is None:
            return self.entries
        _day(as_of)
        return [e for e in self.entries if e["date"] <= as_of]

    def _signed(self, account, net):
        return net if self.accounts[account] in ("asset", "expense") else -net

    def balance(self, account, as_of=None):
        if account not in self.accounts:
            raise LedgerError("E_ACCOUNT")
        return self._signed(account, self._net(account, self._upto(as_of)))

    def trial_balance(self, as_of=None):
        es = self._upto(as_of)
        out = []
        for a in sorted(self.accounts):
            n = self._net(a, es)
            if n:
                out.append((a, max(n, 0), max(-n, 0)))
        return out

    def close(self, month, retained):
        _month(month)
        if self.accounts.get(retained) != "equity":
            raise LedgerError("E_ACCOUNT")
        if month <= self.closed:
            raise LedgerError("E_CLOSED")
        if any(self.closed < e["date"][:7] < month for e in self.entries):
            raise LedgerError("E_ORDER")
        last = f"{month}-{calendar.monthrange(int(month[:4]), int(month[5:]))[1]:02}"
        es = self._upto(last)
        lines, total = [], 0
        for a in sorted(self.accounts):
            if self.accounts[a] in ("revenue", "expense"):
                n = self._net(a, es)
                if n:
                    lines.append((a, "C" if n > 0 else "D", abs(n)))
                    total += n
        self.closed = month
        if not lines:
            return None
        if total:
            lines.append((retained, "D" if total > 0 else "C", abs(total)))
        return self._add(last, lines, f"締め: {month}", "closing")

    def income(self, month):
        _month(month)
        es = [e for e in self.entries if e["date"][:7] == month and e["kind"] != "closing"]
        return -sum(self._net(a, es) for a, t in self.accounts.items() if t in ("revenue", "expense"))
