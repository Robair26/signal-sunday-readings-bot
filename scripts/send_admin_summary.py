#!/usr/bin/env python3
"""
Send a WhatsApp summary to the service admins every Sunday morning.

- Reads from data/bot.db (assignments + readers).
- Builds a final list of CONFIRMED:
    • Readings (Pauline, Catholic Epistle, Acts, etc.)
    • Serving inside (altar service)
- Sends one WhatsApp message to each admin using send_free_text.

You can test it manually with:
    python3 scripts/send_admin_summary.py 2025-11-24

If no date is passed, it will auto-pick the upcoming Sunday.
"""

import sys
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

# ---------------------------------------------------------------------------
# Ensure we can import send_whatsapp from the project root
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent  # ~/signal-sunday-readings-bot
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from send_whatsapp import send_free_text  # now this should always work

# Use an absolute path for the DB based on project root
DB_PATH = ROOT / "data/bot.db"

# For now: ONLY you (testing) – later we add the other admins here
ADMIN_PHONES = [
    "+15555550199",
    "+15555550199",
    "+15555550199",
    "+15555550199",
    "+15555550199",
]



def _get_target_sunday(arg_date: str | None) -> str:
    """
    If arg_date is given (e.g. '2025-11-24'), use that.
    Otherwise, compute the upcoming Sunday (or today if today is Sunday).

    Returns ISO string 'YYYY-MM-DD'.
    """
    if arg_date:
        try:
            d = datetime.strptime(arg_date, "%Y-%m-%d").date()
            return d.strftime("%Y-%m-%d")
        except ValueError:
            print(f"[admin-summary] Invalid date '{arg_date}', expected YYYY-MM-DD.")
            sys.exit(1)

    today = date.today()
    # Monday=0 ... Sunday=6
    offset = (6 - today.weekday()) % 7
    target = today + timedelta(days=offset)
    iso = target.strftime("%Y-%m-%d")
    print(f"[admin-summary] Using upcoming Sunday: {iso}")
    return iso


def _pretty_date(iso_str: str) -> str:
    """
    '2025-11-24' -> 'Sun, Nov 24, 2025'
    """
    d = datetime.strptime(iso_str, "%Y-%m-%d")
    return d.strftime("%a, %b %d, %Y")


def _fetch_assignments_for_date(target_iso: str):
    """
    Return two lists:
      readings:  [(role, status, name), ...]
      inside:    [(role, status, name), ...]
    Only includes status = 'confirmed' (final list).
    """
    if not DB_PATH.exists():
        print("[admin-summary] DB not found at", DB_PATH)
        return [], []

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute(
        """
        SELECT a.role,
               a.category,
               a.is_inside,
               a.status,
               r.name,
               r.phone
        FROM assignments a
        JOIN readers r ON r.id = a.reader_id
        WHERE a.date = ?
          AND a.status = 'confirmed'
        ORDER BY a.role, r.name
        """,
        (target_iso,),
    )

    rows = c.fetchall()
    conn.close()

    readings = []
    inside = []

    for role, category, is_inside, status, name, phone in rows:
        cat = (category or "").lower()
        role_clean = role or ""

        # Heuristics:
        #  - anything explicitly marked as reading
        #  - roles like Pauline/Catholic Epistle/Acts
        if "read" in cat or role_clean in ("Pauline", "Catholic Epistle", "Acts"):
            readings.append((role_clean, status, name))
        elif is_inside == 1 or "inside" in cat.lower() or role_clean.lower() == "inside":
            inside.append((role_clean, status, name))
        else:
            # If it doesn't clearly match, treat as reading by default
            readings.append((role_clean, status, name))

    return readings, inside


def _build_message(target_iso: str) -> str:
    """
    Build the WhatsApp text message body for admins.
    """
    pretty = _pretty_date(target_iso)
    readings, inside = _fetch_assignments_for_date(target_iso)

    lines: list[str] = []
    lines.append(f"📋 Sunday Service Roster — {pretty}")
    lines.append("")
    lines.append("📖 Readings (confirmed)")
    if readings:
        for role, status, name in readings:
            lines.append(f" • {role}: {name} ({status})")
    else:
        lines.append(" • None confirmed yet.")

    lines.append("")
    lines.append("⛪ Serving Inside (confirmed)")
    if inside:
        for role, status, name in inside:
            lines.append(f" • {name} ({status})")
    else:
        lines.append(" • None confirmed yet.")

    # New nicer footer
    lines.append("")
    lines.append("📨 Weekly roster summary delivered.")

    return "\n".join(lines)

def main():
    # Optional CLI arg: target date, e.g. `2025-11-24`
    arg_date = sys.argv[1] if len(sys.argv) > 1 else None
    target_iso = _get_target_sunday(arg_date)

    msg = _build_message(target_iso)
    print("[admin-summary] Final message body:\n")
    print(msg)
    print("\n[admin-summary] Sending to admins:", ADMIN_PHONES)

    for phone in ADMIN_PHONES:
        try:
            send_free_text(phone, msg)
            print(f"[admin-summary] ✅ Sent to {phone}")
        except Exception as e:
            print(f"[admin-summary] ❌ Failed to send to {phone}: {e}")


if __name__ == "__main__":
    main()

