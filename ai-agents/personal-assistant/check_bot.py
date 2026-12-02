"""Check why the Telegram bot isn't answering. Run on the computer where the bot runs:

    python3 check_bot.py

It checks your .env settings, the Telegram token, the auto-start service, the log,
and sends you a test message. It never prints your secret keys.
"""

import os
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = "com.mzacademy.assistant-bot"
problems = 0


def ok(msg):
    print(f"  ✅ {msg}")


def bad(msg, fix):
    global problems
    problems += 1
    print(f"  ❌ {msg}\n     ➜ {fix}")


def note(msg):
    print(f"  ℹ️  {msg}")


print("\n1. Settings (.env)")
if not (HERE / ".env").exists():
    bad(".env file nai.", "cp .env.example .env  tarpor  open -e .env  diye values boshan.")
try:
    import requests
except ImportError:
    sys.exit("  ❌ 'requests' install kora nai ➜ python3 -m pip install -r requirements.txt")
if (HERE / ".env").exists():  # same rules as telegram_bot.py; existing environment wins
    for raw in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'"))
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OWNER = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_ID", "ANTHROPIC_API_KEY"):
    if os.environ.get(key, "").strip():
        ok(f"{key} set")
    else:
        bad(f"{key} khali.", {"TELEGRAM_OWNER_ID": "Bot ke /start pathan; bot je ID bole seta .env e likhun, "
                                                   "tarpor bot restart korun."}.get(key, "Value ta .env e boshan."))
if OWNER and not OWNER.lstrip("-").isdigit():
    bad(f"TELEGRAM_OWNER_ID ({OWNER}) number na.", "Shudhu number likhun (jemon 123456789), @username na.")
if not (HERE / "assistant_ids.json").exists():
    bad("Assistant setup kora hoy nai.", "python3 setup_assistant.py chalan.")

print("\n2. Telegram")
if TOKEN:
    api = f"https://api.telegram.org/bot{TOKEN}"

    def call(method, **params):
        try:
            return requests.post(f"{api}/{method}", json=params, timeout=20).json()
        except Exception as e:  # network problem
            return {"ok": False, "error_code": 0, "description": str(e).replace(TOKEN, "***")}

    me = call("getMe")
    if me.get("ok"):
        ok(f"Token thik ache — bot @{me['result']['username']}")
        hook = call("getWebhookInfo").get("result", {})
        if hook.get("url"):
            bad(f"Bot e webhook set kora ache ({hook['url']}); tai polling e message ashe na.",
                "Bot chalu korle eta nije muche jay. Onno kono service (jemon onno bot tool) "
                "ei token use korle seta bondho korun.")
        pending = hook.get("pending_update_count", 0)
        if pending:
            note(f"{pending} ta message Telegram e opekkha korche — bot chalu thakle egulo pabe na, "
                 "matlab bot ekhon cholche na.")
        probe = call("getUpdates", timeout=0, limit=1)
        if not probe.get("ok") and probe.get("error_code") == 409:
            note("Ei token diye arekta copy ekhon cholche (bhalo — jodi seta apnar auto-start service hoy). "
                 "Duita copy (Terminal + service, ba duita computer) chalale message hariye jay.")
        if OWNER.lstrip("-").isdigit():
            r = call("sendMessage", chat_id=int(OWNER), text="🔧 check_bot.py test: bot apnake message pathate pare ✅")
            if r.get("ok"):
                ok("Test message pathalam — Telegram e dekhun.")
            else:
                bad(f"Apnake message pathano gelo na: {r.get('description')}",
                    "Telegram e bot ke khule /start pathan, block thakle unblock korun, "
                    "ar TELEGRAM_OWNER_ID thik ache kina dekhun.")
    elif me.get("error_code") in (401, 404):
        bad("Telegram token ta bhul ba bad hoye geche.",
            "@BotFather e /mybots → apnar bot → API Token copy kore .env e boshan.")
    else:
        bad(f"Telegram e pouchano jacche na: {me.get('description')}", "Internet connection dekhun.")

print("\n3. Anthropic (AI)")
if sys.version_info < (3, 10):
    bad(f"Python {sys.version.split()[0]} — AI library er jonno Python 3.10 ba notun lage.",
        "python.org/downloads theke Python 3.12 install korun, tarpor Terminal notun kore khule: "
        "python3 -m pip install -r requirements.txt")
try:
    import anthropic
    anthropic.Anthropic().models.list(limit=1)
    ok("ANTHROPIC_API_KEY kaj korche")
except ImportError:
    bad("anthropic install nai.", "python3 -m pip install -r requirements.txt")
except Exception as e:
    bad(f"Anthropic API: {type(e).__name__}: {str(e)[:150]}",
        "console.anthropic.com e key ar billing credit check korun.")

print("\n4. Auto-start service (Mac)")
if platform.system() == "Darwin":
    home = Path.home()
    blocked = [home / d for d in ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")]
    if any(str(HERE).startswith(str(b) + "/") for b in blocked):
        bad(f"Bot er folder {HERE} — Desktop/Documents/Downloads/iCloud er bhitore. macOS auto-start "
            "service ke ei folder porte dey na, tai service chalu hoy na.",
            "Folder ta home e shoran (mv MZ-academy- ~/), tarpor oikhane ./install_mac_service.sh abar chalan.")
    out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        bad("Auto-start service install kora nai.", "./install_mac_service.sh chalan.")
    else:
        state = next((ln.split("=", 1)[1].strip() for ln in out.stdout.splitlines()
                      if ln.strip().startswith("state =")), "?")
        code = next((ln.split("=", 1)[1].strip() for ln in out.stdout.splitlines()
                     if "last exit code" in ln), "")
        (ok if state == "running" else note)(f"Service state: {state}" + (f", last exit: {code}" if code else ""))
else:
    note("Mac na — ei check bad dilam.")

print("\n5. Log (logs/bot.log er shesh line gulo)")
logf = HERE / "logs" / "bot.log"
if logf.exists():
    for line in logf.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]:
        print("     " + line)
else:
    note("Log file nai — service kokhono chalu hoy nai, ba folder access nai.")

print("\n" + ("🎉 Kono somossya paini." if not problems else f"⚠️  {problems} ta somossya paoa geche — upore ➜ fix gulo korun."))
print("Ei pura output ta copy kore Claude ke pathate paren.\n")
