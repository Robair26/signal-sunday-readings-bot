#!/usr/bin/env python3
"""
send_whatsapp.py

CLI + helper functions for sending WhatsApp messages for the Sunday Check-In bot.

Responsibilities:
  - Provide send_free_text(to, text) for other modules (e.g. process_inbound.py)
  - CLI subcommands:
      * assign   – send assignment message (Pauline / Catholic / Acts / serving inside)
      * reminder – send reminder message
      * notify   – generic admin notification text
  - When sending an assignment, set assignments.confirm_expires_at so that
    replies after 12:00 AM (midnight) are rejected by process_inbound.py.

WhatsApp Cloud API:
  - Uses environment variables:
      WA_ACCESS_TOKEN      – your permanent access token from Meta
      WA_PHONE_NUMBER_ID   – the phone number ID (not the phone number itself)
"""

import argparse
import json
import sqlite3
import sys
import os
import datetime
from pathlib import Path
import zoneinfo

# Try to import requests; if missing, we fall back to a "dry-run" mode
try:
    import requests  # type: ignore
except ImportError:
    requests = None

# ---------------------------------------------------------------------------
# Timezone / DB paths
# ---------------------------------------------------------------------------

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = Path("data/bot.db")
PENDING_PATH = Path("state/pending.json")


# ---------------------------------------------------------------------------
# Expiry helper (MUST match the logic in process_inbound.py)
# ---------------------------------------------------------------------------

def compute_expiry_from_sent(sent_at: datetime.datetime | None) -> str:
    """
    Returns an ISO 8601 string for the confirmation expiry.

    Rule: expiry is **12:00 AM (midnight) the same night the message is sent**.
    - If the message is sent Tuesday 9:00 PM → expires at Wednesday 00:00.
    - If it's sent Wednesday 10:00 AM       → expires at Thursday 00:00.
    - If we don't know sent_at, we fall back to "now" as the send time.
    """
    if sent_at is None:
        sent_at = datetime.datetime.now(TZ)

    # Normalize to LA timezone
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=TZ)
    else:
        sent_at = sent_at.astimezone(TZ)

    # Midnight (start of next day) in LA
    next_day = sent_at.date() + datetime.timedelta(days=1)
    expiry_dt = datetime.datetime.combine(next_day, datetime.time(0, 0), tzinfo=TZ)
    return expiry_dt.isoformat()


# ---------------------------------------------------------------------------
# Low-level send function – calls WhatsApp Cloud API with logging
# ---------------------------------------------------------------------------

def send_free_text_impl(to: str, text: str):
    """
    Actual sending hook.

    Uses WhatsApp Cloud API (https://graph.facebook.com/vXX.X/{PHONE_NUMBER_ID}/messages).

    Env vars required for real sending:
      - WA_ACCESS_TOKEN
      - WA_PHONE_NUMBER_ID

    If those or 'requests' are missing, we fall back to a dry-run that just prints.
    """
    to = (to or "").strip()
    if not to:
        print("[send_whatsapp] ERROR: missing destination phone", file=sys.stderr)
        return

    access_token = os.getenv("WA_ACCESS_TOKEN")
    phone_number_id = os.getenv("WA_PHONE_NUMBER_ID")

    if requests is None:
        print("[send_whatsapp] WARNING: 'requests' library not installed – dry-run only.")
        print(f"[send_whatsapp] SEND (dry-run) → {to}: {text}")
        return

    if not access_token or not phone_number_id:
        print("[send_whatsapp] WARNING: WA_ACCESS_TOKEN or WA_PHONE_NUMBER_ID not set – dry-run only.")
        print(f"[send_whatsapp] SEND (dry-run) → {to}: {text}")
        return

    url = f"https://graph.facebook.com/v21.0/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {
            "preview_url": False,
            "body": text,
        },
    }

    print(f"[send_whatsapp] POST → {url}")
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
    except Exception as e:
        print(f"[send_whatsapp] ERROR: request to Meta failed: {e}", file=sys.stderr)
        return

    print(f"[send_whatsapp] HTTP status from Meta: {resp.status_code}")

    # Try to decode JSON so we see any error details
    try:
        data = resp.json()
        print("[send_whatsapp] Meta response JSON:")
        print(json.dumps(data, indent=2))
    except ValueError:
        print("[send_whatsapp] Meta raw response text:")
        print(resp.text)
        data = None

    if resp.status_code != 200:
        print("[send_whatsapp] ERROR: Meta did NOT accept this message.", file=sys.stderr)
        return

    # If we get here, Meta accepted the message. Delivery from Meta → device
    # is out of our control, but at least we know the API call worked.


# This is what the rest of the project imports
def send_free_text(to: str, text: str):
    return send_free_text_impl(to, text)


# ---------------------------------------------------------------------------
# Helpers for pending.json
# ---------------------------------------------------------------------------

def _normalize_phone(phone: str) -> str:
    phone = (phone or "").strip()
    if not phone:
        return phone
    if not phone.startswith("+"):
        phone = "+" + phone
    return phone


def _load_pending() -> dict:
    """
    pending.json structure (dict):

        {
          "+1323...": {
              "reading": {
                  "name": "...",
                  "reading": "Pauline",
                  "date": "Nov 24, 2025",
                  ...
              }
          },
          "+1...": {
              "inside": { ... }
          }
        }
    """
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)

    if not PENDING_PATH.exists():
        return {}

    try:
        with PENDING_PATH.open() as f:
            data = json.load(f)
    except Exception as e:
        print("[send_whatsapp] failed to load pending.json:", e, file=sys.stderr)
        return {}

    if isinstance(data, dict):
        return data

    # If it was a list for some historic reason, normalize to dict
    mapped = {}
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            phone = item.get("phone") or item.get("from_phone")
            if not phone:
                continue
            mapped[phone] = item
        return mapped

    return {}


def _save_pending(data: dict):
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with PENDING_PATH.open("w") as f:
            json.dump(data, f, indent=2)
        print("[send_whatsapp] pending.json updated")
    except Exception as e:
        print("[send_whatsapp] failed to save pending.json:", e, file=sys.stderr)


# ---------------------------------------------------------------------------
# DB helper – set confirm_expires_at on assignments row
# ---------------------------------------------------------------------------

def _parse_iso_date(date_str: str) -> str | None:
    """
    Convert things like 'Nov 24, 2025' or 'November 24, 2025' or '2025-11-24'
    into '2025-11-24'. Return None if it can't be parsed.
    """
    if not date_str:
        return None

    date_str = date_str.strip()
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.datetime.strptime(date_str, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _set_assignment_expiry_for_reading(phone: str, reading: str, pretty_date: str):
    """
    Given:
      - phone      → reader's phone (same one we send to)
      - reading    → role string "Pauline", "Catholic Epistle", "Acts", etc.
      - pretty_date→ e.g., "Nov 24, 2025"

    Find the corresponding assignments row and update confirm_expires_at
    using the current time and the 12 AM rule.
    """
    if not DB_PATH.exists():
        print("[send_whatsapp] DB not found, cannot set confirm_expires_at")
        return

    iso_date = _parse_iso_date(pretty_date)
    if not iso_date:
        print(f"[send_whatsapp] could not parse date '{pretty_date}' for expiry")
        return

    phone_norm = _normalize_phone(phone)
    reading = (reading or "").strip()

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        # Map phone → reader_id
        c.execute(
            "SELECT id FROM readers WHERE phone=? ORDER BY id LIMIT 1",
            (phone_norm,),
        )
        row = c.fetchone()
        if not row:
            print(f"[send_whatsapp] no reader_id for phone {phone_norm}")
            return
        reader_id = row[0]

        expiry_str = compute_expiry_from_sent(datetime.datetime.now(TZ))

        # Update the latest assignment row for that date+role+reader
        c.execute(
            """
            UPDATE assignments
            SET confirm_expires_at=?
            WHERE id = (
                SELECT id
                FROM assignments
                WHERE date=? AND role=? AND reader_id=?
                ORDER BY id DESC
                LIMIT 1
            )
            """,
            (expiry_str, iso_date, reading, reader_id),
        )
        conn.commit()
        print(
            f"[send_whatsapp] set confirm_expires_at={expiry_str} "
            f"for reader_id={reader_id}, role={reading}, date={iso_date}"
        )
    except Exception as e:
        print("[send_whatsapp] error updating confirm_expires_at:", e, file=sys.stderr)
        conn.rollback()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Message builders
# ---------------------------------------------------------------------------

def build_assignment_text(name: str, reading: str, date_str: str) -> str:
    """
    Build main YES/NO assignment text.

    Special-case:
      - if reading == "serving inside", we use "serve inside" wording
        instead of "read the serving inside".
    """
    reading_clean = (reading or "").strip()
    if reading_clean.lower() == "serving inside":
        return (
            f"Hi {name}, this is a reminder that you are scheduled to serve inside "
            f"on {date_str}.\n\n"
            "Please reply *YES* to confirm, or *NO* if you are unable to make it 🙏"
        )

    return (
        f"Hi {name}, this is a reminder that you are scheduled to read the "
        f"{reading_clean} on {date_str}.\n\n"
        "Please reply *YES* to confirm, or *NO* if you are unable to make it 🙏"
    )


def build_reminder_text(name: str, reading: str, date_str: str) -> str:
    reading_clean = (reading or "").strip()
    if reading_clean.lower() == "serving inside":
        return (
            f"Hi {name}, just a quick reminder that you are scheduled to serve inside "
            f"on {date_str}.\n\n"
            "If anything has changed, please contact the service coordinator."
        )

    return (
        f"Hi {name}, just a quick reminder that you are scheduled to read the "
        f"{reading_clean} on {date_str}.\n\n"
        "If anything has changed, please contact the service coordinator."
    )


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

def cmd_assign(args: argparse.Namespace):
    """
    Send the main assignment message (YES/NO) for readings or "serving inside".
    Also:
      - records into pending.json so process_inbound.py can match replies
      - sets assignments.confirm_expires_at in the DB (for reading roles)
    """
    to = _normalize_phone(args.to)
    name = args.name.strip()
    reading = args.reading.strip()
    date_str = args.date.strip()

    text = build_assignment_text(name, reading, date_str)

    # 1) send the message via WhatsApp Cloud API
    send_free_text_impl(to, text)

    # 2) update pending.json
    pending = _load_pending()

    # Decide whether this is a reading or inside based on the reading string
    if reading.lower() == "serving inside":
        pending[to] = {
            "inside": {
                "name": name,
                "date": date_str,
                "status": "assigned",
                "sent_at": datetime.datetime.now(TZ).isoformat(),
            },
            "category": "inside",
        }
    else:
        pending[to] = {
            "reading": {
                "name": name,
                "reading": reading,
                "date": date_str,
                "status": "assigned",
                "sent_at": datetime.datetime.now(TZ).isoformat(),
            }
        }

    _save_pending(pending)

    # 3) set expiry on assignments row (only meaningful for reading roles)
    if reading.lower() != "serving inside":
        _set_assignment_expiry_for_reading(to, reading, date_str)


def cmd_reminder(args: argparse.Namespace):
    """
    Send a reminder message (no DB expiry changes; just a reminder).
    """
    to = _normalize_phone(args.to)
    name = args.name.strip()
    reading = args.reading.strip()
    date_str = args.date.strip()

    text = build_reminder_text(name, reading, date_str)
    send_free_text_impl(to, text)


def cmd_notify(args: argparse.Namespace):
    """
    Generic admin notification (used by admin scripts).
    Example:
        python3 send_whatsapp.py notify --to "+1234..." --text "Hello"
    """
    to = _normalize_phone(args.to)
    text = args.text
    send_free_text_impl(to, text)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Send WhatsApp messages for Sunday Check-In bot.")
    sub = p.add_subparsers(dest="command", required=True)

    # assign
    p_assign = sub.add_parser("assign", help="Send assignment (YES/NO) for a reading or serving inside.")
    p_assign.add_argument("--to", required=True, help="Phone number (E.164, e.g. +1323...)")
    p_assign.add_argument("--name", required=True, help="Recipient name")
    p_assign.add_argument("--reading", required=True, help="Reading role (Pauline, Catholic Epistle, Acts, or 'serving inside')")
    p_assign.add_argument("--date", required=True, help="Date string as shown to user, e.g. 'Nov 24, 2025'")
    p_assign.set_defaults(func=cmd_assign)

    # reminder
    p_rem = sub.add_parser("reminder", help="Send reminder message.")
    p_rem.add_argument("--to", required=True, help="Phone number")
    p_rem.add_argument("--name", required=True, help="Recipient name")
    p_rem.add_argument("--reading", required=True, help="Reading role or 'serving inside'")
    p_rem.add_argument("--date", required=True, help="Date string as shown to user")
    p_rem.set_defaults(func=cmd_reminder)

    # notify
    p_not = sub.add_parser("notify", help="Send generic admin notification.")
    p_not.add_argument("--to", required=True, help="Phone number")
    p_not.add_argument("--text", required=True, help="Message text")
    p_not.set_defaults(func=cmd_notify)

    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()

