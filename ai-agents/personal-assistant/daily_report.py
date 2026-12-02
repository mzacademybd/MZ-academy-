"""Daily report sent by the Telegram bot: today's meetings, unread email, tasks, and
what the assistant did yesterday. Built on your computer from your own data —
nothing is sent or changed, so it needs no approval and costs no AI credit.

Try it in the terminal:   python3 daily_report.py
Settings (time, on/off) live in report_settings.json and are changed from Telegram:
    /report            send the report now
    /report_time 07:30 change the daily time (your computer's clock)
    /report_off        stop the daily report      /report_on   start it again
"""

import email
import imaplib
import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from email.header import decode_header, make_header
from pathlib import Path
from typing import Optional

import actions
import integrations

HERE = Path(__file__).parent
SETTINGS_FILE = HERE / "report_settings.json"
ACTION_LOG = HERE / "action_log.jsonl"
GROUP_FILE = HERE / "group_activity.json"  # only counts: no message text is stored
_lock = threading.Lock()


# ----------------------------------------------------------------------------- settings

def load_settings() -> dict:
    s = {"enabled": True, "time": os.environ.get("DAILY_REPORT_TIME", "08:00").strip() or "08:00",
         "last_sent": ""}
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text()))
        except ValueError:
            pass
    return s


def save_settings(**changes) -> dict:
    with _lock:
        s = load_settings()
        s.update(changes)
        SETTINGS_FILE.write_text(json.dumps(s, indent=2) + "\n")
        return s


def parse_time(text: str) -> "Optional[str]":
    """'7:30', '07:30', '19:05' -> 'HH:MM'; anything else -> None."""
    try:
        return datetime.strptime(text.strip(), "%H:%M").strftime("%H:%M")
    except ValueError:
        return None


def is_due(now: datetime, settings: dict) -> bool:
    """Due once a day, at or after the set time (also catches up if the Mac was asleep)."""
    return (settings.get("enabled", True)
            and settings.get("last_sent") != now.date().isoformat()
            and now.strftime("%H:%M") >= settings.get("time", "08:00"))


# ----------------------------------------------------------------------------- sections

def _section(title: str, build) -> str:
    try:
        body = build()
    except (actions.ActionError, integrations.IntegrationError) as e:
        body = f"  (pawa jayni: {str(e).split('.')[0]})"
    except Exception as e:  # one broken source must not stop the whole report
        body = f"  (error: {type(e).__name__})"
    return f"{title}\n{body}"


def meetings_today() -> str:
    cal = integrations.google_service("calendar", "v3")
    start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    res = integrations._google_call(cal.events().list(
        calendarId="primary", timeMin=start.isoformat(),
        timeMax=(start + timedelta(days=1)).isoformat(),
        singleEvents=True, orderBy="startTime", maxResults=20))
    lines = []
    for ev in res.get("items", []):
        when = ev["start"].get("dateTime")
        when = datetime.fromisoformat(when).astimezone().strftime("%H:%M") if when else "Sara din"
        lines.append(f"  • {when} — {ev.get('summary', '(no title)')}")
    return "\n".join(lines) or "  Aaj kono meeting nai."


def unread_email(limit: int = 5) -> str:
    address, password = actions._gmail_login()
    with imaplib.IMAP4_SSL(actions.IMAP_HOST, timeout=30) as imap:
        imap.login(address, password)
        imap.select("INBOX", readonly=True)  # never marks anything as read
        _, data = imap.search(None, "UNSEEN")
        ids = data[0].split()
        lines = [f"  {len(ids)} ta unread email" + (":" if ids else ".")]
        for mid in ids[-limit:][::-1]:
            _, msg_data = imap.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
            msg = email.message_from_bytes(msg_data[0][1])
            sender = str(make_header(decode_header(msg.get("From", "")))).split("<")[0].strip(' "')
            subject = str(make_header(decode_header(msg.get("Subject", "")))) or "(no subject)"
            lines.append(f"  • {sender[:30]} — {subject[:70]}")
    return "\n".join(lines)


def open_tasks(limit: int = 10) -> str:
    tasks = [t for t in actions._load_tasks() if not t.get("done")]
    if not tasks:
        return "  Kono open task nai. 🎉"
    today = date.today().isoformat()

    def tag(t):
        due = (t.get("due") or "")[:10]
        if due and due < today:
            return "⚠️ overdue"
        if due == today:
            return "📌 aaj"
        return f"due {due}" if due else ""

    order = {"high": 0, "normal": 1, "low": 2}
    tasks.sort(key=lambda t: ((t.get("due") or "9999")[:10], order.get(t.get("priority"), 1)))
    lines = [f"  #{t['id']} {t['title']}" + (f"  ({tag(t)})" if tag(t) else "") for t in tasks[:limit]]
    if len(tasks) > limit:
        lines.append(f"  …ar {len(tasks) - limit} ta (/tasks)")
    return "\n".join(lines)


def yesterday_actions() -> str:
    if not ACTION_LOG.exists():
        return "  Kono kaj hoyni."
    day = (date.today() - timedelta(days=1)).isoformat()
    done, rejected = [], 0
    for line in ACTION_LOG.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not e.get("time", "").startswith(day):
            continue
        if e.get("decision") == "approved":
            done.append(f"  • {e['action']}: {e.get('result', '').splitlines()[0][:70] if e.get('result') else ''}")
        elif e.get("decision") == "rejected":
            rejected += 1
    if not done and not rejected:
        return "  Kono kaj hoyni."
    return "\n".join(done[-10:] + ([f"  ({rejected} ta kaj apni reject korechilen)"] if rejected else []))


def record_group_message(title: str, user_id) -> None:
    with _lock:
        try:
            data = json.loads(GROUP_FILE.read_text()) if GROUP_FILE.exists() else {}
        except ValueError:
            data = {}
        day = data.setdefault(date.today().isoformat(), {})
        g = day.setdefault(title, {"messages": 0, "people": []})
        g["messages"] += 1
        if user_id is not None and user_id not in g["people"]:
            g["people"].append(user_id)
        keep = sorted(data)[-14:]  # two weeks is plenty
        GROUP_FILE.write_text(json.dumps({k: data[k] for k in keep}, indent=1, ensure_ascii=False))


def group_activity() -> str:
    day = (date.today() - timedelta(days=1)).isoformat()
    data = json.loads(GROUP_FILE.read_text()).get(day, {}) if GROUP_FILE.exists() else {}
    if not data:
        return "  Gotokal kono group e message ashe nai (ba bot bondho chilo)."
    return "\n".join(f"  • {title}: {g['messages']} ta message, {len(g['people'])} jon"
                     for title, g in sorted(data.items(), key=lambda kv: -kv[1]["messages"]))


def build_report() -> str:
    today = datetime.now().strftime("%A, %d %B %Y")
    parts = [f"📊 Aajker report — {today}",
             _section("📅 Aajker meeting", meetings_today),
             _section("✉️ Inbox", unread_email),
             _section("✅ Open task", open_tasks),
             _section("👥 Gotokal group activity", group_activity),
             _section("📝 Gotokal assistant ja korechilo", yesterday_actions),
             "Kono kaj korte chaile likhe pathan. /report_time HH:MM diye shomoy bodlan."]
    return "\n\n".join(parts)


# ----------------------------------------------------------------------------- scheduler

def run_scheduler(send_report, check_every: int = 30) -> None:
    """Call send_report(text) once a day at the set time. Runs forever (in a thread)."""
    while True:
        try:
            now = datetime.now()
            if is_due(now, load_settings()):
                save_settings(last_sent=now.date().isoformat())  # mark first: never double-send
                send_report(build_report())
        except Exception as e:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), f"daily report failed: {e}", flush=True)
        time.sleep(check_every)


if __name__ == "__main__":
    import telegram_bot  # noqa: F401  (loads .env)
    print(build_report())
