#!/usr/bin/env python3
import os, json, argparse, time, requests
from dotenv import load_dotenv

load_dotenv()

WA_TOKEN    = os.getenv("WA_TOKEN")
WA_PHONE_ID = os.getenv("WA_PHONE_ID")
API_BASE    = f"https://graph.facebook.com/v24.0/{WA_PHONE_ID}/messages"

PENDING_PATH = "state/pending.json"

def _load_pending():
    os.makedirs("state", exist_ok=True)
    if os.path.exists(PENDING_PATH):
        try:
            with open(PENDING_PATH) as f:
                return json.load(f)
        except:
            return {}
    return {}

def _save_pending(data):
    os.makedirs("state", exist_ok=True)
    with open(PENDING_PATH, "w") as f:
        json.dump(data, f, indent=2)

def _wa_post(payload):
    r = requests.post(
        API_BASE,
        headers={"Authorization": f"Bearer {WA_TOKEN}",
                 "Content-Type": "application/json"},
        json=payload, timeout=20
    )
    if r.status_code >= 400:
        print("❌ API error", r.status_code)
        print(r.text)
        raise SystemExit(1)
    return r.json()

def _named_text(name, value):
    return {"type": "text", "text": value, "parameter_name": name}

def send_inside_assignment(to, name, date):
    # altar_service(name, date) — exactly TWO named params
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
    resp = _wa_post(payload)

    pen = _load_pending()
    pen.setdefault(to, {})
    pen[to]["inside"] = {
        "name": name,
        "date": date,
        "status": "assigned",
        "ts": time.time()
    }
    _save_pending(pen)
    print(f"✅ Inside assignment sent to {to} — {date}")
    return resp

def send_inside_reminder(to, name, date):
    # Reuse the same template as a reminder (buttons stay the same)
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
    resp = _wa_post(payload)
    print(f"✅ Inside reminder sent to {to} — {date}")
    return resp

def main():
    ap = argparse.ArgumentParser(description="Send WhatsApp *inside/altar* messages")
    ap.add_argument("--to", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--reminder", action="store_true",
                    help="send reminder instead of assignment")

    args = ap.parse_args()
    if args.reminder:
        send_inside_reminder(args.to, args.name, args.date)
    else:
        send_inside_assignment(args.to, args.name, args.date)

if __name__ == "__main__":
    main()

