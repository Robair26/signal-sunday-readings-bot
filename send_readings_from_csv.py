#!/usr/bin/env python3
import os, sys, json, requests
from datetime import datetime, timedelta
import pandas as pd

# Load .env from current folder
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except Exception:
    pass

WA_TOKEN  = os.getenv("WA_TOKEN")
WA_PHONE  = os.getenv("WA_PHONE_ID")
TPL_NAME  = os.getenv("WA_TEMPLATE_READINGS_ASSIGN", "sunday_assignment_en")
CSV_PATH  = os.getenv("CSV_PATH_READINGS", os.path.join(os.path.dirname(__file__),"reading_schedule.csv"))
LANG_CODE = os.getenv("LANG_CODE", "en")

DATE_FORMATS = ("%m/%d/%Y","%-m/%-d/%Y","%A, %B %d, %Y","%a, %B %d, %Y","%B %d, %Y")

def parse_date(s: str):
    s = (s or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    raise ValueError(f"Unrecognized date format: {s!r}")

def upcoming_sunday(today=None):
    d = (today or datetime.today().date())
    return d + timedelta(days=(6 - d.weekday()) % 7)  # Sunday=6

def e164_digits(raw: str, cc="1"):
    d = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if not d: return ""
    return d if d.startswith(cc) else cc + d

def wa_send_template(to_digits: str, tpl_name: str, params: list):
    url = f"https://graph.facebook.com/v22.0/{WA_PHONE}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_digits,
        "type": "template",
        "template": {
            "name": tpl_name,
            "language": {"code": LANG_CODE},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": str(v)} for v in params]
            }]
        }
    }
    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
        json=payload, timeout=30,
    )
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {"raw": r.text}

def load_csv(path: str) -> pd.DataFrame:
    need = {"Date","Pauline","Pauline_Phone","Catholic","Catholic_Phone","Acts","Acts_Phone"}
    df = pd.read_csv(path, dtype=str).fillna("")
    missing = need - set(df.columns)
    if missing:
        raise RuntimeError(f"CSV missing columns: {', '.join(sorted(missing))}")
    df["_date"] = df["Date"].apply(parse_date)
    return df

def people_for_row(row) -> list:
    roles = [
        ("Pauline",  "Pauline",  "Pauline",  "Pauline_Phone"),
        ("Catholic", "Catholic", "Catholic", "Catholic_Phone"),
        ("Acts",     "Acts",     "Acts",     "Acts_Phone"),
    ]
    ppl = []
    for _, label, name_col, phone_col in roles:
        ppl.append({
            "reading": label,
            "name": (row.get(name_col,"") or "").strip(),
            "phone": (row.get(phone_col,"") or "").strip(),
        })
    return ppl

def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("preview","send"):
        print("Usage: python3 send_readings_from_csv.py [preview|send] [optional: mm/dd/YYYY]")
        sys.exit(1)
    mode = sys.argv[1]
    target_date = parse_date(sys.argv[2]) if len(sys.argv) >= 3 else upcoming_sunday()
    date_str = target_date.strftime("%A, %B %d, %Y")

    df = load_csv(CSV_PATH)
    row = df.loc[df["_date"] == target_date]
    if row.empty:
        print(f"No row found for {target_date} in CSV.")
        sys.exit(0)
    row = row.iloc[0]

    people = people_for_row(row)

    print(f"\n=== {mode.upper()} READINGS ASSIGNMENT for {date_str} ===")
    missing_numbers, sent, failed, duplicates = [], [], [], set()

    # warn if same phone under different names
    seen = {}
    for p in people:
        ph = e164_digits(p["phone"])
        if ph:
            prev = seen.get(ph)
            if prev and prev != p["name"]:
                duplicates.add((ph, prev, p["name"]))
            seen[ph] = p["name"]

    for p in people:
        name = p["name"]
        reading = p["reading"]
        digits = e164_digits(p["phone"])

        if not name:  # empty name — skip silently
            continue
        if not digits:
            missing_numbers.append((reading, name))
            print(f"-> SKIP {reading}: {name} (no phone)")
            continue

        params = [name, reading, date_str]  # must match your template vars order
        print(f"\n-> {reading}: {name} ({digits})")
        print("   params:", params)

        if mode == "send":
            status, resp = wa_send_template(digits, TPL_NAME, params)
            if 200 <= status < 300:
                print("   SENT ✔", json.dumps(resp, ensure_ascii=False))
                sent.append((reading, name, digits))
            else:
                print("   FAILED ✖", status, json.dumps(resp, ensure_ascii=False))
                failed.append((reading, name, digits, status, resp))

    if mode == "send":
        print("\n=== Summary ===")
        if duplicates:
            print("Possible duplicates (same phone for different names):")
            for ph, a, b in sorted(duplicates):
                print(f"  - {ph}: '{a}' and '{b}'")
        print("Missing numbers:", missing_numbers)
        print("Sent:", sent)
        print("Failed:", [(r,n,ph,s) for (r,n,ph,s,_) in failed])

if __name__ == "__main__":
    main()

