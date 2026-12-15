#!/usr/bin/env python3
"""
Watch the Stadt Heilbronn Ausländerbehörde eTermin page for
"residence permit > issue of a residence permit" appointments and send a
Telegram message when a new day within the next WINDOW_DAYS days opens up.

Uses only the Python standard library.

Usage:
    python termin_bot.py              check and notify about new days (normal run)
    python termin_bot.py --status     also send the current status even if nothing is new
    python termin_bot.py --dry-run    print what would be sent; don't send or save state
    python termin_bot.py --chat-id    print chat IDs of people who messaged your bot

Environment:
    TELEGRAM_BOT_TOKEN   token from @BotFather
    TELEGRAM_CHAT_ID     your chat ID (get it with --chat-id)
    WINDOW_DAYS          optional, defaults to 120
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

# --- What to watch -----------------------------------------------------------
WEBID = "qtermin-stadtheilbronn-abh"
SERVICE_ID = 144511  # residence permit > issue of a residence permit
SERVICE_NAME = "Issue of a residence permit"
DURATION_MIN = 20
# servicegroupid opens the page with only the "residence permit" group shown.
BOOKING_URL = f"https://www.etermin.net/{WEBID}?lang=en&servicegroupid=63091"
API_URL = "https://www.etermin.net/api/timeslots"

WINDOW_DAYS = int(os.environ.get("WINDOW_DAYS") or 120)
STATE_FILE = Path(__file__).with_name("state.json")

# Same query parameters the booking page sends.
BASE_PARAMS = {
    "serviceid": SERVICE_ID,
    "capacity": 1,
    "caching": "false",
    "duration": DURATION_MIN,
    "cluster": "false",
    "slottype": 0,
    "fillcalendarstrategy": 0,
    "showavcap": "false",
    "appfuture": 270,
    "appdeadline": 480,
    "appdeadlinewm": 1,
    "oneoff": "null",
    "msdcm": 0,
    "calendarid": "",
}
HEADERS = {
    "webid": WEBID,  # the API refuses requests without it
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def today_in_germany() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Berlin")).date()
    except Exception:  # no tz database (e.g. plain Windows Python)
        return date.today()


def http_get_json(url: str, headers: dict, attempts: int = 3):
    last_error: Exception | None = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
            return json.loads(body)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_error = e
            if i < attempts - 1:
                time.sleep(5 * (i + 1))
    raise RuntimeError(f"Request failed after {attempts} attempts: {url}\n{last_error}")


def fetch_timeslots(day: date, rangesearch: bool) -> list[dict]:
    params = {"date": day.isoformat(), **BASE_PARAMS}
    if rangesearch:
        params["rangesearch"] = 1
    else:
        params["tz"] = params["tzaccount"] = "W. Europe Standard Time"
    data = http_get_json(f"{API_URL}?{urllib.parse.urlencode(params)}", HEADERS)
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected API response: {str(data)[:300]}")
    return data


def first_of_next_month(d: date) -> date:
    return date(d.year + d.month // 12, d.month % 12 + 1, 1)


def available_days(start: date, until: date) -> list[date]:
    """All bookable days from `start`. With rangesearch the API returns the
    days of the first month (from `start`) that has availability, so keep
    asking month by month while we're still before `until`."""
    days: set[date] = set()
    cursor = start
    while cursor <= until:
        found = {date.fromisoformat(s["start"][:10]) for s in fetch_timeslots(cursor, True)}
        if not found:
            break
        days |= found
        cursor = first_of_next_month(max(found))
    return sorted(days)


def times_on(day: date) -> list[str]:
    slots = fetch_timeslots(day, rangesearch=False)
    return sorted({s["start"][11:16] for s in slots if s.get("start", "")[:10] == day.isoformat()})


def fmt_day(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m.%Y}"


# --- Telegram ----------------------------------------------------------------
def telegram(method: str, payload: dict | None = None):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(payload).encode() if payload else None
    try:
        with urllib.request.urlopen(url, data=data, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Telegram {method} failed: {e.code} {e.read().decode()[:300]}")


def send_message(text: str) -> None:
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not chat_id:
        raise SystemExit("TELEGRAM_CHAT_ID is not set (run with --chat-id to find it)")
    telegram(
        "sendMessage",
        {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
    )


def print_chat_ids() -> None:
    updates = telegram("getUpdates").get("result", [])
    chats = {}
    for u in updates:
        msg = u.get("message") or u.get("edited_message") or {}
        chat = msg.get("chat")
        if chat:
            chats[chat["id"]] = chat.get("username") or chat.get("first_name") or chat.get("title")
    if not chats:
        print("No messages found. Open your bot in Telegram, press Start / send it any message, then run this again.")
    for cid, name in chats.items():
        print(f"chat id: {cid}   (@{name})")


# --- State -------------------------------------------------------------------
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


# --- Main --------------------------------------------------------------------
def build_message(today: date, cutoff: date, in_window: list[date], new_days: set[date],
                  earliest: date | None) -> str:
    if not in_window:
        if earliest:
            when = f"{fmt_day(earliest)} (in {(earliest - today).days} days)"
        else:
            when = "none bookable right now"
        return (
            f"ℹ️ <b>Termin bot is running</b>\n"
            f"{SERVICE_NAME}: no slot within {WINDOW_DAYS} days (until {cutoff:%d.%m.%Y}).\n"
            f"Earliest: {when}"
        )

    first = in_window[0]
    times = times_on(first)
    lines = [
        "🚨 <b>New Ausländerbehörde Heilbronn appointment!</b>" if new_days
        else "📅 <b>Ausländerbehörde Heilbronn status</b>",
        f"{SERVICE_NAME}",
        "",
        f"Earliest: <b>{fmt_day(first)}</b> (in {(first - today).days} days)",
    ]
    if times:
        lines.append("Times: " + ", ".join(times))
    others = in_window[1:]
    if others:
        shown = [f"{d:%d.%m}" + (" 🆕" if d in new_days else "") for d in others[:15]]
        more = f" +{len(others) - 15} more" if len(others) > 15 else ""
        lines.append(f"Other days within {WINDOW_DAYS} days: " + ", ".join(shown) + more)
    lines += [
        "",
        f'👉 <b><a href="{html.escape(BOOKING_URL)}">OPEN BOOKING PAGE</a></b>',
        "Tick “issue of a residence permit” → set 1 → Continue to appointment selection",
        "",
        html.escape(BOOKING_URL),
    ]
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a non-UTF-8 codepage
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true", help="send the current status even if nothing is new")
    ap.add_argument("--dry-run", action="store_true", help="print instead of sending; don't save state")
    ap.add_argument("--chat-id", action="store_true", help="list chat IDs that have messaged the bot")
    args = ap.parse_args()

    if args.chat_id:
        print_chat_ids()
        return 0

    today = today_in_germany()
    cutoff = today + timedelta(days=WINDOW_DAYS)
    days = available_days(today, cutoff)
    earliest = days[0] if days else None
    in_window = [d for d in days if d <= cutoff]

    state = load_state()
    previously = {date.fromisoformat(d) for d in state.get("days_in_window", [])}
    new_days = {d for d in in_window if d not in previously}

    print(f"Today {today}, window until {cutoff}. Earliest: {earliest or 'none'}. "
          f"In window: {[d.isoformat() for d in in_window]}. New: {sorted(d.isoformat() for d in new_days)}")

    if new_days or args.status:
        text = build_message(today, cutoff, in_window, new_days, earliest)
        if args.dry_run:
            print("--- message ---\n" + text)
        else:
            send_message(text)
            print("Telegram message sent.")

    if not args.dry_run:
        save_state({
            "earliest": earliest.isoformat() if earliest else None,
            "days_in_window": [d.isoformat() for d in in_window],
        })
    return 0


if __name__ == "__main__":
    sys.exit(main())
