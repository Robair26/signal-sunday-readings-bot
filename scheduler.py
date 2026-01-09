#!/usr/bin/env python3
"""
Sunday Readings Bot – scheduler

Tasks:
  --task check    → simple health check
  --task assign   → assign READING + INSIDE for a given Sunday
  --task remind   → send reminder WhatsApps for READING assignments
  --task send     → (no-op placeholder; we now use scripts/confirmed_roster.py)
  --task rollover → (no-op placeholder)

DB:
  - data/bot.db

Tables:
  readers(id, name, phone, kind, ...)
    * kind = 'reading'  → outside readers
    * kind = 'inside'   → subdeacons / altar service
    * legacy rows may have kind NULL/empty for readers

  assignments(
      id, date, role, reader_id, status, category,
      arrived, read, checked_by, checked_at,
      sub_reader_id, confirm_expires_at, ...
  )

Categories:
  - 'reading' → Pauline / Catholic Epistle / Acts
  - 'inside'  → serving inside

Statuses we care about:
  - 'assigned'   → scheduled + WhatsApp sent (for readings)
  - 'confirmed'  → replied YES
  - 'completed'  → marked done in attendance panel
  - 'declined'   → replied NO
  - 'no_show'    → marked as no-show in attendance panel
"""

import argparse
import datetime
import sqlite3
import subprocess
from pathlib import Path

import zoneinfo

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = Path("data/bot.db")

# Roles for outside readers
READING_ROLES = ["Pauline", "Catholic Epistle", "Acts"]

# How many subdeacons we want serving inside per Sunday
INSIDE_SLOTS = 2


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def next_sunday(today: datetime.date | None = None) -> datetime.date:
    """Return upcoming Sunday (including today if today is Sunday)."""
    if today is None:
        today = datetime.datetime.now(TZ).date()
    # Monday=0 ... Sunday=6 → we want weekday=6
    days_ahead = (6 - today.weekday()) % 7
    return today + datetime.timedelta(days=days_ahead)


def parse_date_arg(date_str: str | None) -> datetime.date:
    """If CLI gives a date, parse it; else default to upcoming Sunday."""
    if not date_str:
        return next_sunday()
    return datetime.date.fromisoformat(date_str)


def pretty_date(d: datetime.date) -> str:
    """Format like 'Nov 30, 2025'."""
    # GNU strftime on Jetson supports %-d (no leading zero)
    return d.strftime("%b %-d, %Y")


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def send(cmd: str):
    """Run a shell command and log it (used for send_whatsapp.py)."""
    print(f"[scheduler] RUN: {cmd}")
    subprocess.run(cmd, shell=True, check=False)


# ---------------------------------------------------------------------------
# Fair picker helpers
# ---------------------------------------------------------------------------

def _pick_fair_reader(
    category: str,
    target_date: datetime.date,
    kind_filter: str | None,
    exclude_ids: set[int] | None = None,
) -> sqlite3.Row | None:
    """
    Pick a reader fairly for a given category on a given date.

    Rules:
      - Must be in readers.kind = kind_filter if provided (e.g., 'reading' or 'inside').
      - Not already assigned for that date & category.
      - Excluded IDs (already picked for inside that day) are skipped.
      - Lowest historical load in that category (assigned/confirmed/completed).
      - Random among ties.
    """
    if exclude_ids is None:
        exclude_ids = set()

    if not DB_PATH.exists():
        print(f"[scheduler] DB not found at {DB_PATH}")
        return None

    with conn() as db:
        cur = db.cursor()

        params: list = [str(target_date), category]
        where_clauses = [
            "a_date.date = ?",
            "a_date.category = ?",
        ]

        kind_clause = ""
        if kind_filter:
            kind_clause = "r.kind = ?"
            params.append(kind_filter)
        else:
            # default: any (legacy support)
            kind_clause = "(r.kind IS NULL OR r.kind = '' OR r.kind = 'reading')"

        exclude_clause = ""
        if exclude_ids:
            placeholders = ",".join("?" for _ in exclude_ids)
            exclude_clause = f"AND r.id NOT IN ({placeholders})"
            params.extend(list(exclude_ids))

        sql = f"""
            SELECT
              r.id,
              r.name,
              r.phone,
              COALESCE((
                SELECT COUNT(*)
                FROM assignments a2
                WHERE a2.reader_id = r.id
                  AND a2.category = ?
                  AND a2.status IN ('assigned','confirmed','completed')
              ), 0) AS load
            FROM readers r
            LEFT JOIN assignments a_date
                   ON a_date.reader_id = r.id
                  AND a_date.date = ?
                  AND a_date.category = ?
            WHERE {kind_clause}
              AND a_date.id IS NULL
              {exclude_clause}
            ORDER BY load ASC, RANDOM()
            LIMIT 1
        """

        # The category appears twice in the subquery + once in JOIN
        params_for_sql = [category] + params
        cur.execute(sql, params_for_sql)
        row = cur.fetchone()

    return row


# ---------------------------------------------------------------------------
# ASSIGN – readings + inside
# ---------------------------------------------------------------------------

def _ensure_reading_assignments(target_date: datetime.date):
    """Assign Pauline / Catholic Epistle / Acts for target_date if not already assigned."""
    pretty = pretty_date(target_date)
    with conn() as db:
        cur = db.cursor()

        for role in READING_ROLES:
            # Check if there is already a reading assignment row for this date+role
            cur.execute(
                """
                SELECT id, status, reader_id
                FROM assignments
                WHERE date = ? AND role = ? AND category = 'reading'
                LIMIT 1
                """,
                (str(target_date), role),
            )
            existing = cur.fetchone()
            if existing:
                print(
                    f"[scheduler] {role}: already has assignment id={existing['id']} "
                    f"status={existing['status']}, skipping."
                )
                continue

            # Pick a fair reader
            pick = _pick_fair_reader(
                category="reading",
                target_date=target_date,
                kind_filter="reading",  # only from your reading list
            )
            if not pick:
                print(f"[scheduler] {role}: no eligible reader found, skipping.")
                continue

            reader_id, name, phone, load = pick["id"], pick["name"], pick["phone"], pick["load"]
            print(
                f"[scheduler] picked {name} (id={reader_id}) for {role} "
                f"with reading-load={load}"
            )

            # Insert assignment
            cur.execute(
                """
                INSERT INTO assignments(date, role, reader_id, status, category)
                VALUES (?, ?, ?, 'assigned', 'reading')
                """,
                (str(target_date), role, reader_id),
            )
            db.commit()

            # Send WhatsApp assignment (same message you already tested)
            date_str = pretty  # e.g. "Nov 30, 2025"
            cmd = (
                f'python3 send_whatsapp.py assign '
                f'--to "{phone}" '
                f'--name "{name}" '
                f'--reading "{role}" '
                f'--date "{date_str}"'
            )
            send(cmd)


def _ensure_inside_assignments(target_date: datetime.date):
    """
    Assign INSIDE_SLOTS brothers with kind='inside' for target_date.
    - role is simply 'Inside' for all
    - category = 'inside'
    - No WhatsApp messages sent here (altar bot already handles service).
    """
    if not DB_PATH.exists():
        print(f"[scheduler] DB not found at {DB_PATH}")
        return

    with conn() as db:
        cur = db.cursor()

        # Existing inside assignments for that Sunday
        cur.execute(
            """
            SELECT reader_id
            FROM assignments
            WHERE date = ?
              AND category = 'inside'
            """,
            (str(target_date),),
        )
        existing = [row["reader_id"] for row in cur.fetchall()]
        existing_set = set(existing)

        already = len(existing_set)
        if already >= INSIDE_SLOTS:
            print(
                f"[scheduler] inside: already have {already} assignments "
                f"for {target_date}, nothing to do."
            )
            return

        needed = INSIDE_SLOTS - already
        print(
            f"[scheduler] inside: {already} already assigned for {target_date}, "
            f"picking {needed} more."
        )

        for _ in range(needed):
            pick = _pick_fair_reader(
                category="inside",
                target_date=target_date,
                kind_filter="inside",
                exclude_ids=existing_set,
            )
            if not pick:
                print("[scheduler] inside: no more eligible subdeacons found.")
                break

            reader_id, name, phone, load = pick["id"], pick["name"], pick["phone"], pick["load"]
            print(
                f"[scheduler] inside: picked {name} (id={reader_id}) with inside-load={load}"
            )

            # Insert assignment row with role 'Inside'
            cur.execute(
                """
                INSERT INTO assignments(date, role, reader_id, status, category)
                VALUES (?, 'Inside', ?, 'assigned', 'inside')
                """,
                (str(target_date), reader_id),
            )
            db.commit()

            existing_set.add(reader_id)


def task_assign(target_date: datetime.date):
    pretty = pretty_date(target_date)
    print(f"[scheduler] ASSIGN for {target_date} ({pretty})")

    _ensure_reading_assignments(target_date)
    _ensure_inside_assignments(target_date)

    print("[scheduler] ASSIGN done.")


# ---------------------------------------------------------------------------
# REMIND – reading reminders only (same as before, just made explicit)
# ---------------------------------------------------------------------------

def task_remind(target_date: datetime.date):
    """Send reminder WhatsApps for READING assignments that are still 'assigned'."""
    if not DB_PATH.exists():
        print(f"[scheduler] DB not found at {DB_PATH}")
        return

    pretty = pretty_date(target_date)
    print(f"[scheduler] REMIND for {target_date} ({pretty})")

    with conn() as db:
        cur = db.cursor()
        cur.execute(
            """
            SELECT
              a.role       AS reading,
              a.date       AS date_iso,
              r.name       AS name,
              r.phone      AS phone
            FROM assignments a
            JOIN readers r ON r.id = a.reader_id
            WHERE a.date = ?
              AND a.category = 'reading'
              AND a.status = 'assigned'
            ORDER BY a.role
            """,
            (str(target_date),),
        )
        rows = cur.fetchall()

    if not rows:
        print("[scheduler] REMIND: no pending reading assignments to remind.")
        return

    for row in rows:
        reading = row["reading"]
        name = row["name"]
        phone = row["phone"]
        date_iso = row["date_iso"]
        d = datetime.date.fromisoformat(date_iso)
        date_str = pretty_date(d)

        cmd = (
            f'python3 send_whatsapp.py reminder '
            f'--to "{phone}" '
            f'--name "{name}" '
            f'--reading "{reading}" '
            f'--date "{date_str}"'
        )
        send(cmd)

    print(f"[scheduler] REMIND done ({len(rows)} reminders sent).")


# ---------------------------------------------------------------------------
# CHECK / SEND / ROLLOVER
# ---------------------------------------------------------------------------

def task_check():
    upcoming = next_sunday()
    print(f"[scheduler] CHECK – bot is alive. Upcoming Sunday: {upcoming}")


def task_send(target_date: datetime.date):
    """
    Previously: could send a 'today's readings' broadcast.
    Now: you use scripts/confirmed_roster.py at 07:00 for admin summary.
    We keep this as a harmless no-op so cron doesn't break.
    """
    pretty = pretty_date(target_date)
    print(f"[scheduler] SEND – no-op (admin summary handled by confirmed_roster.py) for {pretty}")


def task_rollover(target_date: datetime.date):
    """
    Placeholder for any cleanup you'd like to do Sunday evening.
    Currently just logs the action.
    """
    pretty = pretty_date(target_date)
    print(f"[scheduler] ROLLOVER – nothing to do for {pretty}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scheduler for Sunday Readings Bot (assign / remind / etc.)"
    )
    parser.add_argument(
        "--task",
        choices=["check", "assign", "remind", "send", "rollover"],
        default="check",
        help="Which task to run (default: check).",
    )
    parser.add_argument(
        "--date",
        help="Target Sunday in YYYY-MM-DD (default: upcoming Sunday in America/Los_Angeles).",
    )
    args = parser.parse_args(argv)

    if args.task == "check":
        task_check()
        return

    # For tasks that need a specific Sunday
    date_obj = parse_date_arg(args.date)

    if args.task == "assign":
        task_assign(date_obj)
    elif args.task == "remind":
        task_remind(date_obj)
    elif args.task == "send":
        task_send(date_obj)
    elif args.task == "rollover":
        task_rollover(date_obj)
    else:
        task_check()


if __name__ == "__main__":
    main()
