# scripts/day_of_checkin.py
import os, sqlite3, datetime, zoneinfo, argparse, sys
TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = os.getenv("BOT_DB", "data/bot.db")

READING_ROLES = ["Pauline", "Catholic Epistle", "Acts"]

def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def parse_date(s):
    if s:
        return datetime.date.fromisoformat(s)
    # default: next Sunday (or today if Sun)
    today = datetime.datetime.now(TZ).date()
    days_ahead = (6 - today.weekday()) % 7
    return today + datetime.timedelta(days=days_ahead)

def roster(conn, service_date):
    cur = conn.cursor()
    cur.execute("""
      SELECT a.id, a.role, a.status, a.arrived, a.read,
             a.sub_reader_id, r.name AS assigned_name, r.phone AS assigned_phone,
             (SELECT name FROM readers WHERE id=a.sub_reader_id) AS sub_name,
             (SELECT phone FROM readers WHERE id=a.sub_reader_id) AS sub_phone
      FROM assignments a
      JOIN readers r ON r.id = a.reader_id
      WHERE a.date = ?
      ORDER BY CASE a.role
                 WHEN 'Pauline' THEN 1
                 WHEN 'Catholic Epistle' THEN 2
                 WHEN 'Acts' THEN 3
                 ELSE 99
               END, r.name
    """, (str(service_date),))
    return cur.fetchall()

def _find_assignment(conn, service_date, role):
    cur = conn.cursor()
    cur.execute("""
      SELECT * FROM assignments
      WHERE date=? AND role=? 
      ORDER BY id DESC LIMIT 1
    """, (str(service_date), role))
    return cur.fetchone()

def _find_reader_by_phone_or_name(conn, token):
    cur = conn.cursor()
    # try phone exact
    cur.execute("SELECT * FROM readers WHERE phone=?", (token,))
    row = cur.fetchone()
    if row: return row
    # try name (case-insensitive)
    cur.execute("SELECT * FROM readers WHERE lower(name)=lower(?)", (token,))
    return cur.fetchone()

def cmd_list(args):
    conn = connect()
    d = parse_date(args.date)
    rows = roster(conn, d)
    print(f"🗓️ Roster for {d:%A, %b %-d}")
    for row in rows:
        status = row["status"]
        arrived = "✅" if row["arrived"] else "—"
        read = "📖" if row["read"] else "—"
        sub = f" (sub: {row['sub_name']} {row['sub_phone']})" if row["sub_reader_id"] else ""
        print(f"• {row['role']:<18} {row['assigned_name']} {row['assigned_phone']}  [{status}]  arrived:{arrived} read:{read}{sub}")
    conn.close()

def cmd_arrived(args):
    conn = connect()
    d = parse_date(args.date)
    role = args.role
    who = args.who
    checked_by = args.by or "admin"

    a = _find_assignment(conn, d, role)
    if not a:
        print(f"❌ No assignment found for role '{role}' on {d}")
        sys.exit(1)

    # optional: verify identity matches assignment
    if who:
        r = _find_reader_by_phone_or_name(conn, who)
        if not r:
            print(f"❌ Reader '{who}' not found")
            sys.exit(1)
        if r["id"] != a["reader_id"]:
            print(f"⚠️ Warning: '{who}' is not the assigned reader for {role} (assigned_id={a['reader_id']}, who_id={r['id']}). Marking arrived anyway.")

    cur = conn.cursor()
    cur.execute("""
      UPDATE assignments
      SET arrived=1, checked_by=?, checked_at=?
      WHERE id=?
    """, (checked_by, datetime.datetime.now(TZ).isoformat(timespec="seconds"), a["id"]))
    conn.commit()
    print(f"✅ Marked ARRIVED: {role} on {d}")
    conn.close()

def cmd_read(args):
    conn = connect()
    d = parse_date(args.date)
    role = args.role
    sub_token = args.sub  # optional: name or phone of substitute
    checked_by = args.by or "admin"

    a = _find_assignment(conn, d, role)
    if not a:
        print(f"❌ No assignment found for role '{role}' on {d}")
        sys.exit(1)

    sub_id = None
    if sub_token:
        r = _find_reader_by_phone_or_name(conn, sub_token)
        if not r:
            print(f"❌ Substitute '{sub_token}' not found in readers")
            sys.exit(1)
        sub_id = r["id"]

    cur = conn.cursor()
    # If a sub read, save sub_reader_id and mark original as completed, read=1
    cur.execute("""
      UPDATE assignments
      SET read=1,
          status='completed',
          sub_reader_id=COALESCE(?, sub_reader_id),
          checked_by=?,
          checked_at=?
      WHERE id=?
    """, (sub_id, checked_by, datetime.datetime.now(TZ).isoformat(timespec="seconds"), a["id"]))
    conn.commit()
    who = f" with sub {sub_token}" if sub_id else ""
    print(f"✅ Marked READ: {role} on {d}{who}")
    conn.close()

def cmd_unread(args):
    conn = connect()
    d = parse_date(args.date)
    role = args.role
    cur = conn.cursor()
    a = _find_assignment(conn, d, role)
    if not a:
        print(f"❌ No assignment found for role '{role}' on {d}")
        sys.exit(1)
    cur.execute("""
      UPDATE assignments
      SET read=0, status=CASE WHEN status='completed' THEN 'confirmed' ELSE status END,
          sub_reader_id=NULL
      WHERE id=?
    """, (a["id"],))
    conn.commit()
    print(f"↩️ Unmarked READ: {role} on {d}")
    conn.close()

def main():
    ap = argparse.ArgumentParser(description="Day-of Check-In Tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="show roster and day-of status")
    p_list.add_argument("--date", help="YYYY-MM-DD")
    p_list.set_defaults(func=cmd_list)

    p_arr = sub.add_parser("arrived", help="mark the assigned reader as arrived")
    p_arr.add_argument("--role", required=True, choices=READING_ROLES)
    p_arr.add_argument("--date", help="YYYY-MM-DD")
    p_arr.add_argument("--who", help="optional: phone or exact name to verify")
    p_arr.add_argument("--by", help="checked by (name)")
    p_arr.set_defaults(func=cmd_arrived)

    p_read = sub.add_parser("read", help="mark the reading as completed; optional substitute")
    p_read.add_argument("--role", required=True, choices=READING_ROLES)
    p_read.add_argument("--date", help="YYYY-MM-DD")
    p_read.add_argument("--sub", help="optional: phone or exact name of substitute")
    p_read.add_argument("--by", help="checked by (name)")
    p_read.set_defaults(func=cmd_read)

    p_unread = sub.add_parser("unread", help="undo read/sub mark")
    p_unread.add_argument("--role", required=True, choices=READING_ROLES)
    p_unread.add_argument("--date", help="YYYY-MM-DD")
    p_unread.set_defaults(func=cmd_unread)

    args = ap.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()

