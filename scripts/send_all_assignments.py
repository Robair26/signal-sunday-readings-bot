#!/usr/bin/env python3
"""
send_all_assignments.py

Send WhatsApp assignment messages for BOTH:
  - reading roles (Pauline, Catholic Epistle, Acts) with category='reading'
  - inside roles (category='inside')

Usage:
  python3 scripts/send_all_assignments.py --date 2025-11-30
"""

import argparse
import sqlite3
from pathlib import Path
from datetime import datetime
import zoneinfo

from send_whatsapp import send_free_text, build_assignment_text, _normalize_phone, _set_assignment_expiry_for_reading  # type: ignore

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = Path("data/bot.db")


def get_readable_date(iso_date: str) -> str:
    """
    Convert '2025-11-30' → 'Nov 30, 2025' for reading messages.
    """
    d = datetime.strptime(iso_date, "%Y-%m-%d")
    return d.strftime("%b %d, %Y")


def get_inside_pretty_date(iso_date: str) -> str:
    """
    Convert '2025-11-30' → 'Sunday, Nov 30, 2025' for inside messages.
    """
    d = datetime.strptime(iso_date, "%Y-%m-%d")
    return d.strftime("%A, %b %d, %Y")


def send_reading_assignments(date_str: str):
    """
    Send assignments for category='reading' (Pauline, Catholic, Acts).
    Uses send_whatsapp.py assign so pending.json + expiry get set.
    """
    if not DB_PATH.exists():
        print("[all-send] DB not found, skipping reading assignments.")
        return

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    print(f"[all-send] Reading assignments for {date_str}")

    try:
        c.execute(
            """
            SELECT a.id, a.role, a.reader_id, r.name, r.phone
            FROM assignments a
            JOIN readers r ON r.id = a.reader_id
            WHERE a.date = ? AND a.category = 'reading'
            ORDER BY a.role, a.id
            """,
            (date_str,),
        )

        rows = c.fetchall()
        if not rows:
            print("[all-send] No reading assignments found for that date.")
            return

        pretty_date = get_readable_date(date_str)

        for assignment_id, role, reader_id, name, phone in rows:
            phone_norm = _normalize_phone(phone)
            print(f"[all-send] READING → {role}: {name} ({phone_norm}) (assignment_id={assignment_id})")

            text = build_assignment_text(name, role, pretty_date)
            send_free_text(phone_norm, text)

            # set confirm_expires_at for this (date, role, phone)
            _set_assignment_expiry_for_reading(phone_norm, role, pretty_date)

    finally:
        conn.close()


def send_inside_assignments(date_str: str):
    """
    Send assignments for category='inside'.
    These are not tied to a "reading" name, so we send a generic serving-inside text.
    """
    if not DB_PATH.exists():
        print("[all-send] DB not found, skipping inside assignments.")
        return

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    print(f"[all-send] Inside assignments for {date_str}")

    try:
        c.execute(
            """
            SELECT a.id, a.reader_id, r.name, r.phone
            FROM assignments a
            JOIN readers r ON r.id = a.reader_id
            WHERE a.date = ? AND a.category = 'inside'
            ORDER BY a.id
            """,
            (date_str,),
        )

        rows = c.fetchall()
        if not rows:
            print("[all-send] No inside assignments found for that date.")
            return

        inside_date = get_inside_pretty_date(date_str)

        for assignment_id, reader_id, name, phone in rows:
            phone_norm = _normalize_phone(phone)
            print(f"[all-send] INSIDE → {name} ({phone_norm}) (assignment_id={assignment_id})")

            text = (
                f"Hi {name}, this is a reminder that you are scheduled to serve inside on {inside_date}.\n\n"
                "Please reply *YES* to confirm, or *NO* if you are unable to make it 🙏"
            )
            send_free_text(phone_norm, text)
            # we are not binding expiry to a "reading" name for inside, so we leave DB expiry logic as-is
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Send ALL assignments (reading + inside) for a given date.")
    parser.add_argument("--date", required=True, help="Date in YYYY-MM-DD format, e.g. 2025-11-30")
    args = parser.parse_args()

    date_str = args.date.strip()
    print(f"[all-send] Sending all assignments for {date_str}")

    send_reading_assignments(date_str)
    send_inside_assignments(date_str)

    print("[all-send] Done.")


if __name__ == "__main__":
    main()
