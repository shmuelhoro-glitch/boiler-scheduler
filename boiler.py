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


# ---------- schedule (from the boiler app) ----------
def app_call(method: str, path: str, body=None):
    url = os.environ["APP_URL"].strip("﻿ /") + path
    try:
        r = requests.request(method, url, json=body, timeout=20,
                             headers={"x-pin": os.environ["APP_PIN"].strip("﻿ ")})
        r.raise_for_status()
        return r.json()
    except Exception as e:  # never print the URL/PIN
        sys.exit(f"app call failed: {type(e).__name__}")


def todays_start(days: dict, today: dt.date):
    """Return (start datetime, override minutes or None) for today, or None."""
    e = days.get(today.isoformat())
    if not e:
        return None
    h, m = map(int, e["time"].split(":"))
    return dt.datetime.combine(today, dt.time(h, m), TZ), e.get("minutes")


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
        s = {"day": today.isoformat(), "manual": False, "done": False, "note": s.get("note")}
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
    ours = state.get("ours_until") and now < dt.datetime.fromisoformat(state["ours_until"])
    if not state.get("off_at") and not ours and not state["manual"]:
        if assistant.is_on():
            state["manual"] = True
            state["note"] = f"היום ({now:%d/%m}): הדוד הופעל ידנית, ההפעלה האוטומטית בוטלה"
            print("  manual turn-on detected -> skipping today")

    # 3. scheduled run
    # (a new time picked after today's run counts as a new run)
    if schedule and not state["manual"] and not state.get("off_at") and not ours \
            and state.get("done_for") != f"{schedule[0]:%H:%M}":
        start, override = schedule
        late = (now - start).total_seconds() / 60
        if 0 <= late <= CONFIG["max_late_minutes"]:
            minutes, why = (override, "set by user") if override is not None else get_minutes()
            print(f"  scheduled run: {minutes} min ({why})")
            state["done"] = True
            state["done_for"] = f"{start:%H:%M}"
            how = "לפי בחירה" if override is not None else "לפי מזג האוויר"
            state["note"] = (f"היום ({now:%d/%m}): הופעל ב-{now:%H:%M} ל-{minutes} דקות ({how})" if minutes > 0
                             else f"היום ({now:%d/%m}): יום שמשי, לא היה צורך להפעיל")
            if minutes > 0:
                minutes = min(minutes, CONFIG["max_minutes"])
                assistant.say(CONFIG["assistant"]["on"])
                end = now + dt.timedelta(minutes=minutes)
                state["ours_until"] = (end + dt.timedelta(minutes=5)).isoformat()  # Google state lags a bit
                # the Switcher turns itself off after its own timer, so no off command is needed then
                if minutes < CONFIG["switcher_auto_off_minutes"]:
                    state["off_at"] = end.isoformat()
    return state


def main():
    now = dt.datetime.now(TZ)
    today = now.date()
    state = load_state(today)
    schedule = todays_start(app_call("GET", "/api/schedule")["days"], today)
    print(f"{now:%Y-%m-%d %H:%M} schedule={schedule} state={state}")
    before = (state.get("note"), state.get("off_at"))
    state = step(now, state, Assistant(), schedule, lambda: weather_minutes(today))
    STATE_FILE.write_text(json.dumps(state, indent=1))
    if (state.get("note"), state.get("off_at")) != before:  # the app needs off_at to wake us on time
        app_call("POST", "/api/status", {"text": state.get("note"), "off_at": state.get("off_at")})


if __name__ == "__main__":
    sys.exit(main())
