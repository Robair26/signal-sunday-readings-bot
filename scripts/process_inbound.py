#!/usr/bin/env python3
"""
Handle inbound WhatsApp replies (YES / NO) for:
- Sunday readings (Pauline, Catholic Epistle, Acts)
- Serving inside (altar service)

Uses the same state/pending.json file that send_whatsapp.py writes.
This version:
  * Is defensive about pending.json structure
  * Reassigns readings from the roster on NO
  * Avoids picking the same person too often
  * Avoids double-booking a reader on the same day
  * Notifies the coordinator when someone declines
  * Supports a confirmation-expiry time stored in assignments.confirm_expires_at
"""

import json
import time
import sqlite3
import datetime
from pathlib import Path
import zoneinfo

from send_whatsapp import send_free_text  # plain text sender


# ---------------------------------------------------------------------------
# Timezone & expiry helpers
# ---------------------------------------------------------------------------

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = Path("data/bot.db")

# Put your real coordinator number here (or leave as None to disable)
COORDINATOR_PHONE = None  # e.g. "+15555550199"

# How many days back we look to avoid over-using the same reader
FAIRNESS_WINDOW_DAYS = 30


def compute_expiry_from_sent(sent_at):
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


def is_confirmation_expired(expiry_str):
    """
    Returns True if the current time is past the stored expiry.
    If expiry_str is None or invalid, we treat it as NOT expired (for safety).
    """
    if not expiry_str:
        return False

    try:
        expiry_dt = datetime.datetime.fromisoformat(expiry_str)
        now = datetime.datetime.now(TZ)

        # Normalize both to LA time
        if expiry_dt.tzinfo is None:
            expiry_dt = expiry_dt.replace(tzinfo=TZ)
        else:
            expiry_dt = expiry_dt.astimezone(TZ)
        if now.tzinfo is None:
            now = now.replace(tzinfo=TZ)
        else:
            now = now.astimezone(TZ)

        return now > expiry_dt
    except Exception:
        # If parsing fails, don't accidentally block confirmations
        return False


# ---------------------------------------------------------------------------
# Paths & helpers
# ---------------------------------------------------------------------------

PENDING_PATH = Path("state/pending.json")


def _normalize_phone(phone: str) -> str:
    phone = (phone or "").strip()
    if not phone:
        return phone
    if not phone.startswith("+"):
        phone = "+" + phone
    return phone


def _parse_iso_date(date_str: str):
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


def _load_pending() -> dict:
    """Load pending state and normalise it into a dict keyed by phone."""
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)

    if not PENDING_PATH.exists():
        print("[inbound] pending.json not found, starting empty")
        return {}

    try:
        with PENDING_PATH.open() as f:
            data = json.load(f)
    except Exception as e:
        print("[inbound] failed to load pending.json:", e)
        return {}

    # Already a dict {phone: entry}
    if isinstance(data, dict):
        print(f"[inbound] loaded pending dict with {len(data)} entries")
        return data

    # If it's a list, map by phone
    if isinstance(data, list):
        mapped = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            phone = item.get("phone") or item.get("from_phone")
            if not phone:
                continue
            mapped[phone] = item
        print(
            f"[inbound] converted pending list of {len(data)} items "
            f"into dict of {len(mapped)} by phone"
        )
        return mapped

    print("[inbound] pending.json had unexpected type, resetting to empty")
    return {}


def _save_pending(data: dict):
    """Save pending dict back to JSON."""
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with PENDING_PATH.open("w") as f:
            json.dump(data, f, indent=2)
        print("[inbound] pending.json updated")
    except Exception as e:
        print("[inbound] failed to save pending.json:", e)


# ---------------------------------------------------------------------------
# DB helpers (for reassignment + expiry lookup)
# ---------------------------------------------------------------------------

def _get_reader_id_by_phone(phone_norm: str):
    """Return (id, name) for a reader by phone, or (None, None)."""
    if not DB_PATH.exists():
        print("[inbound] DB not found while resolving reader by phone")
        return None, None
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute(
            "SELECT id, name FROM readers WHERE phone=? ORDER BY id LIMIT 1",
            (phone_norm,),
        )
        row = c.fetchone()
        if not row:
            return None, None
        return row[0], row[1]
    finally:
        conn.close()


def _get_confirm_expires_for_reading(core: dict, from_phone: str):
    """
    Look up assignments.confirm_expires_at for a reading assignment
    (Pauline / Catholic Epistle / Acts) for this reader.

    If we can't find it or DB is missing, return None (treated as "not expired").
    """
    if not DB_PATH.exists():
        return None

    reading = (core.get("reading") or "").strip()   # role
    date_pretty = core.get("date")
    if not reading or not date_pretty:
        return None

    iso_date = _parse_iso_date(date_pretty)
    if not iso_date:
        return None

    phone_norm = _normalize_phone(from_phone)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        # Map phone -> reader_id
        c.execute(
            "SELECT id FROM readers WHERE phone=? ORDER BY id LIMIT 1",
            (phone_norm,),
        )
        row = c.fetchone()
        if not row:
            print(f"[inbound] no reader_id for phone {phone_norm} when checking expiry")
            return None
        reader_id = row[0]

        # Get most recent assignment row for that date + role + reader
        c.execute(
            """
            SELECT confirm_expires_at
            FROM assignments
            WHERE date=? AND role=? AND reader_id=?
            ORDER BY id DESC
            LIMIT 1
            """,
            (iso_date, reading, reader_id),
        )
        row2 = c.fetchone()
        if not row2:
            return None
        return row2[0]
    except Exception as e:
        print("[inbound] error while looking up confirm_expires_at:", e)
        return None
    finally:
        conn.close()


def _reassign_reading_from_roster(core: dict, from_phone: str) -> dict | None:
    """
    Try to reassign a reading when someone replies NO.

    core looks like:
      {
        "name": "<who got the message>",
        "reading": "<role, e.g. Pauline / Catholic Epistle / Acts>",
        "date": "Nov 24, 2025",
        ...
      }

    This version:
      - Marks the declining reader as 'declined' for that date+role.
      - Picks a replacement from the readers table:
          * not the declining person
          * NOT already assigned/confirmed to ANY reading on that date
          * with the lowest historical load (fewest past readings)
          * random among ties
      - Creates/updates an assignment row for the replacement.

    Returns:
      {"id": new_id, "name": new_name, "phone": new_phone, "date_iso": iso_date}
      or None if no suitable replacement found.
    """
    if not DB_PATH.exists():
        print("[inbound] DB not found, cannot reassign from roster")
        return None

    reading = (core.get("reading") or "").strip()   # e.g. "Pauline", "Catholic Epistle", "Acts"
    date_pretty = core.get("date")
    if not reading or not date_pretty:
        print("[inbound] missing reading or date in core, cannot reassign")
        return None

    iso_date = _parse_iso_date(date_pretty)
    if not iso_date:
        print(f"[inbound] could not parse date '{date_pretty}' into iso format")
        return None

    phone_norm = _normalize_phone(from_phone)

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    try:
        # 1) Find the declining reader_id by phone
        c.execute(
            "SELECT id, name FROM readers WHERE phone=? ORDER BY id LIMIT 1",
            (phone_norm,),
        )
        row = c.fetchone()
        if not row:
            print(f"[inbound] no reader in DB with phone {phone_norm}")
            conn.close()
            return None

        declining_id, declining_name = row
        print(f"[inbound] declining reader_id={declining_id}, name={declining_name}")

        # 2) Mark their assignment row as declined for that date+role
        c.execute(
            """
            UPDATE assignments
            SET status='declined'
            WHERE date=? AND role=? AND reader_id=?
            """,
            (iso_date, reading, declining_id),
        )

        # 3) Pick a replacement from the roster:
        #    - not the declining reader
        #    - not already assigned/confirmed to ANY reading on that date
        #    - with the fewest past reading assignments (load)
        #    - random among ties
        c.execute(
            """
            SELECT r.id,
                   r.name,
                   r.phone,
                   COALESCE((
                       SELECT COUNT(*)
                       FROM assignments a2
                       WHERE a2.reader_id = r.id
                         AND a2.status IN ('assigned','confirmed','completed')
                   ), 0) AS load
            FROM readers r
            LEFT JOIN assignments a_date
                   ON a_date.reader_id = r.id
                  AND a_date.date = ?
                  AND a_date.status IN ('assigned','confirmed')
            WHERE r.id <> ?
              AND a_date.id IS NULL
            ORDER BY load ASC, RANDOM()
            LIMIT 1
            """,
            (iso_date, declining_id),
        )
        replacement = c.fetchone()

        if not replacement:
            print("[inbound] no eligible replacement found in roster")
            conn.commit()
            conn.close()
            return None

        new_id, new_name, new_phone, load = replacement
        print(
            f"[inbound] chosen replacement id={new_id}, name={new_name}, "
            f"phone={new_phone}, load={load}"
        )

        # 4) Ensure there is an assignment row for this replacement on that date+role
        c.execute(
            """
            SELECT id
            FROM assignments
            WHERE date=? AND role=? AND reader_id=?
            LIMIT 1
            """,
            (iso_date, reading, new_id),
        )
        row = c.fetchone()

        if row:
            # Update existing row to 'assigned'
            assign_id = row[0]
            c.execute(
                "UPDATE assignments SET status='assigned' WHERE id=?",
                (assign_id,),
            )
        else:
            # Insert a new assignment row for this replacement
            c.execute(
                """
                INSERT INTO assignments(date, role, reader_id, status, category)
                VALUES (?, ?, ?, 'assigned', 'reading')
                """,
                (iso_date, reading, new_id),
            )

        conn.commit()
        conn.close()

        return {
            "id": new_id,
            "name": new_name,
            "phone": new_phone,
            "date_iso": iso_date,
        }

    except Exception as e:
        print("[inbound] error while reassigning from roster:", e)
        conn.rollback()
        conn.close()
        return None


# ---------------------------------------------------------------------------
# Reply handlers
# ---------------------------------------------------------------------------

def _handle_reading_reply(from_phone: str, text: str, entry: dict, pending: dict):
    """
    `entry` may be either:
      {"reading": {...}} OR a flat object with "reading"/"name"/"date" keys.
    Normalise both.

    Includes a small debounce so repeated webhook events don't spam messages.
    Also checks confirmation expiry via assignments.confirm_expires_at (if set).
    """
    print(f"[inbound] handling READING reply from {from_phone}: {text!r}")

    core = entry.get("reading") if isinstance(entry, dict) else None
    if not isinstance(core, dict):
        core = entry if isinstance(entry, dict) else {}

    name = core.get("name", "Dear brother")
    reading = core.get("reading", "the reading")
    date_pretty = core.get("date", "")

    reply_phone = _normalize_phone(from_phone)
    now = time.time()

    # ------------------------------------------------------------------
    # Expiry check (if we have confirm_expires_at in DB)
    # ------------------------------------------------------------------
    expiry_str = _get_confirm_expires_for_reading(core, from_phone)
    if is_confirmation_expired(expiry_str):
        print(f"[inbound] confirmation window expired for {reply_phone} / {reading} / {date_pretty}")
        send_free_text(
            reply_phone,
            "Thank you for replying, but the confirmation window for this reading has "
            "already closed. Please contact the service coordinator if you still need changes."
        )
        return

    # ------------------------------------------------------------------
    # De-dup guard: if we already processed a YES/NO a moment ago,
    # ignore duplicate events from WhatsApp.
    # ------------------------------------------------------------------
    if text.startswith("yes") or text.startswith("confirm"):
        if core.get("status") == "confirmed" and core.get("confirmed_at"):
            if now - core["confirmed_at"] < 5:
                print("[inbound] duplicate YES detected, ignoring")
                return
    elif text.startswith("no"):
        if core.get("status") == "declined" and core.get("declined_at"):
            if now - core["declined_at"] < 5:
                print("[inbound] duplicate NO detected, ignoring")
                return
    # ------------------------------------------------------------------

    # YES / CONFIRM
    if text.startswith("yes") or text.startswith("confirm"):
        core["status"] = "confirmed"
        core["confirmed_at"] = now

        if isinstance(entry, dict) and "reading" in entry:
            entry["reading"] = core
        else:
            pending[reply_phone] = core

        _save_pending(pending)

        send_free_text(
            reply_phone,
            f"Thank you, {name}! You’re confirmed for the {reading} on {date_pretty}. "
            "See you on Sunday 🙏",
        )
        return

    # NO / DECLINE
    if text.startswith("no"):
        core["status"] = "declined"
        core["declined_at"] = now

        if isinstance(entry, dict) and "reading" in entry:
            entry["reading"] = core
        else:
            pending[reply_phone] = core

        _save_pending(pending)

        # 🔄 Try to reassign from roster
        replacement = _reassign_reading_from_roster(core, reply_phone)

        if replacement:
            backup_name = replacement["name"]
            backup_phone = _normalize_phone(replacement["phone"])

            # Message to original person
            send_free_text(
                reply_phone,
                f"❌ Declined (reading): {name} ({reply_phone}) — {reading} on {date_pretty}. "
                f"It has been reassigned to {backup_name}.",
            )

            # Notify the replacement (may fail if not in WhatsApp sandbox allow-list)
            try:
                send_free_text(
                    backup_phone,
                    f"New assignment: you have been assigned to read the {reading} on {date_pretty}. "
                    "Please reply YES or NO to confirm.",
                )
            except Exception as e:
                print("[inbound] failed to notify replacement via WhatsApp:", e)

            # Notify coordinator (if configured)
            if COORDINATOR_PHONE:
                try:
                    send_free_text(
                        COORDINATOR_PHONE,
                        f"Update: {name} ({reply_phone}) declined the {reading} on {date_pretty}. "
                        f"Reassigned to {backup_name} ({backup_phone}).",
                    )
                except Exception as e:
                    print("[inbound] failed to notify coordinator:", e)

        else:
            # No replacement found in DB
            send_free_text(
                reply_phone,
                f"❌ Declined (reading): {name} ({reply_phone}) — {reading} on {date_pretty}. "
                "⚠️ No available backup in roster for this reading.",
            )

            if COORDINATOR_PHONE:
                try:
                    send_free_text(
                        COORDINATOR_PHONE,
                        f"Alert: {name} ({reply_phone}) declined the {reading} on {date_pretty}, "
                        "and there was no available backup in the roster.",
                    )
                except Exception as e:
                    print("[inbound] failed to notify coordinator:", e)

        return

    # Anything else
    send_free_text(
        reply_phone,
        "Please reply *Yes* to confirm, or *No* if you can’t make it for this reading.",
    )


def _handle_inside_reply(from_phone: str, text: str, entry: dict, pending: dict):
    """
    Inside entry may be:
      {"inside": {...}} or flat with "name"/"date".
    (For now, decline only updates status + sends message; no DB reassignment yet.)
    """
    print(f"[inbound] handling INSIDE reply from {from_phone}: {text!r}")

    core = entry.get("inside") if isinstance(entry, dict) else None
    if not isinstance(core, dict):
        core = entry if isinstance(entry, dict) else {}

    name = core.get("name", "Dear brother")
    date_pretty = core.get("date", "")

    reply_phone = _normalize_phone(from_phone)
    now = time.time()

    # Optional de-dup for inside too
    if text.startswith("yes") or text.startswith("confirm"):
        if core.get("status") == "confirmed" and core.get("confirmed_at"):
            if now - core["confirmed_at"] < 5:
                print("[inbound] duplicate YES (inside) detected, ignoring")
                return
    elif text.startswith("no"):
        if core.get("status") == "declined" and core.get("declined_at"):
            if now - core["declined_at"] < 5:
                print("[inbound] duplicate NO (inside) detected, ignoring")
                return

    if text.startswith("yes") or text.startswith("confirm"):
        core["status"] = "confirmed"
        core["confirmed_at"] = now

        if isinstance(entry, dict) and "inside" in entry:
            entry["inside"] = core
        else:
            pending[reply_phone] = core

        _save_pending(pending)

        send_free_text(
            reply_phone,
            f"Thank you, {name}! You’re confirmed to serve inside on {date_pretty}. "
            "See you on Sunday 🙏",
        )
        return

    if text.startswith("no"):
        core["status"] = "declined"
        core["declined_at"] = now

        if isinstance(entry, dict) and "inside" in entry:
            entry["inside"] = core
        else:
            pending[reply_phone] = core

        _save_pending(pending)

        send_free_text(
            reply_phone,
            f"❌ Declined (inside): {name} ({reply_phone}) — service on {date_pretty}. "
            "We’ll assign someone else to serve inside and let the coordinators know.",
        )
        return

    send_free_text(
        reply_phone,
        "Please reply *Yes* to confirm, or *No* if you can’t make it to serve inside.",
    )


# ---------------------------------------------------------------------------
# Entry point from webhook
# ---------------------------------------------------------------------------

def process_inbound(from_phone: str, body: str):
    """
    Called from webhook.py:
        process_inbound(phone_number, text)
    """
    raw_text = (body or "").strip()
    text = raw_text.lower()

    pending = _load_pending()

    # Try keys with and without '+'
    phone_variants = [from_phone]
    if not from_phone.startswith("+"):
        phone_variants.append("+" + from_phone)
    else:
        phone_variants.append(from_phone.lstrip("+"))

    entry = None
    used_key = None
    for key in phone_variants:
        if key in pending:
            entry = pending[key]
            used_key = key
            break

    print(f"[inbound] incoming from {from_phone} (matched key={used_key}) text={raw_text!r}")
    print(f"[inbound] pending keys: {list(pending.keys())}")

    reply_phone = _normalize_phone(from_phone)

    if not entry:
        send_free_text(
            reply_phone,
            "Thank you for your reply. I don’t see any active assignment for you right now. "
            "If this seems wrong, please contact the service coordinator.",
        )
        return

    # Decide READING vs INSIDE

    if isinstance(entry, dict) and "reading" in entry:
        _handle_reading_reply(from_phone, text, entry, pending)
        return

    if isinstance(entry, dict) and "inside" in entry:
        _handle_inside_reply(from_phone, text, entry, pending)
        return

    # Fallback: guess based on category/type if present
    category = ""
    if isinstance(entry, dict):
        category = entry.get("category", "") or entry.get("type", "")

    if "read" in category.lower():
        _handle_reading_reply(from_phone, text, entry, pending)
    else:
        _handle_inside_reply(from_phone, text, entry, pending)

