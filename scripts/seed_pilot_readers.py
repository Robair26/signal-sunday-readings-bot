#!/usr/bin/env python3
"""
Seed pilot readers/subdeacons into data/bot.db.

- Adds all pilot names + phones into the `readers` table.
- Normalizes phones to E.164 (+1...) format.
- Uses INSERT OR IGNORE so you can safely run it multiple times.

Run:
    cd ~/signal-sunday-readings-bot
    python3 scripts/seed_pilot_readers.py
"""

import sqlite3
from pathlib import Path

DB_PATH = Path("data/bot.db")

# ---------- Pilot data ----------

PILOT_SUBDEACONS = [
    ("Matthew Gundi",  "15555550199"),
    ("Kirolos Ibrahim", "15555550199"),
    ("George Ibrahim",  "15555550199"),
    ("Fady Nabil",      "15555550199"),
    ("Emad Gindi",      "15555550199"),
    ("Bishoy Kamel",    "15555550199"),
    ("Andrew George",   "15555550199"),
    ("Talat Agaybi",    "15555550199"),
    ("Roberr Riad",     "15555550199"),
    ("Mikael Habib",    "15555550199"),
]

PILOT_READERS = [
    ("Steven Tawfik",   "15555550199"),
    ("Mario Masoud",    "15555550199"),
    ("Yousef Awad",     "15555550199"),
    ("Bahaa Mikhail",   "15555550199"),
    ("Kirolos Jacob",   "15555550199"),
    ("Wael Anis",       "15555550199"),
    ("Anthony Hakim",   "15555550199"),
    ("Raymon Kyrillos", "15555550199"),
    ("John Zaki",       "15555550199"),
    ("Kevin Angyous",   "15555550199"),
    ("Mina Hermina",    "15555550199"),
]


def normalize_phone(p: str) -> str:
    p = (p or "").strip()
    if not p:
        return p
    if not p.startswith("+"):
        p = "+" + p
    return p


def ensure_db():
    if not DB_PATH.exists():
        raise SystemExit(f"DB not found at {DB_PATH}. Did you run the bot once?")


def main():
    ensure_db()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Make sure readers table exists
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='readers'"
    )
    if not cur.fetchone():
        conn.close()
        raise SystemExit("Table 'readers' not found in DB. Aborting.")

    # Optional: add 'kind' column if you want to tag inside vs reading
    cur.execute("PRAGMA table_info(readers)")
    cols = [c[1] for c in cur.fetchall()]
    has_kind = "kind" in cols

    if not has_kind:
        try:
            cur.execute("ALTER TABLE readers ADD COLUMN kind TEXT")
            conn.commit()
            print("Added 'kind' column to readers table.")
        except Exception as e:
            print("Could not add 'kind' column (may already exist):", e)

    def insert_group(rows, kind_label):
        print(f"\n--- Seeding {kind_label} ---")
        for name, raw_phone in rows:
            phone = normalize_phone(raw_phone)
            cur.execute(
                """
                INSERT OR IGNORE INTO readers (name, phone, kind)
                VALUES (?, ?, ?)
                """,
                (name, phone, kind_label),
            )
            if cur.rowcount == 0:
                print(f"  (exists) {name} {phone}")
            else:
                print(f"  (inserted) {name} {phone}")

    insert_group(PILOT_SUBDEACONS, "inside")
    insert_group(PILOT_READERS, "reading")

    conn.commit()
    conn.close()
    print("\nDone seeding pilot readers.")


if __name__ == "__main__":
    main()
