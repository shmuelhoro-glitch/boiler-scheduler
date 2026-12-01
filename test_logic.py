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

DAYS = {"2026-12-01": {"time": "20:30", "minutes": None}, "2026-12-04": {"time": "12:00", "minutes": 25}}

# schedule from the app
assert todays_start(DAYS, D) == (T(20, 30), None)
s4 = todays_start(DAYS, dt.date(2026, 12, 4))
assert s4[0].hour == 12 and s4[1] == 25
assert todays_start(DAYS, dt.date(2026, 12, 2)) is None

# weather rules
assert minutes_for(25, 30) == 0 and minutes_for(12, 20) == 35 and minutes_for(12, 10) == 60 and minutes_for(2, 20) == 60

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
# ran at 13:18, then user picks 20:30 the same day -> runs again at 20:30
s = fresh(); s.update(done=True, done_for="13:18")
a = Fake(); s = step(T(20, 31), s, a, sched, w); assert a.said == ["turn on boiler"]
# manual turn-on after an earlier run still cancels the later one
s = fresh(); s.update(done=True, done_for="13:18")
a = Fake(on=True); s = step(T(18, 0), s, a, sched, w); assert s["manual"]
# 60 min -> no off command (Switcher stops itself), and our own "on" is not seen as manual
a = Fake(); s = step(T(20, 31), fresh(), a, sched, lambda: (60, "rain"))
assert a.said == ["turn on boiler"] and s["off_at"] is None
a = Fake(on=True); s = step(T(21, 0), s, a, sched, w); assert not s["manual"] and a.said == []
print("all tests passed")
