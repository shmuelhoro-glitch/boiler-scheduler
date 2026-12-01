"""Boiler scheduler: Google Calendar dates + Open-Meteo weather -> Google Assistant commands.

Runs every ~10 minutes (GitHub Actions). State is kept in state.json.
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Asia/Jerusalem")
ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
STATE_FILE = ROOT / "state.json"

# local runs: read KEY=value lines from .env (never committed)
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


# ---------- calendar ----------
def todays_start(ics_text: str, today: dt.date):
    """Return (start datetime, override minutes or None) for today's event, or None."""
    import icalendar
    import recurring_ical_events

    cal = icalendar.Calendar.from_ical(ics_text)
    events = recurring_ical_events.of(cal).at(today)
    best = None
    for ev in events:
        start = ev.get("DTSTART").dt
        title = str(ev.get("SUMMARY", ""))
        if isinstance(start, dt.datetime):
            start = start.astimezone(TZ) if start.tzinfo else start.replace(tzinfo=TZ)
            if start.date() != today:
                continue
        else:  # all-day event -> default time
            h, m = map(int, CONFIG["default_time"].split(":"))
            start = dt.datetime.combine(today, dt.time(h, m), TZ)
        num = re.search(r"\d+", title)
        override = int(num.group()) if num else None
        if best is None or start < best[0]:
            best = (start, override)
    return best


# ---------- weather ----------
def weather_minutes(today: dt.date) -> tuple[int, str]:
    loc = CONFIG["location"]
    r = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": loc["lat"], "longitude": loc["lon"],
            "daily": "shortwave_radiation_sum,temperature_2m_max",
            "timezone": "Asia/Jerusalem",
            "start_date": today.isoformat(), "end_date": today.isoformat(),
        },
        timeout=20,
    )
    r.raise_for_status()
    d = r.json()["daily"]
    rad, tmax = d["shortwave_radiation_sum"][0], d["temperature_2m_max"][0]
    return minutes_for(rad, tmax), f"radiation={rad}MJ/m2 tmax={tmax}C"


def minutes_for(radiation: float, tmax: float) -> int:
    minutes = CONFIG["duration_rules"][-1]["minutes"]
    for rule in CONFIG["duration_rules"]:  # sorted from sunniest down
        if radiation >= rule["min_radiation"]:
            minutes = rule["minutes"]
            break
    if minutes and tmax < CONFIG["cold_day"]["below_c"]:
        minutes += CONFIG["cold_day"]["extra_minutes"]
    return min(minutes, CONFIG["max_minutes"])


# ---------- assistant ----------
class Assistant:
    def __init__(self):
        from gassist_text import TextAssistant
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        creds = Credentials(
            None,
            refresh_token=os.environ["GOOGLE_REFRESH_TOKEN"],
            client_id=os.environ["GOOGLE_CLIENT_ID"],
            client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
            token_uri="https://oauth2.googleapis.com/token",
        )
        creds.refresh(Request())
        self._ta = TextAssistant(creds, language_code=CONFIG["assistant"]["language"], display=True)

    def say(self, text: str) -> str:
        txt, html = self._ta.assist(text)[:2]
        if isinstance(html, bytes):
            html = html.decode("utf-8", "ignore")
        html = re.sub(r"(?s)<(script|style).*?</\1>", " ", html or "")
        reply = txt or " ".join(re.sub(r"<[^>]+>", " ", html).split())
        print(f"  > {text!r} -> {reply!r}")
        return reply

    def is_on(self):
        reply = self.say(CONFIG["assistant"]["query"]).lower()
        a = CONFIG["assistant"]
        if any(w in reply for w in a["off_words"]):
            return False
        if any(w in reply for w in a["on_words"]):
            return True
        return None  # unknown -> don't act on it


# ---------- main logic ----------
def load_state(today: dt.date) -> dict:
    s = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    off_at = s.get("off_at")
    if s.get("day") != today.isoformat():
        s = {"day": today.isoformat(), "manual": False, "done": False}
    s["off_at"] = off_at  # a pending turn-off survives midnight
    return s


def step(now: dt.datetime, state: dict, assistant, schedule, get_minutes) -> dict:
    """One run. schedule = (start, override) or None. Returns updated state."""
    # 1. our own run has finished -> turn off
    if state.get("off_at") and now >= dt.datetime.fromisoformat(state["off_at"]):
        assistant.say(CONFIG["assistant"]["off"])
        state["off_at"] = None
        return state

    # 2. detect manual turn-on (on, and not by us)
    if not state.get("off_at") and not state["done"] and not state["manual"]:
        if assistant.is_on():
            state["manual"] = True
            print("  manual turn-on detected -> skipping today")

    # 3. scheduled run
    if schedule and not state["done"] and not state["manual"]:
        start, override = schedule
        late = (now - start).total_seconds() / 60
        if 0 <= late <= CONFIG["max_late_minutes"]:
            minutes, why = (override, "from event title") if override is not None else get_minutes()
            print(f"  scheduled run: {minutes} min ({why})")
            state["done"] = True
            if minutes > 0:
                assistant.say(CONFIG["assistant"]["on"])
                state["off_at"] = (now + dt.timedelta(minutes=minutes)).isoformat()
    return state


def main():
    now = dt.datetime.now(TZ)
    today = now.date()
    state = load_state(today)
    try:
        ics = requests.get(os.environ["CALENDAR_ICS_URL"].strip("﻿ \n\r\t"), timeout=20).text
    except Exception as e:  # never print the secret URL
        sys.exit(f"calendar fetch failed: {type(e).__name__}")
    schedule = todays_start(ics, today)
    print(f"{now:%Y-%m-%d %H:%M} schedule={schedule} state={state}")
    state = step(now, state, Assistant(), schedule, lambda: weather_minutes(today))
    STATE_FILE.write_text(json.dumps(state, indent=1))


if __name__ == "__main__":
    sys.exit(main())
