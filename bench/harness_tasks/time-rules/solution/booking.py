from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from holidays import HOLIDAYS

RATES = {"A": 2000, "B": 3000}


class BookingError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass
class Booking:
    id: int
    user: str
    room: str
    start: datetime
    end: datetime
    price: int
    member: bool
    booked_on: date
    status: str = "active"  # active / cancelled
    changed: bool = False
    surcharge: bool = False  # 料金に当日追加が入っているか


class Studio:
    def __init__(self, holidays=HOLIDAYS):
        self.holidays = set(holidays)
        self.bookings = {}
        self._next_id = 1

    def _holiday_like(self, day):
        return day.weekday() >= 5 or day in self.holidays

    def is_closed(self, day):
        if (day.month == 12 and day.day >= 29) or (day.month == 1 and day.day <= 3):
            return True
        if day in self.holidays:
            return False
        if day.weekday() == 1:
            return True
        prev = day - timedelta(days=1)
        while prev in self.holidays:
            if prev.weekday() == 1:
                return True
            prev -= timedelta(days=1)
        return False

    def quote(self, room, start, end, now, member=False):
        if room not in RATES:
            raise BookingError("E_ROOM")
        if any(t.minute not in (0, 30) or t.second or t.microsecond for t in (start, end)):
            raise BookingError("E_UNIT")
        day = start.date()
        if end.date() != day or end <= start or start.time() < time(9) or end.time() > time(22):
            raise BookingError("E_HOURS")
        if self.is_closed(day):
            raise BookingError("E_CLOSED")
        length = end - start
        if not timedelta(hours=1) <= length <= timedelta(hours=8):
            raise BookingError("E_LENGTH")
        if start <= now:
            raise BookingError("E_PAST")
        if (day - now.date()).days > 60:
            raise BookingError("E_TOO_EARLY")
        total, t = 0, start
        while t < end:
            half = RATES[room] // 2
            if self._holiday_like(day):
                half = half * 3 // 2
            elif t.hour >= 18:
                half = half * 5 // 4
            total += half
            t += timedelta(minutes=30)
        if length >= timedelta(hours=5):
            total = total * 9 // 10
        if member and not self._holiday_like(day):
            total = total * 9 // 10
        if day == now.date():
            total += 500
        return total

    def _check_others(self, user, room, start, end, now, skip=None):
        active = [b for b in self.bookings.values() if b.status == "active" and b.id != skip]
        gap = timedelta(minutes=30)
        if any(b.room == room and start < b.end + gap and b.start < end + gap for b in active):
            raise BookingError("E_OVERLAP")
        if sum(1 for b in active if b.user == user and b.end > now) >= 3:
            raise BookingError("E_LIMIT")

    def book(self, user, room, start, end, now, member=False):
        price = self.quote(room, start, end, now, member)
        self._check_others(user, room, start, end, now)
        booking = Booking(self._next_id, user, room, start, end, price, member, now.date(), surcharge=start.date() == now.date())
        self.bookings[booking.id] = booking
        self._next_id += 1
        return booking

    def _live(self, booking_id, now):
        b = self.bookings.get(booking_id)
        if b is None or b.status != "active":
            raise BookingError("E_NOT_FOUND")
        if now >= b.start:
            raise BookingError("E_STARTED")
        return b

    def cancel(self, booking_id, now):
        b = self._live(booking_id, now)
        days = (b.start.date() - now.date()).days
        if days >= 8:
            rate = 0
        elif days >= 3:
            rate = 0 if b.member or now.date() == b.booked_on else 30
        else:
            rate = 50 if days >= 1 else 100
        base = b.price - (500 if b.surcharge else 0)
        b.status = "cancelled"
        return base * rate // 100 // 100 * 100

    def reschedule(self, booking_id, start, end, now):
        b = self._live(booking_id, now)
        if (b.start.date() - now.date()).days < 3:
            raise BookingError("E_TOO_LATE")
        if b.changed:
            raise BookingError("E_ALREADY")
        price = self.quote(b.room, start, end, now, b.member)
        self._check_others(b.user, b.room, start, end, now, skip=b.id)
        b.start, b.end, b.price, b.changed = start, end, price, True
        b.surcharge = start.date() == now.date()
        return b
