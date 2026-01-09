#!/usr/bin/env python3
import os, json, csv, time
from flask import Flask, request, jsonify
import requests
from dotenv import load_dotenv
load_dotenv()

WA_TOKEN     = os.getenv("WA_TOKEN")
WA_PHONE_ID  = os.getenv("WA_PHONE_ID")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")
ADMIN_PHONE  = os.getenv("ADMIN_PHONE", os.getenv("RECIPIENT"))
CSV_PATH     = os.getenv("CSV_PATH_READINGS")

API_BASE     = f"https://graph.facebook.com/v24.0/{WA_PHONE_ID}/messages"
PENDING_PATH = "state/pending.json"

app = Flask(__name__)

# ------------- utilities -------------
def _load_pending():
    os.makedirs("state", exist_ok=True)
    if os.path.exists(PENDING_PATH):
        try:
            with open(PENDING_PATH) as f:
                return json.load(f)
        except:
            return {}
    return {}

def _save_pending(d):
    os.makedirs("state", exist_ok=True)
    with open(PENDING_PATH, "w") as f:
        json.dump(d, f, indent=2)

def _wa_post(payload):
    r = requests.post(
        API_BASE,
        headers={"Authorization": f"Bearer {WA_TOKEN}",
                 "Content-Type": "application/json"},
        json=payload, timeout=20
    )
    if r.status_code >= 400:
        print("❌ WA error:", r.status_code, r.text)
    return r

def _named_text(name, value):
    return {"type":"text","text":value,"parameter_name":name}

def notify_admin(text):
    return _wa_post({"messaging_product":"whatsapp",
                     "to": ADMIN_PHONE,
                     "text": {"body": text}})

def load_roster():
    rows = []
    if CSV_PATH and os.path.exists(CSV_PATH):
        with open(CSV_PATH, newline="") as f:
            rows = list(csv.DictReader(f))
    return rows

def pick_next(roster, exclude_phones):
    # simple first-available rule (you asked to keep “random next” for later)
    for r in roster:
        p = (r.get("phone") or "").strip()
        if p and p not in exclude_phones:
            return {"phone": p, "name": r.get("name","")}
    return None

# ------------- send helpers (for reassignment) -------------
def send_reading_assignment(to, name, reading, date):
    payload = {
        "messaging_product":"whatsapp",
        "to": to,
        "type":"template",
        "template":{
            "name":"sunday_assignment_en",
            "language":{"code":"en"},
            "components":[{
                "type":"body",
                "parameters":[
                    _named_text("name", name),
                    _named_text("reading", reading),
                    _named_text("date", date),
                ]
            }]
        }
    }
    _wa_post(payload)
    pen = _load_pending()
    pen.setdefault(to, {})
    pen[to]["reading"] = {
        "name": name, "reading": reading, "date": date,
        "status":"assigned", "ts": time.time()
    }
    _save_pending(pen)

def send_inside_assignment(to, name, date):
    payload = {
        "messaging_product":"whatsapp",
        "to": to,
        "type":"template",
        "template":{
            "name":"altar_service",
            "language":{"code":"en"},
            "components":[{
                "type":"body",
                "parameters":[
                    _named_text("name", name),
                    _named_text("date", date),
                ]
            }]
        }
    }
    _wa_post(payload)
    pen = _load_pending()
    pen.setdefault(to, {})
    pen[to]["inside"] = {
        "name": name, "date": date,
        "status":"assigned", "ts": time.time()
    }
    _save_pending(pen)

# ------------- routes -------------
@app.get("/")
def index():
    return "WhatsApp Reading Bot webhook is running!", 200

@app.route("/webhook", methods=["GET","POST"])
def webhook():
    # GET: verification
    if request.method == "GET":
        if request.args.get("hub.verify_token") == VERIFY_TOKEN:
            return request.args.get("hub.challenge",""), 200
        return "Forbidden", 403

    # POST: message events
    data = request.get_json(silent=True) or {}
    print("📩 Incoming:", json.dumps(data)[:1500])

    try:
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for m in value.get("messages", []):
                    from_phone = m.get("from") or ""
                    if from_phone and not from_phone.startswith("+"):
                        from_phone = f"+{from_phone}"

                    # normalize reply (button or text)
                    button_txt = (m.get("button") or {}).get("text")
                    interactive_title = ((m.get("interactive") or {})
                                          .get("button_reply") or {}).get("title")
                    text_body = (m.get("text") or {}).get("body","").strip()
                    raw = (button_txt or interactive_title or text_body).strip().lower()
                    if not raw:
                        continue

                    reply = None
                    if raw in ("yes", "confirmed"): reply = "yes"
                    elif raw in ("no", "declined"): reply = "no"
                    else: 
                        continue

                    pending = _load_pending()
                    slots = pending.get(from_phone, {})

                    # choose the most recent pending slot (reading vs inside)
                    candidate_key = None
                    best_ts = -1
                    for key in ("reading", "inside"):
                        if key in slots and slots[key].get("status") == "assigned":
                            if slots[key].get("ts", 0) > best_ts:
                                best_ts = slots[key]["ts"]
                                candidate_key = key

                    if not candidate_key:
                        notify_admin(f"ℹ️ {from_phone} replied '{raw}', but I don't have a pending assignment.")
                        continue

                    current = slots[candidate_key]

                    # apply action
                    if reply == "yes":
                        current["status"] = "confirmed"
                        slots[candidate_key] = current
                        pending[from_phone] = slots
                        _save_pending(pending)

                        if candidate_key == "reading":
                            notify_admin(f"✅ Confirmed (reading): {current['name']} ({from_phone}) — {current['reading']} on {current['date']}")
                        else:
                            notify_admin(f"✅ Confirmed (inside): {current['name']} ({from_phone}) — {current['date']}")
                    else:
                        # declined → reassign within the same track
                        current["status"] = "declined"
                        slots[candidate_key] = current
                        pending[from_phone] = slots
                        _save_pending(pending)

                        if candidate_key == "reading":
                            notify_admin(f"❌ Declined (reading): {current['name']} ({from_phone}) — {current['reading']} on {current['date']}. Reassigning…")
                            roster = load_roster()
                            nxt = pick_next(roster, exclude_phones={from_phone})
                            if nxt:
                                send_reading_assignment(nxt["phone"], nxt["name"], current["reading"], current["date"])
                                notify_admin(f"➡️ Reassigned reading to {nxt['name']} ({nxt['phone']}).")
                            else:
                                notify_admin("⚠️ No available backup in roster for reading.")
                        else:
                            notify_admin(f"❌ Declined (inside): {current['name']} ({from_phone}) — {current['date']}. Reassigning…")
                            roster = load_roster()
                            nxt = pick_next(roster, exclude_phones={from_phone})
                            if nxt:
                                send_inside_assignment(nxt["phone"], nxt["name"], current["date"])
                                notify_admin(f"➡️ Reassigned inside to {nxt['name']} ({nxt['phone']}).")
                            else:
                                notify_admin("⚠️ No available backup in roster for inside.")

    except Exception as e:
        print("Handler error:", e)

    return jsonify({"status":"ok"}), 200

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    print(f"🚀 Starting webhook server on port {port}…")
    app.run(host="0.0.0.0", port=port)

