#!/usr/bin/env python3
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

"""
Confirmed roster summary sender.

This script:
- Reads confirmed assignments from data/bot.db
- Builds a digest
- Sends it to admin phones via WhatsApp
- Intended to run every Sunday @ 7 AM (cron)
"""

import argparse
import datetime
import sqlite3
from pathlib import Path
import zoneinfo

from send_whatsapp import send_free_text

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = Path("data/bot.db")

# 👇 Only Robair gets these notifications right now
ADMIN_PHONES = [
    "+15555550199",
     "+15555550199",
     "+15555550199",
     "+15555550199",
     "+15555550199",
]

# ---------------------------------------------------------------------------
# DATE HELPERS
# ---------------------------------------------------------------------------

def next_sunday(today: datetime.date | None = None) -> datetime.date:
    if today is None:
        today = datetime.datetime.now(TZ).date()
    return today + datetime.timedelta(days=(6 - today.weekday()) % 7)

def parse_date_arg(date_str: str | None) -> datetime.date:
    if not date_str:
        return next_sunday()
    return datetime.date.fromisoformat(date_str)

# ---------------------------------------------------------------------------
# DB HELPERS
# ---------------------------------------------------------------------------

def fetch_assignments_for_date(target_date: datetime.date):
    """
    Return assignments for this date with joined reader info.
    Row fields:
      id, date, role, status, category,
      arrived, read, sub_reader_id,
      reader_name, reader_phone, sub_name, sub_phone
    """
    if not DB_PATH.exists():
        raise SystemExit(f"[confirmed_roster] DB not found at {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute(
        """
        SELECT
          a.id,
          a.date,
          a.role,
          a.status,
          a.category,
          a.arrived,
          a.read,
          a.sub_reader_id,
          r.name AS reader_name,
          r.phone AS reader_phone,
          (SELECT name  FROM readers WHERE id=a.sub_reader_id)  AS sub_name,
          (SELECT phone FROM readers WHERE id=a.sub_reader_id) AS sub_phone
        FROM assignments a
        JOIN readers r ON r.id = a.reader_id
        WHERE a.date = ?
        ORDER BY
          CASE a.category
            WHEN 'reading' THEN 1
            WHEN 'inside'  THEN 2
            ELSE 99 END,
          CASE a.role
            WHEN 'Pauline' THEN 1
            WHEN 'Catholic Epistle' THEN 2
            WHEN 'Acts' THEN 3
            ELSE 99 END,
          r.name
        """,
        (str(target_date),),
    )
    rows = cur.fetchall()
    conn.close()
    return rows

# ---------------------------------------------------------------------------
# SUMMARY FORMAT HELPERS
# ---------------------------------------------------------------------------

def _status_badge(row: sqlite3.Row) -> str:
    status = (row["status"] or "").lower()
    if status == "completed":
        return "✓ completed"
    if status == "confirmed":
        return "✓ confirmed"
    if status == "declined":
        return "✗ declined"
    if status in ("no_show", "no-show"):
        return "⚠ no-show"
    return "• pending"

def build_summary_text(target_date: datetime.date, rows: list[sqlite3.Row]) -> str:
    pretty = target_date.strftime("%A, %b %-d, %Y")
    if not rows:
        return f"Sunday Check-In – {pretty}\n(No assignments found.)"

    lines = [f"Sunday Check-In – {pretty}", ""]

    reading_lines = []
    inside_lines = []

    for row in rows:
        badge = _status_badge(row)
        base = f"- {row['role']}: {row['reader_name']} ({row['reader_phone']}) [{badge}]"

        if row["sub_reader_id"]:
            sub = f"→ Sub: {row['sub_name']} ({row['sub_phone']})"
            base += f"\n    {sub}"

        if row["category"] == "reading":
            reading_lines.append(base)
        elif row["category"] == "inside":
            inside_lines.append(base)
        else:
            reading_lines.append(base + " [category=?]")

    if reading_lines:
        lines.append("📖 Readings:")
        lines.extend(reading_lines)
        lines.append("")

    if inside_lines:
        lines.append("⛪ Serving Inside:")
        lines.extend(inside_lines)
        lines.append("")

    lines.append("Thank you everyone for serving 🙏")

    return "\n".join(lines).rstrip()

# ---------------------------------------------------------------------------
# MAIN SENDER
# ---------------------------------------------------------------------------

def send_confirmed_roster(target_date: datetime.date):
    rows = fetch_assignments_for_date(target_date)
    text = build_summary_text(target_date, rows)

    if not ADMIN_PHONES:
        print("[confirmed_roster] No admin phones configured")
        print(text)
        return

    for admin in ADMIN_PHONES:
        if not admin.strip():
            continue
        print(f"[confirmed_roster] sending summary to {admin}")
        send_free_text(admin, text)

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="YYYY-MM-DD (default: next Sunday)")
    args = parser.parse_args(argv)

    target_date = parse_date_arg(args.date)
    send_confirmed_roster(target_date)

if __name__ == "__main__":
    main()

