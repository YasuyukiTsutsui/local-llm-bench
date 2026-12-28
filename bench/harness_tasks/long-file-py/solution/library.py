"""町の図書室の貸出管理。

運用の決まり
============

会員番号
  - 前後の空白を除き、英字は大文字にして扱う。どの操作でも、小文字や空白つきで渡されてよい。

休館日
  - 毎週月曜と、add_closed_day() で登録した日。
  - 返却期限が休館日に当たるときは、次の開館日にする。
  - 取り置きの期限も同じ。

貸出
  - 期間は貸出日の14日後まで。
  - 1人が同時に借りられるのは、一般(adult)が5冊、こども(child)が3冊。
  - 次のどれかに当たる会員には貸さない。冊数が上限。返却期限を過ぎた本を持っている。
    延滞金の未払いが500円以上。
  - 取り置き中の人がいる本は、空いている冊数から取り置きの分を引いて数える。

延長
  - 1回の貸出につき2回まで。新しい期限は「今の期限」の14日後。
  - 返却期限を過ぎた貸出と、予約待ちの人がいる本は延長できない。

予約と取り置き
  - すぐ借りられる冊数がないときだけ予約できる。同じ本を借りている人と、予約済みの人は予約できない。
  - 本が返ると、予約の早い順に取り置きにする。取り置きの期限は、取り置きにした日の7日後。
  - 期限の日までは借りられる。期限を過ぎた取り置きは expire_holds() で取り消し、
    そのぶんを次に待っている人の取り置きにする。取り置きにした日は、expire_holds() を呼んだ日とする。
  - 取り置き中の予約を取り消したときも、次の人の取り置きにする。

延滞金
  - 返却期限の翌日から返却日までの、開館日だけを数える。1日10円。こどもは0円。
  - 1回の貸出の延滞金は、その本の値段を超えない。

月次レポート
  - その月の1日から末日までが対象。
  - loans は、その月に始まった貸出の件数。延長は数えない。
  - returns は、その月に返された件数。
  - popular は、その月の貸出が多い本の (ISBN, 件数) を上から3つ。同数は ISBN の小さい順。
  - fines は、その月に返された本に付いた延滞金の合計。
  - 記録を読むだけで、何も書き換えない。
"""
from datetime import date, timedelta

LOAN_DAYS = 14
HOLD_DAYS = 7
MAX_RENEWALS = 2
FINE_PER_DAY = 10
BLOCK_AMOUNT = 500
LIMITS = {"adult": 5, "child": 3}
CLOSED_WEEKDAY = 0  # 月曜


class LibraryError(Exception):
    """決まりに反する操作。"""


class Book:
    def __init__(self, isbn, title, price, copies=1):
        self.isbn = isbn
        self.title = title
        self.price = price
        self.copies = copies


class Member:
    def __init__(self, member_id, name, kind="adult"):
        self.id = member_id
        self.name = name
        self.kind = kind
        self.charged = 0
        self.paid = 0


class Loan:
    def __init__(self, member_id, isbn, start, due):
        self.member_id = member_id
        self.isbn = isbn
        self.start = start
        self.due = due
        self.returned = None
        self.renewals = 0
        self.fine = 0


class Hold:
    def __init__(self, member_id, isbn, requested):
        self.member_id = member_id
        self.isbn = isbn
        self.requested = requested
        self.ready_until = None  # 取り置き中なら期限の日

    @property
    def ready(self):
        return self.ready_until is not None


class Library:
    def __init__(self):
        self.books = {}
        self.members = {}
        self.loans = []
        self.holds = {}  # isbn -> [Hold] 予約の早い順
        self.closed_days = set()
        self.events = []  # (日付, 種類, 会員番号, isbn)

    # ---- 登録 ---------------------------------------------------------

    @staticmethod
    def _normalize(member_id):
        return str(member_id).strip().upper()

    def add_book(self, isbn, title, price, copies=1):
        if price < 0 or copies < 1:
            raise LibraryError("値段か冊数が正しくありません")
        if isbn in self.books:
            self.books[isbn].copies += copies
        else:
            self.books[isbn] = Book(isbn, title, price, copies)
        return self.books[isbn]

    def add_member(self, member_id, name, kind="adult"):
        key = self._normalize(member_id)
        if not key:
            raise LibraryError("会員番号がありません")
        if key in self.members:
            raise LibraryError("会員番号が重複しています")
        if kind not in LIMITS:
            raise LibraryError("区分が正しくありません")
        self.members[key] = Member(key, name, kind)
        return self.members[key]

    def add_closed_day(self, day):
        self.closed_days.add(day)

    def _member(self, member_id):
        try:
            return self.members[self._normalize(member_id)]
        except KeyError:
            raise LibraryError("会員がいません") from None

    def _book(self, isbn):
        try:
            return self.books[isbn]
        except KeyError:
            raise LibraryError("本がありません") from None

    # ---- 暦 -----------------------------------------------------------

    def is_closed(self, day):
        return day.weekday() == CLOSED_WEEKDAY or day in self.closed_days

    def next_open_day(self, day):
        """day が開館日なら day、休館日なら次の開館日。"""
        while self.is_closed(day):
            day += timedelta(days=1)
        return day

    def due_date(self, start):
        return self.next_open_day(start + timedelta(days=LOAN_DAYS))

    def hold_deadline(self, start):
        return self.next_open_day(start + timedelta(days=HOLD_DAYS))

    def overdue_days(self, due, returned):
        """延滞金の対象になる日数。"""
        if returned <= due:
            return 0
        days = (due + timedelta(days=n) for n in range(1, (returned - due).days + 1))
        return sum(1 for day in days if not self.is_closed(day))

    # ---- 状態の参照 ---------------------------------------------------

    def open_loans(self, member_id=None, isbn=None):
        key = None if member_id is None else self._normalize(member_id)
        return [
            loan
            for loan in self.loans
            if loan.returned is None
            and (key is None or loan.member_id == key)
            and (isbn is None or loan.isbn == isbn)
        ]

    def queue(self, isbn):
        return self.holds.get(isbn, [])

    def waiting(self, isbn):
        return [h for h in self.queue(isbn) if not h.ready]

    def available(self, isbn):
        """取り置きの分も引いた、すぐ借りられる冊数。"""
        book = self._book(isbn)
        out = len(self.open_loans(isbn=isbn))
        kept = sum(1 for h in self.queue(isbn) if h.ready)
        return book.copies - out - kept

    def balance(self, member_id):
        member = self._member(member_id)
        return member.charged - member.paid

    def has_overdue(self, member_id, today):
        return any(loan.due < today for loan in self.open_loans(member_id))

    def block_reason(self, member_id, today):
        """貸せない理由。貸せるなら None。"""
        member = self._member(member_id)
        if len(self.open_loans(member.id)) >= LIMITS[member.kind]:
            return "冊数が上限です"
        if self.has_overdue(member.id, today):
            return "延滞している本があります"
        if member.charged - member.paid >= BLOCK_AMOUNT:
            return "延滞金の未払いがあります"
        return None

    def _find_loan(self, member_id, isbn):
        loans = self.open_loans(member_id, isbn)
        if not loans:
            raise LibraryError("その本は借りていません")
        return loans[0]

    def _find_hold(self, member_id, isbn):
        for hold in self.queue(isbn):
            if hold.member_id == member_id:
                return hold
        return None

    def _log(self, day, kind, member_id, isbn):
        self.events.append((day, kind, member_id, isbn))

    # ---- 取り置き -----------------------------------------------------

    def _promote(self, isbn, today):
        """空きがあるかぎり、待っている人を順に取り置きにする。"""
        for hold in self.queue(isbn):
            if self.available(isbn) <= 0:
                break
            if not hold.ready:
                hold.ready_until = self.hold_deadline(today)
                self._log(today, "ready", hold.member_id, isbn)

    def expire_holds(self, today):
        """期限を過ぎた取り置きを取り消し、次の人に回す。取り消した件数を返す。"""
        count = 0
        for isbn, queue in self.holds.items():
            for hold in list(queue):
                if hold.ready and hold.ready_until < today:
                    queue.remove(hold)
                    self._log(today, "expire", hold.member_id, isbn)
                    count += 1
            self._promote(isbn, today)
        return count

    # ---- 貸出・返却・延長 ---------------------------------------------

    def lend(self, member_id, isbn, today):
        member = self._member(member_id)
        self._book(isbn)
        if self.is_closed(today):
            raise LibraryError("休館日です")
        reason = self.block_reason(member.id, today)
        if reason:
            raise LibraryError(reason)
        hold = self._find_hold(member.id, isbn)
        mine = hold is not None and hold.ready and hold.ready_until >= today
        if not mine and self.available(isbn) <= 0:
            raise LibraryError("貸せる本がありません")
        if hold is not None:
            self.holds[isbn].remove(hold)
        loan = Loan(member.id, isbn, today, self.due_date(today))
        self.loans.append(loan)
        self._log(today, "lend", member.id, isbn)
        return loan

    def return_book(self, member_id, isbn, today):
        """返却する。付いた延滞金を返す。"""
        member = self._member(member_id)
        loan = self._find_loan(member.id, isbn)
        loan.returned = today
        loan.fine = self._fine_for(member, loan, today)
        member.charged += loan.fine
        self._log(today, "return", member.id, isbn)
        self._promote(isbn, today)
        return loan.fine

    def _fine_for(self, member, loan, returned):
        if member.kind == "child":
            return 0
        return min(self.overdue_days(loan.due, returned) * FINE_PER_DAY, self.books[loan.isbn].price)

    def renew(self, member_id, isbn, today):
        member = self._member(member_id)
        loan = self._find_loan(member.id, isbn)
        if loan.renewals >= MAX_RENEWALS:
            raise LibraryError("これ以上延長できません")
        if loan.due < today:
            raise LibraryError("返却期限を過ぎています")
        if self.waiting(isbn):
            raise LibraryError("予約があるので延長できません")
        loan.renewals += 1
        loan.due = self.due_date(loan.due)
        self._log(today, "renew", member.id, isbn)
        return loan.due

    def pay(self, member_id, amount):
        member = self._member(member_id)
        if amount <= 0 or amount > member.charged - member.paid:
            raise LibraryError("金額が正しくありません")
        member.paid += amount
        return member.charged - member.paid

    # ---- 予約 ---------------------------------------------------------

    def reserve(self, member_id, isbn, today):
        member = self._member(member_id)
        self._book(isbn)
        if self.open_loans(member.id, isbn):
            raise LibraryError("その本は借りています")
        if self._find_hold(member.id, isbn):
            raise LibraryError("予約済みです")
        if self.available(isbn) > 0:
            raise LibraryError("すぐ借りられます")
        hold = Hold(member.id, isbn, today)
        self.holds.setdefault(isbn, []).append(hold)
        self._log(today, "reserve", member.id, isbn)
        return hold

    def cancel(self, member_id, isbn, today):
        member = self._member(member_id)
        hold = self._find_hold(member.id, isbn)
        if hold is None:
            raise LibraryError("予約していません")
        self.holds[isbn].remove(hold)
        self._log(today, "cancel", member.id, isbn)
        self._promote(isbn, today)

    def position(self, member_id, isbn):
        """予約の順番(1始まり)。予約していなければ None。"""
        key = self._normalize(member_id)
        for number, hold in enumerate(self.queue(isbn), 1):
            if hold.member_id == key:
                return number
        return None

    # ---- 一覧とレポート -----------------------------------------------

    def overdue_list(self, today):
        rows = []
        for loan in self.open_loans():
            if loan.due < today:
                member = self.members[loan.member_id]
                book = self.books[loan.isbn]
                rows.append((loan.due, member.id, member.name, book.title))
        return sorted(rows)

    def member_summary(self, member_id, today):
        member = self._member(member_id)
        loans = self.open_loans(member.id)
        holds = [h for queue in self.holds.values() for h in queue if h.member_id == member.id]
        return {
            "name": member.name,
            "loans": sorted((loan.isbn, loan.due) for loan in loans),
            "ready": sorted(h.isbn for h in holds if h.ready),
            "waiting": sorted(h.isbn for h in holds if not h.ready),
            "balance": self.balance(member.id),
            "blocked": self.block_reason(member.id, today),
        }

    def _month_range(self, year, month):
        first = date(year, month, 1)
        following = date(year + month // 12, month % 12 + 1, 1)
        return first, following - timedelta(days=1)

    def monthly_report(self, year, month):
        first, last = self._month_range(year, month)
        lent = [e for e in self.events if first <= e[0] <= last and e[1] == "lend"]
        returned = [loan for loan in self.loans if loan.returned and first <= loan.returned <= last]
        counts = {}
        for _, _, _, isbn in lent:
            counts[isbn] = counts.get(isbn, 0) + 1
        popular = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:3]
        return {
            "loans": len(lent),
            "returns": len(returned),
            "popular": popular,
            "fines": sum(loan.fine for loan in returned),
        }

    def format_report(self, year, month):
        report = self.monthly_report(year, month)
        lines = [
            f"{year}年{month}月",
            f"貸出 {report['loans']}件 / 返却 {report['returns']}件",
            f"延滞金 {report['fines']}円",
        ]
        for rank, (isbn, count) in enumerate(report["popular"], 1):
            lines.append(f"{rank}. {self.books[isbn].title} ({count}件)")
        return "\n".join(lines)
