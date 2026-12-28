from dataclasses import dataclass
from datetime import date, datetime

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


class Studio:
    def __init__(self, holidays=HOLIDAYS):
        self.holidays = set(holidays)
        self.bookings = {}
        self._next_id = 1

    def is_closed(self, day):
        return day.weekday() == 1

    def quote(self, room, start, end, now, member=False):
        if room not in RATES:
            raise BookingError("E_ROOM")
        hours = (end - start).total_seconds() / 3600
        return int(RATES[room] * hours)

    def book(self, user, room, start, end, now, member=False):
        price = self.quote(room, start, end, now, member)
        for other in self.bookings.values():
            if other.room == room and start < other.end and other.start < end:
                raise BookingError("E_OVERLAP")
        booking = Booking(self._next_id, user, room, start, end, price, member, now.date())
        self.bookings[booking.id] = booking
        self._next_id += 1
        return booking

    def cancel(self, booking_id, now):
        del self.bookings[booking_id]
        return 0

    def reschedule(self, booking_id, start, end, now):
        raise NotImplementedError
