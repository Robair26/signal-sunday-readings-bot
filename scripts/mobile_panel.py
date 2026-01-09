# scripts/mobile_panel.py
# Mobile-friendly day-of check-in panel (Flask)
# - Login with a single password (env PANEL_PASSWORD)
# - View roster for a date (defaults to next Sunday)
# - Tap to mark Arrived / Read / No-show (+ choose a substitute)
# - Writes to existing data/bot.db

import os, sqlite3, datetime, zoneinfo
from flask import Flask, request, redirect, url_for, render_template_string, session, abort, flash

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = os.getenv("BOT_DB", "data/bot.db")
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "changeme")  # set this!
SECRET_KEY = os.getenv("PANEL_SECRET", "please-change-this")

READING_ROLES = ["Pauline", "Catholic Epistle", "Acts"]

app = Flask(__name__)
app.secret_key = SECRET_KEY

# ---------- DB helpers ----------
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def next_sunday():
    today = datetime.datetime.now(TZ).date()
    days_ahead = (6 - today.weekday()) % 7  # Sunday = 6
    return today + datetime.timedelta(days=days_ahead)

def parse_date(s):
    return datetime.date.fromisoformat(s) if s else next_sunday()

def get_roster(date_):
    with connect() as conn:
        cur = conn.cursor()
        cur.execute("""
          SELECT a.id, a.date, a.role, a.status, a.arrived, a.read,
                 a.sub_reader_id,
                 r.id AS reader_id, r.name AS assigned_name, r.phone AS assigned_phone,
                 (SELECT name FROM readers WHERE id=a.sub_reader_id)  AS sub_name,
                 (SELECT phone FROM readers WHERE id=a.sub_reader_id) AS sub_phone
          FROM assignments a
          JOIN readers r ON r.id = a.reader_id
          WHERE a.date = ?
          ORDER BY CASE a.role
                     WHEN 'Pauline' THEN 1
                     WHEN 'Catholic Epistle' THEN 2
                     WHEN 'Acts' THEN 3
                     ELSE 99
                   END, assigned_name
        """, (str(date_),))
        rows = cur.fetchall()

        cur.execute("SELECT id, name, phone FROM readers ORDER BY name")
        readers = cur.fetchall()

    return rows, readers

def update_arrived(date_, role, checked_by):
    with connect() as conn:
        cur = conn.cursor()
        cur.execute("""
          UPDATE assignments
          SET arrived=1, checked_by=?, checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""", (checked_by, str(date_), role))
        conn.commit()

def update_read(date_, role, checked_by, sub_reader_id=None):
    with connect() as conn:
        cur = conn.cursor()
        cur.execute("""
          UPDATE assignments
          SET read=1,
              status='completed',
              sub_reader_id=COALESCE(?, sub_reader_id),
              checked_by=?,
              checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""",
          (sub_reader_id, checked_by, str(date_), role))
        conn.commit()

def mark_no_show(date_, role, checked_by, sub_reader_id=None):
    with connect() as conn:
        cur = conn.cursor()
        # mark original as no_show (arrived/read cleared)
        cur.execute("""
          UPDATE assignments
          SET arrived=0,
              read=0,
              status='no_show',
              checked_by=?,
              checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""",
          (checked_by, str(date_), role))
        # if we have a sub, we also mark read/completed using same row’s sub_reader_id
        if sub_reader_id:
            cur.execute("""
              UPDATE assignments
              SET sub_reader_id=?,
                  status='completed',
                  read=1
              WHERE date=? AND role=?""",
              (sub_reader_id, str(date_), role))
        conn.commit()

# ---------- Auth ----------
def require_login(fn):
    def wrapper(*args, **kwargs):
        if not session.get("auth_ok"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    wrapper.__name__ = fn.__name__
    return wrapper

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        pwd = request.form.get("password","")
        if pwd == PANEL_PASSWORD:
            session["auth_ok"] = True
            session["user"] = request.form.get("who", "admin")
            return redirect(request.args.get("next") or url_for("panel"))
        else:
            flash("Wrong password.")
    return render_template_string(LOGIN_HTML)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ---------- UI ----------
@app.route("/")
@require_login
def panel():
    date_str = request.args.get("date")
    d = parse_date(date_str)
    rows, readers = get_roster(d)
    return render_template_string(PANEL_HTML,
        date=d, rows=rows, readers=readers,
        username=session.get("user","admin"))

@app.post("/action")
@require_login
def action():
    date_str = request.form.get("date")
    role = request.form.get("role")
    act = request.form.get("act")
    sub_reader_id = request.form.get("sub_reader_id") or None
    d = parse_date(date_str)
    who = session.get("user","admin")

    if role not in READING_ROLES:
        abort(400, "Invalid role")

    try:
        if act == "arrived":
            update_arrived(d, role, who)
            flash(f"{role}: marked ARRIVED")
        elif act == "read":
            s_id = int(sub_reader_id) if sub_reader_id else None
            update_read(d, role, who, s_id)
            flash(f"{role}: marked READ" + (f" (sub id {s_id})" if s_id else ""))
        elif act == "no_show":
            s_id = int(sub_reader_id) if sub_reader_id else None
            mark_no_show(d, role, who, s_id)
            if s_id:
                flash(f"{role}: NO-SHOW; sub assigned and marked READ")
            else:
                flash(f"{role}: NO-SHOW recorded")
        else:
            abort(400, "Invalid action")
    except Exception as e:
        flash(f"Error: {e}")

    return redirect(url_for("panel", date=str(d)))

# ---------- HTML (inline, mobile-first with Tailwind CDN) ----------
LOGIN_HTML = """
<!doctype html>
<html><head>
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <script src="https://cdn.tailwindcss.com"></script>
  <title>Check-In Login</title>
</head>
<body class="min-h-screen bg-gray-50 flex items-center justify-center">
  <form method="post" class="bg-white shadow-lg rounded-2xl p-6 w-11/12 max-w-sm">
    <h1 class="text-xl font-semibold mb-4">Check-In Panel</h1>
    {% for m in get_flashed_messages() %}
      <div class="text-red-600 text-sm mb-2">{{m}}</div>
    {% endfor %}
    <label class="block text-sm mb-1">Your name (for logs)</label>
    <input name="who" class="w-full border rounded-lg p-2 mb-3" placeholder="Robair" />
    <label class="block text-sm mb-1">Password</label>
    <input name="password" type="password" class="w-full border rounded-lg p-2 mb-4" placeholder="••••••••" />
    <button class="w-full bg-black text-white rounded-xl py-2">Enter</button>
  </form>
</body></html>
"""

PANEL_HTML = """
<!doctype html>
<html><head>
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <script src="https://cdn.tailwindcss.com"></script>
  <title>Check-In — {{date.strftime("%b %-d")}}</title>
</head>
<body class="bg-gray-50">
  <div class="max-w-xl mx-auto p-4">
    <div class="flex items-center justify-between mb-3">
      <div>
        <div class="text-xs text-gray-500">Signed in as</div>
        <div class="font-semibold">{{username}}</div>
      </div>
      <a href="{{url_for('logout')}}" class="text-sm text-gray-600 underline">Logout</a>
    </div>

    <h1 class="text-2xl font-bold mb-1">Sunday Check-In</h1>
    <div class="text-gray-600 mb-4">{{date.strftime("%A, %b %-d, %Y")}}</div>

    {% for m in get_flashed_messages() %}
      <div class="bg-green-50 text-green-800 text-sm rounded-lg p-2 mb-3">{{m}}</div>
    {% endfor %}

    {% for row in rows %}
      <div class="bg-white rounded-2xl shadow p-3 mb-3">
        <div class="flex items-center justify-between">
          <div>
            <div class="text-xs text-gray-500">Role</div>
            <div class="font-semibold">{{row['role']}}</div>
          </div>
          <div class="text-right">
            <div class="text-xs text-gray-500">Assigned</div>
            <div class="font-medium">{{row['assigned_name']}} <span class="text-gray-500 text-xs">({{row['assigned_phone']}})</span></div>
          </div>
        </div>

        <div class="flex gap-2 mt-3 text-sm">
          <span class="px-2 py-1 rounded-full {{'bg-emerald-100 text-emerald-800' if row['status']=='confirmed' else ('bg-blue-100 text-blue-800' if row['status']=='completed' else ('bg-amber-100 text-amber-800' if row['status']=='assigned' else 'bg-rose-100 text-rose-800'))}}">
            {{row['status'] or '—'}}
          </span>
          <span class="px-2 py-1 rounded-full {{ 'bg-emerald-100 text-emerald-800' if row['arrived'] else 'bg-gray-100 text-gray-700' }}">Arrived {{'✅' if row['arrived'] else '—'}}</span>
          <span class="px-2 py-1 rounded-full {{ 'bg-blue-100 text-blue-800' if row['read'] else 'bg-gray-100 text-gray-700' }}">Read {{'📖' if row['read'] else '—'}}</span>
          {% if row['sub_reader_id'] %}
            <span class="px-2 py-1 rounded-full bg-purple-100 text-purple-800">Sub: {{row['sub_name']}} ({{row['sub_phone']}})</span>
          {% endif %}
        </div>

        <form action="{{url_for('action')}}" method="post" class="mt-3">
          <input type="hidden" name="date" value="{{date.isoformat()}}" />
          <input type="hidden" name="role" value="{{row['role']}}" />
          <div class="grid grid-cols-1 gap-2">
            <button name="act" value="arrived" class="w-full rounded-xl py-2 bg-emerald-600 text-white">Mark Arrived</button>
            <div class="flex gap-2">
              <select name="sub_reader_id" class="flex-1 border rounded-xl p-2">
                <option value="">(Optional) Choose substitute</option>
                {% for r in readers %}
                  <option value="{{r['id']}}">{{r['name']}} ({{r['phone']}})</option>
                {% endfor %}
              </select>
              <button name="act" value="read" class="px-4 rounded-xl bg-blue-600 text-white">Mark Read</button>
            </div>
            <div class="flex gap-2">
              <select name="sub_reader_id" class="flex-1 border rounded-xl p-2">
                <option value="">(Optional) Sub for no-show</option>
                {% for r in readers %}
                  <option value="{{r['id']}}">{{r['name']}} ({{r['phone']}})</option>
                {% endfor %}
              </select>
              <button name="act" value="no_show" class="px-4 rounded-xl bg-rose-600 text-white">No-show</button>
            </div>
          </div>
        </form>
      </div>
    {% else %}
      <div class="text-gray-600">No assignments for this date.</div>
    {% endfor %}
  </div>
</body></html>
"""

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5001, help="Port to run the panel on")
    args = parser.parse_args()

    port = args.port
    app.run(host="0.0.0.0", port=port, debug=False)


