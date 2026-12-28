"""問い合わせ窓口の管理。

運用の決まり
============

営業時間
  - 平日(月〜金)の 9:00〜18:00。土日と、add_holiday() で登録した祝日は休み。
  - 期限と経過時間は、すべて営業時間だけを数える(以下「営業分」)。
  - 営業時間の外や休みの日に起点があるときは、次に営業が始まる時刻から数える。
    18:00 ちょうどは営業時間の外。期限がちょうどその日の終わりになるときは 18:00。

期限
  - 優先度ごとに、最初の返事の期限と解決の期限がある(SLA の表)。どちらも受付から数える。
  - 担当者が最初に返事をした時刻が、最初の返事の時刻。
  - お客様の返事待ち(waiting)の間は、解決の期限は止まる。待ちが終わったら、待っていた
    営業分だけ解決の期限を後ろへずらす。最初の返事の期限は変わらない。
  - 待ちは、お客様の返事か resume() で終わる。何回待ちにしてもよい。待ち中にもう一度
    wait() しても、待ちの始まりは変わらない。
  - 期限ちょうどまでは間に合っている。過ぎたら超過。

自動の割り当て
  - 担当者は登録した順に並ぶ。最後に自動で割り当てた人の「次の人」から順に見て、
    条件に合う最初の人に割り当てる。最後まで行ったら先頭に戻る。
  - 条件: 休みでない、問い合わせの分類を担当できる、抱えている件数(open と waiting)が
    上限より少ない。
  - 合う人がいなければ未割り当てのまま。手で割り当てても、順番は進まない。

まとめる(merge)
  - まとめた側は status が merged になり、merged_into にまとめ先の番号が入る。
  - まとめ先は、そのあと別の問い合わせにまとめられることもある。
  - merged の番号に対する操作(返事、解決、待ち、再開、優先度、タグ、担当)は、
    最後のまとめ先に対して行う。get() は指定した番号そのものを返す。
  - まとめ先には、まとめた側のやりとりが移り、優先度は高い方、期限は早い方になる。

VIP
  - VIP のお客様の問い合わせは、優先度を1段上げて受け付ける(high はそのまま)。
"""
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta

OPEN_TIME = time(9, 0)
CLOSE_TIME = time(18, 0)
DAY_MINUTES = 9 * 60

PRIORITIES = ("low", "normal", "high")

# 優先度 -> (最初の返事, 解決)。単位は営業分
SLA = {
    "high": (60, 480),
    "normal": (240, 1440),
    "low": (480, 2700),
}

ACTIVE = ("open", "waiting")

TEMPLATES = {
    "received": "{name} 様、お問い合わせ(#{id})を受け付けました。",
    "resolved": "{name} 様、#{id} の対応が完了しました。",
    "waiting": "{name} 様、#{id} について確認させてください。",
}


class DeskError(Exception):
    pass


class NotFound(DeskError):
    pass


class BadState(DeskError):
    pass


# ---------------------------------------------------------------------------
# 営業時間
# ---------------------------------------------------------------------------


class BusinessCalendar:
    def __init__(self):
        self.holidays = set()

    def add_holiday(self, day):
        if isinstance(day, str):
            day = date.fromisoformat(day)
        self.holidays.add(day)

    def is_business_day(self, day):
        return day.weekday() < 5 and day not in self.holidays

    def next_business_day(self, day):
        day += timedelta(days=1)
        while not self.is_business_day(day):
            day += timedelta(days=1)
        return day

    def align(self, moment):
        """営業時間内ならそのまま、外なら次に営業が始まる時刻。"""
        day = moment.date()
        if not self.is_business_day(day):
            return datetime.combine(self.next_business_day(day), OPEN_TIME)
        if moment.time() < OPEN_TIME:
            return datetime.combine(day, OPEN_TIME)
        if moment.time() >= CLOSE_TIME:
            return datetime.combine(self.next_business_day(day), OPEN_TIME)
        return moment

    def add_minutes(self, start, minutes):
        current = self.align(start)
        remaining = minutes
        while True:
            closing = datetime.combine(current.date(), CLOSE_TIME)
            room = int((closing - current).total_seconds() // 60)
            if remaining <= room:
                return current + timedelta(minutes=remaining)
            remaining -= room
            following = current.date() + timedelta(days=1)
            while following.weekday() >= 5:
                following += timedelta(days=1)
            current = datetime.combine(following, OPEN_TIME)

    def minutes_between(self, start, end):
        """start から end までの営業分。end が前なら 0。"""
        if end <= start:
            return 0
        total = 0
        day = start.date()
        while day <= end.date():
            if self.is_business_day(day):
                low = max(start, datetime.combine(day, OPEN_TIME))
                high = min(end, datetime.combine(day, CLOSE_TIME))
                if high > low:
                    total += int((high - low).total_seconds() // 60)
            day += timedelta(days=1)
        return total

    def describe(self, minutes):
        days, rest = divmod(minutes, DAY_MINUTES)
        hours, mins = divmod(rest, 60)
        parts = []
        if days:
            parts.append(f"{days}営業日")
        if hours:
            parts.append(f"{hours}時間")
        if mins or not parts:
            parts.append(f"{mins}分")
        return "".join(parts)


# ---------------------------------------------------------------------------
# データ
# ---------------------------------------------------------------------------


@dataclass
class Customer:
    id: str
    name: str
    vip: bool = False
    email: str = ""


@dataclass
class Agent:
    id: str
    name: str
    skills: tuple = ()
    capacity: int = 5
    away: bool = False


@dataclass
class Message:
    at: datetime
    author: str
    kind: str          # "customer" / "agent" / "note"
    body: str


@dataclass
class Ticket:
    id: int
    customer_id: str
    subject: str
    category: str
    priority: str
    created_at: datetime
    response_due: datetime
    resolve_due: datetime
    status: str = "open"
    assignee: str = None
    responded_at: datetime = None
    resolved_at: datetime = None
    paused_at: datetime = None
    merged_into: int = None
    escalated: bool = False
    tags: list = field(default_factory=list)
    messages: list = field(default_factory=list)


@dataclass
class Notice:
    at: datetime
    to: str
    text: str


# ---------------------------------------------------------------------------
# 窓口
# ---------------------------------------------------------------------------


class Desk:
    def __init__(self, calendar=None, lead="lead"):
        self.calendar = calendar or BusinessCalendar()
        self.lead = lead
        self.customers = {}
        self.agents = {}
        self.tickets = {}
        self.notices = []
        self.audit = []
        self._next_id = 1
        self._last_assigned = None

    # ---- 登録 ------------------------------------------------------------

    def add_customer(self, customer_id, name, vip=False, email=""):
        if customer_id in self.customers:
            raise DeskError(f"customer exists: {customer_id}")
        self.customers[customer_id] = Customer(customer_id, name, vip, email)
        return self.customers[customer_id]

    def add_agent(self, agent_id, name, skills, capacity=5):
        if agent_id in self.agents:
            raise DeskError(f"agent exists: {agent_id}")
        if capacity < 0:
            raise DeskError("capacity")
        self.agents[agent_id] = Agent(agent_id, name, tuple(skills), capacity)
        return self.agents[agent_id]

    def set_away(self, agent_id, away=True):
        self._agent(agent_id).away = away

    def add_holiday(self, day):
        self.calendar.add_holiday(day)

    # ---- 参照 ------------------------------------------------------------

    def get(self, ticket_id):
        try:
            return self.tickets[ticket_id]
        except KeyError:
            raise NotFound(f"ticket {ticket_id}") from None

    def _agent(self, agent_id):
        try:
            return self.agents[agent_id]
        except KeyError:
            raise NotFound(f"agent {agent_id}") from None

    def _customer(self, customer_id):
        try:
            return self.customers[customer_id]
        except KeyError:
            raise NotFound(f"customer {customer_id}") from None

    def _target(self, ticket_id):
        """まとめられていれば、最後のまとめ先を返す。"""
        ticket = self.get(ticket_id)
        if ticket.status == "merged":
            ticket = self.get(ticket.merged_into)
        return ticket

    def _active(self, ticket_id):
        ticket = self._target(ticket_id)
        if ticket.status not in ACTIVE:
            raise BadState(f"ticket {ticket.id} is {ticket.status}")
        return ticket

    def open_count(self, agent_id):
        return sum(1 for t in self.tickets.values() if t.assignee == agent_id and t.status in ACTIVE)

    def _log(self, now, action, ticket_id, detail=""):
        self.audit.append((now, action, ticket_id, detail))

    def _notify(self, now, to, text):
        self.notices.append(Notice(now, to, text))

    def _template(self, key, ticket):
        customer = self.customers[ticket.customer_id]
        return TEMPLATES[key].format(name=customer.name, id=ticket.id)

    # ---- 受付 ------------------------------------------------------------

    def open_ticket(self, customer_id, subject, category, now, priority="normal", body=""):
        customer = self._customer(customer_id)
        if priority not in PRIORITIES:
            raise DeskError(f"priority: {priority}")
        subject = subject.strip()
        if not subject:
            raise DeskError("subject")
        if customer.vip:
            priority = PRIORITIES[min(PRIORITIES.index(priority) + 1, len(PRIORITIES) - 1)]
        response, resolve = SLA[priority]
        ticket = Ticket(
            id=self._next_id,
            customer_id=customer_id,
            subject=subject,
            category=category,
            priority=priority,
            created_at=now,
            response_due=self.calendar.add_minutes(now, response),
            resolve_due=self.calendar.add_minutes(now, resolve),
        )
        if body:
            ticket.messages.append(Message(now, customer_id, "customer", body))
        self.tickets[ticket.id] = ticket
        self._next_id += 1
        self._log(now, "open", ticket.id, priority)
        self._notify(now, customer_id, self._template("received", ticket))
        self.assign_next(ticket.id, now)
        return ticket

    # ---- 担当 ------------------------------------------------------------

    def _eligible(self, agent, ticket):
        return (not agent.away
                and ticket.category in agent.skills
                and self.open_count(agent.id) < agent.capacity)

    def assign_next(self, ticket_id, now):
        ticket = self._active(ticket_id)
        roster = [a for a in self.agents.values() if self._eligible(a, ticket)]
        if not roster:
            return None
        ids = [a.id for a in roster]
        start = 0
        if self._last_assigned in ids:
            start = ids.index(self._last_assigned) + 1
        agent = roster[start % len(roster)]
        ticket.assignee = agent.id
        self._last_assigned = agent.id
        self._log(now, "assign", ticket.id, agent.id)
        self._notify(now, agent.id, f"#{ticket.id} {ticket.subject}")
        return agent.id

    def assign(self, ticket_id, agent_id, now):
        ticket = self._active(ticket_id)
        agent = self._agent(agent_id)
        if ticket.assignee == agent.id:
            return
        ticket.assignee = agent.id
        self._log(now, "assign", ticket.id, agent.id)
        self._notify(now, agent.id, f"#{ticket.id} {ticket.subject}")

    def release_agent(self, agent_id, now):
        """担当者を休みにして、抱えている問い合わせを配り直す。"""
        self.set_away(agent_id)
        moved = []
        for ticket in sorted(self.tickets.values(), key=lambda t: (t.resolve_due, t.id)):
            if ticket.assignee == agent_id and ticket.status in ACTIVE:
                ticket.assignee = None
                self.assign_next(ticket.id, now)
                moved.append(ticket.id)
        return moved

    # ---- やりとり --------------------------------------------------------

    def agent_reply(self, ticket_id, agent_id, body, now):
        ticket = self._active(ticket_id)
        self._agent(agent_id)
        ticket.messages.append(Message(now, agent_id, "agent", body))
        if ticket.responded_at is None:
            ticket.responded_at = now
        self._log(now, "reply", ticket.id, agent_id)
        self._notify(now, ticket.customer_id, body)
        return ticket.id

    def customer_reply(self, ticket_id, body, now):
        ticket = self._target(ticket_id)
        ticket.messages.append(Message(now, ticket.customer_id, "customer", body))
        self._log(now, "customer", ticket.id)
        if ticket.status == "waiting":
            self._end_wait(ticket, now)
        elif ticket.status == "resolved":
            self._reopen(ticket, now)
        if ticket.assignee:
            self._notify(now, ticket.assignee, f"#{ticket.id} に返事が来ました")
        return ticket.id

    def add_note(self, ticket_id, agent_id, body, now):
        ticket = self._target(ticket_id)
        self._agent(agent_id)
        ticket.messages.append(Message(now, agent_id, "note", body))
        self._log(now, "note", ticket.id, agent_id)

    # ---- 状態 ------------------------------------------------------------

    def wait(self, ticket_id, now):
        ticket = self._active(ticket_id)
        if ticket.status == "waiting":
            return
        ticket.status = "waiting"
        ticket.paused_at = now
        self._log(now, "wait", ticket.id)
        self._notify(now, ticket.customer_id, self._template("waiting", ticket))

    def _end_wait(self, ticket, now):
        waited = int((now - ticket.paused_at).total_seconds() // 60)
        if waited:
            ticket.resolve_due = ticket.resolve_due + timedelta(minutes=waited)
        ticket.paused_at = None
        ticket.status = "open"
        self._log(now, "resume", ticket.id, str(waited))

    def resume(self, ticket_id, now):
        ticket = self._active(ticket_id)
        if ticket.status != "waiting":
            raise BadState(f"ticket {ticket.id} is not waiting")
        self._end_wait(ticket, now)

    def resolve(self, ticket_id, now):
        ticket = self._active(ticket_id)
        if ticket.status == "waiting":
            self._end_wait(ticket, now)
        ticket.status = "resolved"
        ticket.resolved_at = now
        self._log(now, "resolve", ticket.id)
        self._notify(now, ticket.customer_id, self._template("resolved", ticket))

    def _reopen(self, ticket, now):
        ticket.status = "open"
        ticket.resolved_at = None
        ticket.escalated = False
        ticket.resolve_due = self.calendar.add_minutes(now, SLA[ticket.priority][1])
        self._log(now, "reopen", ticket.id)

    def set_priority(self, ticket_id, priority, now):
        ticket = self._active(ticket_id)
        if priority not in PRIORITIES:
            raise DeskError(f"priority: {priority}")
        if priority == ticket.priority:
            return
        old_response, old_resolve = SLA[ticket.priority]
        response, resolve = SLA[priority]
        # 受付から数え直す。これまでに待ちで延びた分は保つ
        extended = self.calendar.minutes_between(
            self.calendar.add_minutes(ticket.created_at, old_resolve), ticket.resolve_due)
        ticket.priority = priority
        ticket.response_due = self.calendar.add_minutes(ticket.created_at, response)
        ticket.resolve_due = self.calendar.add_minutes(ticket.created_at, resolve + extended)
        self._log(now, "priority", ticket.id, priority)

    def add_tag(self, ticket_id, tag):
        ticket = self._target(ticket_id)
        tag = tag.strip().lower()
        if tag and tag not in ticket.tags:
            ticket.tags.append(tag)

    def remove_tag(self, ticket_id, tag):
        ticket = self._target(ticket_id)
        tag = tag.strip().lower()
        if tag in ticket.tags:
            ticket.tags.remove(tag)

    # ---- まとめる --------------------------------------------------------

    def merge(self, source_id, target_id, now):
        source = self._active(source_id)
        target = self._active(target_id)
        if source.id == target.id:
            raise BadState("cannot merge into itself")
        if source.customer_id != target.customer_id:
            raise BadState("different customers")
        target.messages = sorted(target.messages + source.messages, key=lambda m: m.at)
        source.messages = []
        if PRIORITIES.index(source.priority) > PRIORITIES.index(target.priority):
            target.priority = source.priority
        target.response_due = min(target.response_due, source.response_due)
        target.resolve_due = min(target.resolve_due, source.resolve_due)
        for tag in source.tags:
            if tag not in target.tags:
                target.tags.append(tag)
        source.status = "merged"
        source.merged_into = target.id
        source.paused_at = None
        self._log(now, "merge", source.id, str(target.id))
        return target.id

    # ---- 期限 ------------------------------------------------------------

    def response_breached(self, ticket_id, now):
        ticket = self.get(ticket_id)
        moment = ticket.responded_at or now
        return moment > ticket.response_due

    def resolve_breached(self, ticket_id, now):
        ticket = self.get(ticket_id)
        if ticket.status == "resolved":
            moment = ticket.resolved_at
        elif ticket.status == "waiting":
            moment = ticket.paused_at
        else:
            moment = now
        return moment > ticket.resolve_due

    def remaining_minutes(self, ticket_id, now):
        """解決の期限までの営業分。超過していれば負の数。"""
        ticket = self.get(ticket_id)
        moment = ticket.paused_at if ticket.status == "waiting" else now
        if moment <= ticket.resolve_due:
            return self.calendar.minutes_between(moment, ticket.resolve_due)
        return -self.calendar.minutes_between(ticket.resolve_due, moment)

    def escalate(self, now):
        """超過した問い合わせを、まとめ役に1回だけ知らせる。"""
        found = []
        for ticket in sorted(self.tickets.values(), key=lambda t: t.id):
            if ticket.status not in ACTIVE or ticket.escalated:
                continue
            late = self.resolve_breached(ticket.id, now) or (
                ticket.responded_at is None and self.response_breached(ticket.id, now))
            if late:
                ticket.escalated = True
                found.append(ticket.id)
                self._notify(now, self.lead, f"超過: #{ticket.id} {ticket.subject}")
                self._log(now, "escalate", ticket.id)
        return found

    # ---- 一覧と集計 ------------------------------------------------------

    def queue(self, agent_id=None):
        """対応が必要な順。待ちは後ろ。"""
        items = [t for t in self.tickets.values() if t.status in ACTIVE]
        if agent_id is not None:
            items = [t for t in items if t.assignee == agent_id]
        items.sort(key=lambda t: (t.status == "waiting", t.resolve_due, -PRIORITIES.index(t.priority), t.id))
        return [t.id for t in items]

    def search(self, text=None, status=None, tag=None, category=None, customer_id=None):
        result = []
        needle = text.lower() if text else None
        for ticket in self.tickets.values():
            if status and ticket.status != status:
                continue
            if tag and tag.lower() not in ticket.tags:
                continue
            if category and ticket.category != category:
                continue
            if customer_id and ticket.customer_id != customer_id:
                continue
            if needle:
                bodies = " ".join(m.body for m in ticket.messages if m.kind != "note")
                if needle not in (ticket.subject + " " + bodies).lower():
                    continue
            result.append(ticket.id)
        return sorted(result)

    def report(self, now):
        by_status = {}
        by_category = {}
        response_times = []
        late_response = late_resolve = 0
        for ticket in self.tickets.values():
            by_status[ticket.status] = by_status.get(ticket.status, 0) + 1
            if ticket.status == "merged":
                continue
            by_category[ticket.category] = by_category.get(ticket.category, 0) + 1
            if ticket.responded_at:
                response_times.append(
                    self.calendar.minutes_between(ticket.created_at, ticket.responded_at))
            late_response += self.response_breached(ticket.id, now)
            late_resolve += self.resolve_breached(ticket.id, now)
        average = sum(response_times) // len(response_times) if response_times else None
        return {
            "status": by_status,
            "category": by_category,
            "average_response": average,
            "late_response": late_response,
            "late_resolve": late_resolve,
        }

    def summary_line(self, ticket_id, now):
        ticket = self.get(ticket_id)
        owner = self.agents[ticket.assignee].name if ticket.assignee else "未割り当て"
        left = self.remaining_minutes(ticket_id, now)
        label = "残り" if left >= 0 else "超過"
        return (f"#{ticket.id} [{ticket.priority}] {ticket.subject} / {owner} / "
                f"{label}{self.calendar.describe(abs(left))}")

    def workload(self):
        return {a.id: self.open_count(a.id) for a in self.agents.values()}

    def history(self, ticket_id):
        ticket = self.get(ticket_id)
        return [(at, action, detail) for at, action, tid, detail in self.audit if tid == ticket.id]

    # ---- 保存 ------------------------------------------------------------

    def export_json(self):
        def plain(value):
            if isinstance(value, (datetime, date)):
                return value.isoformat()
            raise TypeError(type(value))

        data = {
            "holidays": sorted(d.isoformat() for d in self.calendar.holidays),
            "customers": [asdict(c) for c in self.customers.values()],
            "agents": [asdict(a) for a in self.agents.values()],
            "tickets": [asdict(t) for t in self.tickets.values()],
            "next_id": self._next_id,
            "last_assigned": self._last_assigned,
        }
        return json.dumps(data, default=plain, ensure_ascii=False)

    @classmethod
    def import_json(cls, text):
        data = json.loads(text)
        desk = cls()
        for day in data["holidays"]:
            desk.add_holiday(day)
        for c in data["customers"]:
            desk.customers[c["id"]] = Customer(**c)
        for a in data["agents"]:
            a["skills"] = tuple(a["skills"])
            desk.agents[a["id"]] = Agent(**a)
        stamps = ("created_at", "response_due", "resolve_due", "responded_at",
                  "resolved_at", "paused_at")
        for t in data["tickets"]:
            for key in stamps:
                if t[key]:
                    t[key] = datetime.fromisoformat(t[key])
            t["messages"] = [
                Message(datetime.fromisoformat(m["at"]), m["author"], m["kind"], m["body"])
                for m in t["messages"]
            ]
            desk.tickets[t["id"]] = Ticket(**t)
        desk._next_id = data["next_id"]
        desk._last_assigned = data["last_assigned"]
        return desk
