"""複式簿記の仕訳帳。決まりは RULES.md。"""


class LedgerError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Ledger:
    def __init__(self, accounts):
        self.accounts = dict(accounts)
        self.entries = []

    def post(self, date, lines, memo=""):
        debit = sum(a for _, s, a in lines if s == "D")
        credit = sum(a for _, s, a in lines if s == "C")
        if debit != credit:
            raise LedgerError("E_UNBALANCED")
        self.entries.append({"id": len(self.entries) + 1, "date": date, "memo": memo, "lines": lines})
        return len(self.entries)

    def balance(self, account, as_of=None):
        total = 0
        for e in self.entries:
            for a, side, amount in e["lines"]:
                if a == account:
                    total += amount if side == "D" else -amount
        return total
