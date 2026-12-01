"""Offline tests: python test_logic.py"""
import datetime as dt
from boiler import TZ, step, todays_start, minutes_for, load_state


class Fake:
    def __init__(self, on=False):
        self.on, self.said = on, []

    def say(self, t):
        self.said.append(t)

    def is_on(self):
        return self.on


D = dt.date(2026, 12, 1)
T = lambda h, m: dt.datetime(2026, 12, 1, h, m, tzinfo=TZ)
fresh = lambda: {"day": "2026-12-01", "manual": False, "done": False, "off_at": None}
w = lambda: (40, "test")

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART;VALUE=DATE:20261201
DTEND;VALUE=DATE:20261202
SUMMARY:boiler
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART:20261203T050000Z
DTEND:20261203T060000Z
SUMMARY:boiler 25
END:VEVENT
END:VCALENDAR"""

# calendar: all-day -> 20:30; timed -> its time + minutes from title
assert todays_start(ICS, D) == (T(20, 30), None)
s3 = todays_start(ICS, dt.date(2026, 12, 3))
assert s3[0].hour == 7 and s3[1] == 25
assert todays_start(ICS, dt.date(2026, 12, 2)) is None

# weather rules
assert minutes_for(25, 30) == 0 and minutes_for(12, 20) == 35 and minutes_for(2, 10) == 70

sched = (T(20, 30), None)
# before time: nothing
a = Fake(); s = step(T(20, 0), fresh(), a, sched, w); assert not s["done"] and a.said == []
# at time: turn on, schedule off
a = Fake(); s = step(T(20, 33), fresh(), a, sched, w)
assert a.said == ["turn on boiler"] and s["off_at"] == T(21, 13).isoformat()
# while ours is running (on): not treated as manual
a = Fake(on=True); s = step(T(20, 50), s, a, sched, w); assert not s["manual"] and a.said == []
# end: turn off
a = Fake(on=True); s = step(T(21, 15), s, a, sched, w); assert a.said == ["turn off boiler"] and s["off_at"] is None
# manual earlier in the day -> skip
a = Fake(on=True); s = step(T(7, 0), fresh(), a, sched, w); assert s["manual"]
a = Fake(); s = step(T(20, 31), s, a, sched, w); assert a.said == [] and not s["done"]
# sunny day -> 0 minutes, no command
a = Fake(); s = step(T(20, 31), fresh(), a, sched, lambda: (0, "sunny")); assert s["done"] and a.said == []
# too late (missed by >2h) -> skip
a = Fake(); s = step(T(23, 0), fresh(), a, sched, w); assert not s["done"] and a.said == []
print("all tests passed")
