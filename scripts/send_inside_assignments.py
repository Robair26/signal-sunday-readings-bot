#!/usr/bin/env python3
"""
Send WhatsApp template messages for INSIDE (altar service) assignments
for a given Sunday.

This script:

  * Reads assignments from data/bot.db
  * Filters for category='inside' on the target date
  * For each with status='assigned':
        - sends a WhatsApp *template* message via send_whatsapp.py assign
          (same template flow as the readings)
        - sets confirm_expires_at to midnight (00:00) after the send day
  * Updates state/pending.json so replies (YES/NO) are handled by process_inbound.py

Usage examples:

    # For upcoming Sunday
    python3 scripts/send_inside_assignments.py

    # For a specific date
    python3 scripts/send_inside_assignments.py --date 2025-11-30
"""

import argparse
import datetime
import json
import sqlite3
import subprocess
from pathlib import Path

import zoneinfo

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")

DB_PATH = Path("data/bot.db")
PENDING_PATH = Path("state/pending.json")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def next_sunday(today: datetime.date | None = None) -> datetime.date:
    if today is None:
        today = datetime.datetime.now(TZ).date()
    # Monday=0 ... Sunday=6
    days_ahead = (6 - today.weekday()) % 7
    return today + datetime.timedelta(days=days_ahead)


def parse_date_arg(date_str: str | None) -> datetime.date:
    if not date_str:
        return next_sunday()
    return datetime.date.fromisoformat(date_str)


def compute_expiry_from_now() -> str:
    """
    Expiry rule:
      - if we send today (e.g. Tuesday), it expires at 00:00 *next* day
        (Wednesday 00:00 in LA time).
    """
    now = datetime.datetime.now(TZ)
    next_day = now.date() + datetime.timedelta(days=1)
    expiry_dt = datetime.datetime.combine(next_day, datetime.time(0, 0), tzinfo=TZ)
    return expiry_dt.isoformat()


def load_pending() -> dict:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not PENDING_PATH.exists():
        return {}
    try:
        with PENDING_PATH.open() as f:
            data = json.load(f)
    except Exception as e:
        print(f"[inside-send] failed to load pending.json: {e}")
        return {}
    if isinstance(data, dict):
        return data
    return {}


def save_pending(data: dict):
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    with PENDING_PATH.open("w") as f:
        json.dump(data, f, indent=2)
    print("[inside-send] pending.json updated")


def normalize_phone(phone: str) -> str:
    phone = (phone or "").strip()
    if not phone:
        return phone
    if not phone.startswith("+"):
        phone = "+" + phone
    return phone


# ---------------------------------------------------------------------------
# DB access
# ---------------------------------------------------------------------------

def fetch_inside_assignments(target_date: datetime.date):
    """
    Return inside assignments for the given date.

    Each row has:
      id, date, status, category, confirm_expires_at,
      reader_name, reader_phone
    """
    if not DB_PATH.exists():
        raise SystemExit(f"[inside-send] DB not found at {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute(
        """
        SELECT
          a.id,
          a.date,
          a.status,
          a.category,
          a.confirm_expires_at,
          r.name  AS reader_name,
          r.phone AS reader_phone
        FROM assignments a
        JOIN readers r ON r.id = a.reader_id
        WHERE a.date = ?
          AND a.category = 'inside'
        ORDER BY r.name
        """,
        (str(target_date),),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def update_confirm_expiry(assign_id: int, expiry_iso: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "UPDATE assignments SET confirm_expires_at=? WHERE id=?",
        (expiry_iso, assign_id),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# WhatsApp send (TEMPLATE)
# ---------------------------------------------------------------------------

def send_inside_template(name: str, phone: str, date_pretty: str):
    """
    Use the SAME approved template used for readings, but with
    'serving inside' as the reading label.

    This calls:
      python3 send_whatsapp.py assign --to "<phone>" --name "<name>"
                                      --reading "serving inside"
                                      --date "<date_pretty>"
    """
    phone = normalize_phone(phone)
    cmd = [
        "/usr/bin/python3",
        "send_whatsapp.py",
        "assign",
        "--to",
        phone,
        "--name",
        name,
        "--reading",
        "serving inside",
        "--date",
        date_pretty,
    ]

    print(f"[inside-send] RUN:", " ".join(cmd))
    subprocess.run(cmd, check=True)


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def send_inside_assignments(target_date: datetime.date):
    rows = fetch_inside_assignments(target_date)
    pretty = target_date.strftime("%A, %b %-d, %Y")
    print(f"[inside-send] Sending inside assignments for {pretty}")

    if not rows:
        print("[inside-send] No inside assignments found for this date.")
        return

    pending = load_pending()
    sent_count = 0
    expiry_iso = compute_expiry_from_now()

    # Example date text for the template: "Sunday, Nov 30, 2025"
    date_pretty = target_date.strftime("%A, %b %-d, %Y")

    for row in rows:
        status = (row["status"] or "").lower()
        assign_id = row["id"]
        name = row["reader_name"] or "Dear brother"
        phone = row["reader_phone"] or ""

        if status not in ("assigned", "pending"):
            print(
                f"[inside-send] assignment_id={assign_id} status={status} "
                f"→ skipping (not newly assigned)"
            )
            continue

        if not phone:
            print(f"[inside-send] assignment_id={assign_id} has no phone, skipping.")
            continue

        # Send template message
        print(
            f"[inside-send] SEND → {phone}: {name} (assignment_id={assign_id})"
        )
        try:
            send_inside_template(name, phone, date_pretty)
        except subprocess.CalledProcessError as e:
            print(f"[inside-send] ERROR sending to {phone}: {e}")
            continue

        # Update expiry in DB
        update_confirm_expiry(assign_id, expiry_iso)
        print(
            f"[inside-send] set confirm_expires_at={expiry_iso} "
            f"for assignment_id={assign_id}"
        )

        # Update pending.json so YES/NO is tracked
        norm_phone = normalize_phone(phone)
        pending[norm_phone] = {
            "inside": {
                "name": name,
                "date": date_pretty,
                "status": "assigned",
                "sent_at": datetime.datetime.now(TZ).isoformat(),
            },
            "category": "inside",
        }

        sent_count += 1

    save_pending(pending)
    print(f"[inside-send] Done. Sent {sent_count} inside assignment message(s).")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Send WhatsApp template messages for inside (altar) assignments."
    )
    parser.add_argument(
        "--date",
        help="Target date in YYYY-MM-DD (default: upcoming Sunday).",
    )
    args = parser.parse_args(argv)

    date_obj = parse_date_arg(args.date)
    send_inside_assignments(date_obj)


if __name__ == "__main__":
    main()
