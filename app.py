import os, csv, pytz, random
from datetime import datetime, timedelta
from flask import Flask, request, jsonify
import yaml
from signal_client import send_text, receive_once

app = Flask(__name__)

CFG = yaml.safe_load(open("config.yml"))
TZ = pytz.timezone(CFG.get("timezone","America/Los_Angeles"))
COOLDOWN_DAYS = int(CFG.get("cooldown_days",14))
ROLES = ["pauline","catholic","acts"]

def upcoming_sunday(today=None):
    today = today or datetime.now(TZ).date()
    days_ahead = (6 - today.weekday()) % 7
    return today + timedelta(days=days_ahead)

def date_human(d):
    # e.g., Oct 5, 2025
    return d.strftime("%b %-d, %Y") if hasattr(d, "strftime") else str(d)

def load_roster():
    with open("roster.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def load_history():
    try:
        with open("history.csv", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []

def append_history(row):
    exists = os.path.exists("history.csv")
    with open("history.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date","role","phone","status"])
        if not exists: w.writeheader()
        w.writerow(row)

def on_cooldown(history, phone, role, sunday_date):
    declines = [h for h in history if h["phone"]==phone and h["role"]==role and h["status"]=="declined"]
    if not declines: return False
    last_decline = max([h["date"] for h in declines])
    try:
        last_dt = datetime.fromisoformat(last_decline).date()
    except:
        return False
    return (sunday_date - last_dt).days < COOLDOWN_DAYS

def days_since_last_confirm(history, phone, role, sunday_date):
    confirms = [h for h in history if h["phone"]==phone and h["role"]==role and h["status"]=="confirmed"]
    if not confirms: return 10**9
    last = max([h["date"] for h in confirms])
    try:
        last_dt = datetime.fromisoformat(last).date()
    except:
        return 10**9
    return (sunday_date - last_dt).days

def choose_for_role(roster, history, role, sunday_date):
    candidates = [p for p in roster if p["role"].lower()==role]
    eligible = [p for p in candidates if not on_cooldown(history, p["phone"], role, sunday_date)]
    if not eligible: return None
    # fairness: prefer longest since last confirmed, then random tie-break
    eligible.sort(key=lambda p: (-days_since_last_confirm(history, p["phone"], role, sunday_date), random.random()))
    return eligible[0]

def dm_assignment(name, phone, role, date_str):
    body = f"""⛪ Sunday — {date_str}
Hi {name}, you're assigned to read the {role.title()}.
Please reply YES or NO."""
    send_text(phone, body)

def dm_reminder(name, phone, role, date_str):
    body = f"""Gentle reminder for {date_str}, {name} — your assignment is {role.title()}.
Please reply YES or NO."""
    send_text(phone, body)

@app.post("/assign")
def assign_route():
    sunday = upcoming_sunday()
    date_str = date_human(sunday)
    roster = load_roster()
    history = load_history()
    result = {}
    used_phones = set([h["phone"] for h in history if h["date"]==str(sunday) and h["status"] in ("assigned","confirmed")])
    for role in ROLES:
        pick = choose_for_role(roster, history, role, sunday)
        # avoid double-assigning same person to multiple roles that day
        if pick and pick["phone"] in used_phones:
            # try next eligible if available
            others = [p for p in roster if p["role"].lower()==role and p["phone"]!=pick["phone"] and not on_cooldown(history, p["phone"], role, sunday)]
            pick = others[0] if others else pick
        if not pick:
            result[role] = None
            continue
        append_history({"date": str(sunday), "role": role, "phone": pick["phone"], "status": "assigned"})
        dm_assignment(pick["name"], pick["phone"], role, date_str)
        result[role] = pick["phone"]
        used_phones.add(pick["phone"])
    return jsonify({"assigned": result})

@app.post("/remind")
def remind_route():
    sunday = upcoming_sunday()
    date_str = date_human(sunday)
    roster = load_roster()
    history = load_history()
    pending = [h for h in history if h["date"]==str(sunday) and h["status"]=="assigned"]
    out = []
    for h in pending:
        person = next((p for p in roster if p["phone"]==h["phone"]), None)
        if not person: continue
        dm_reminder(person["name"], person["phone"], h["role"], date_str)
        out.append(person["phone"])
    return jsonify({"reminded": out})

@app.post("/signal/webhook")
def signal_webhook():
    # Expected payload from bbernhard/signal-cli-rest-api callback:
    # { "envelope": { "source": "+1...", "dataMessage": {"message": "YES"} } }
    data = request.get_json(force=True, silent=True) or {}
    try:
        env = data.get("envelope") or {}
        src = env.get("source")
        msg = (env.get("dataMessage") or {}).get("message","").strip().upper()
        sunday = upcoming_sunday()
        if msg in ("YES","NO") and src:
            history = load_history()
            pending = [h for h in history if h["date"]==str(sunday) and h["phone"]==src and h["status"]=="assigned"]
            role = pending[0]["role"] if pending else None
            if not role:
                send_text(src, "Thanks! (No pending assignment found.)")
                return jsonify({"ok": True})
            if msg == "YES":
                append_history({"date": str(sunday), "role": role, "phone": src, "status": "confirmed"})
                send_text(src, "Awesome — see you Sunday 🙏")
            else:
                append_history({"date": str(sunday), "role": role, "phone": src, "status": "declined"})
                # reassign
                roster = load_roster(); history = load_history()
                # exclude the decliner
                others = [p for p in roster if p["role"].lower()==role and p["phone"]!=src and not on_cooldown(history, p["phone"], role, sunday)]
                pick = None
                if others:
                    others.sort(key=lambda p: (-days_since_last_confirm(history, p["phone"], role, sunday), random.random()))
                    pick = others[0]
                if pick:
                    append_history({"date": str(sunday), "role": role, "phone": pick["phone"], "status": "assigned"})
                    dm_assignment(pick["name"], pick["phone"], role, date_human(sunday))
                    send_text(src, "No worries — I'll ask someone else and try you again later ❤️")
                else:
                    send_text(src, "Thanks — no eligible replacement found right now, I'll notify the coordinator.")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200

@app.get("/signal/poll")
def signal_poll():
    code, payload = receive_once(timeout_ms=5000)
    return jsonify({"code": code, "payload": payload})

if __name__ == "__main__":
    port = int(os.environ.get("PORT","8080"))
    app.run(host="0.0.0.0", port=port)

