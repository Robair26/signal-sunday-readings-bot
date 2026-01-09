#!/usr/bin/env python3
"""
send_reading_assignments.py

Send WhatsApp assignment messages for all *reading* roles
(Pauline, Catholic Epistle, Acts) on a given date.

Usage:
    python3 scripts/send_reading_assignments.py --date 2025-11-30
"""

import argparse
import sqlite3
import subprocess
import sys
from pathlib import Path
import datetime as dt

DB_PATH = Path("data/bot.db")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Send WhatsApp assignments for readings (Pauline/Catholic/Acts)."
    )
    p.add_argument(
        "--date",
        required=True,
        help="Service date in YYYY-MM-DD format (e.g. 2025-11-30)",
    )
    return p.parse_args()


def load_reading_assignments(service_date: str):
    """
    Return all reading assignments for the given date.

    Each row: (id, role, name, phone)
    """
    if not DB_PATH.exists():
        print(f"[reading-send] ERROR: DB not found at {DB_PATH}", file=sys.stderr)
        return []

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute(
            """
            SELECT a.id, a.role, r.name, r.phone
            FROM assignments a
            JOIN readers r ON r.id = a.reader_id
            WHERE a.date = ?
              AND a.category = 'reading'
              AND a.status = 'assigned'
            ORDER BY a.role, a.id
            """,
            (service_date,),
        )
        rows = c.fetchall()
        return rows
    finally:
        conn.close()


def format_pretty_date(service_date: str) -> str:
    """
    Convert '2025-11-30' -> 'Nov 30, 2025'
    """
    d = dt.datetime.strptime(service_date, "%Y-%m-%d").date()
    return d.strftime("%b %d, %Y")


def main():
    args = parse_args()
    service_date = args.date.strip()

    try:
        pretty_date = format_pretty_date(service_date)
    except ValueError:
        print(f"[reading-send] ERROR: invalid date format: {service_date}", file=sys.stderr)
        sys.exit(1)

    rows = load_reading_assignments(service_date)
    if not rows:
        print(f"[reading-send] No reading assignments found for {service_date}")
        return

    print(
        f"[reading-send] Sending reading assignments for {service_date} "
        f"({pretty_date})"
    )

    for assign_id, role, name, phone in rows:
        phone = (phone or "").strip()
        name = (name or "").strip()
        role = (role or "").strip()

        if not phone:
            print(
                f"[reading-send] SKIP assignment_id={assign_id} for {name} "
                f"({role}) – missing phone",
                file=sys.stderr,
            )
            continue

        print(
            f"[reading-send] SEND → {phone}: {name} "
            f"(assignment_id={assign_id}, role={role})"
        )

        # Call send_whatsapp.py so it:
        #  - sends the template
        #  - updates pending.json
        #  - sets confirm_expires_at in DB
        cmd = [
            sys.executable,
            "send_whatsapp.py",
            "assign",
            "--to",
            phone,
            "--name",
            name,
            "--reading",
            role,
            "--date",
            pretty_date,
        ]
        print(f"[reading-send] RUN: {' '.join(cmd)}")

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.stdout:
            # pass-through logs from send_whatsapp
            sys.stdout.write(result.stdout)
        if result.stderr:
            sys.stderr.write(result.stderr)


if __name__ == "__main__":
    main()
