# scripts/attendance_panel.py
import os, sqlite3, datetime, zoneinfo
from flask import Flask, request, redirect, url_for, render_template_string, session, flash

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
DB_PATH = os.getenv("BOT_DB", "data/bot.db")

# Default password & secret – can be overridden via env vars
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "STmarkservice")
SECRET_KEY     = os.getenv("PANEL_SECRET", "change-this")

ROLES = ["Pauline", "Catholic Epistle", "Acts"]

app = Flask(__name__)
app.secret_key = SECRET_KEY


# ---------- DB helpers ----------

def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def next_sunday():
    t = datetime.datetime.now(TZ).date()
    return t + datetime.timedelta(days=(6 - t.weekday()) % 7)

def parse_date(s):
    return datetime.date.fromisoformat(s) if s else next_sunday()

def get_assignments(d):
    with conn() as db:
        cur = db.cursor()
        cur.execute("""
          SELECT a.id,a.date,a.role,a.status,a.arrived,a.read,a.sub_reader_id,
                 r.id as reader_id, r.name as name, r.phone as phone,
                 (SELECT name  FROM readers WHERE id=a.sub_reader_id)  as sub_name,
                 (SELECT phone FROM readers WHERE id=a.sub_reader_id)  as sub_phone
          FROM assignments a JOIN readers r ON r.id=a.reader_id
          WHERE a.date=? ORDER BY CASE a.role
            WHEN 'Pauline' THEN 1 WHEN 'Catholic Epistle' THEN 2 WHEN 'Acts' THEN 3 ELSE 99 END
        """, (str(d),))
        rows = cur.fetchall()
        cur.execute("SELECT id,name,phone FROM readers ORDER BY name")
        all_readers = cur.fetchall()
    return rows, all_readers

def update_arrived(d, role, who):
    with conn() as db:
        db.execute("""
          UPDATE assignments
          SET arrived=1,
              checked_by=?,
              checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""",
          (who, str(d), role))
        db.commit()

def mark_read(d, role, who, sub_id=None):
    with conn() as db:
        db.execute("""
          UPDATE assignments
          SET read=1,
              status='completed',
              sub_reader_id=COALESCE(?, sub_reader_id),
              checked_by=?,
              checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""",
          (sub_id, who, str(d), role))
        db.commit()

def mark_no_show(d, role, who, sub_id=None):
    with conn() as db:
        db.execute("""
          UPDATE assignments
          SET arrived=0,
              read=0,
              status='no_show',
              checked_by=?,
              checked_at=datetime('now','localtime')
          WHERE date=? AND role=?""",
          (who, str(d), role))
        if sub_id:
            db.execute("""
              UPDATE assignments
              SET sub_reader_id=?,
                  status='completed',
                  read=1
              WHERE date=? AND role=?""",
              (sub_id, str(d), role))
        db.commit()


# ---------- Auth wrapper ----------

def ensure_login(fn):
    def w(*a, **k):
        if not session.get("ok"):
            nxt = request.path
            if request.query_string:
                nxt = nxt + "?" + request.query_string.decode()
            return redirect(url_for("login", nxt=nxt))
        return fn(*a, **k)
    w.__name__ = fn.__name__
    return w


# ---------- Routes ----------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == PANEL_PASSWORD:
            session["ok"] = True
            session["who"] = request.form.get("who", "admin")
            return redirect(request.args.get("nxt") or url_for("panel"))
        flash("Wrong password.")
    return render_template_string(LOGIN_HTML)

@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/")
@ensure_login
def panel():
    d = parse_date(request.args.get("date"))
    rows, all_readers = get_assignments(d)
    return render_template_string(
        PANEL_HTML,
        date=d,
        rows=rows,
        readers=all_readers,
        user=session.get("who", "admin")
    )

@app.post("/do")
@ensure_login
def do():
    d    = parse_date(request.form.get("date"))
    role = request.form.get("role")
    act  = request.form.get("act")
    who  = session.get("who", "admin")
    sub  = request.form.get("sub_reader_id")
    sub_id = int(sub) if sub else None

    if act == "here":
        update_arrived(d, role, who)
        flash(f"{role}: marked arrived")
    elif act == "read":
        mark_read(d, role, who, sub_id=None)
        flash(f"{role}: marked read")
    elif act == "no_show":
        mark_no_show(d, role, who, sub_id)
        flash(f"{role}: no-show" + (f" → sub assigned" if sub_id else ""))

    return redirect(url_for("panel", date=str(d)))


# ---------- Templates ----------

LOGIN_HTML = """
<!doctype html><html><head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <script src="https://cdn.tailwindcss.com"></script>
  <title>Check-In Login</title>
</head>
<body class="min-h-screen bg-gray-50 flex items-center justify-center py-8">
  <form method="post"
        class="bg-white rounded-2xl shadow-lg p-6 w-11/12 max-w-sm space-y-4">
    <h1 class="text-xl font-semibold text-gray-900">Sunday Check-In</h1>

    {% for m in get_flashed_messages() %}
      <div class="text-rose-600 text-sm">{{ m }}</div>
    {% endfor %}

    <div>
      <label class="text-sm text-gray-700">Your name</label>
      <input name="who"
             class="w-full border rounded-lg p-2 mt-1"
             placeholder="Robair">
    </div>

    <div>
      <label class="text-sm text-gray-700">Password</label>
      <input name="password" type="password"
             class="w-full border rounded-lg p-2 mt-1"
             placeholder="••••••••">
    </div>

    <button class="w-full bg-black text-white rounded-xl py-2.5 mt-2">
      Enter
    </button>
  </form>
</body></html>
"""

PANEL_HTML = """
<!doctype html><html><head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <script src="https://cdn.tailwindcss.com"></script>
  <title>Sunday Check-In</title>
</head>
<body class="bg-gray-50">
<div class="min-h-screen flex items-start justify-center py-6">
  <div class="w-full max-w-2xl px-4">

    <!-- Top bar -->
    <div class="flex items-center justify-between mb-4">
      <div>
        <div class="text-xs text-gray-500">Signed in as</div>
        <div class="font-semibold text-gray-900">{{ user }}</div>
      </div>
      <div class="flex items-center gap-4 text-sm">
        <div class="text-gray-600">{{ date.strftime("%A, %b %-d, %Y") }}</div>
        <a href="{{ url_for('logout') }}"
           class="text-rose-600 hover:text-rose-700 font-medium">
          Logout
        </a>
      </div>
    </div>

    <!-- Flash messages -->
    {% for m in get_flashed_messages() %}
      <div class="mb-3 rounded-xl bg-emerald-50 text-emerald-800 text-sm px-3 py-2">
        {{ m }}
      </div>
    {% endfor %}

    <!-- Cards for each role -->
    <div class="space-y-4">
      {% for row in rows %}
        <div class="bg-white rounded-2xl shadow-md p-5 space-y-4">
          <div class="flex items-start justify-between gap-4">
            <div>
              <div class="text-xs uppercase tracking-wide text-gray-500">Role</div>
              <div class="text-lg font-bold text-gray-900">{{ row['role'] }}</div>

              <div class="mt-3 text-xs uppercase tracking-wide text-gray-500">Assigned</div>
              <div class="text-sm font-medium text-gray-900">
                {{ row['name'] }}
                <span class="text-xs text-gray-500">({{ row['phone'] }})</span>
              </div>
            </div>

            <div class="flex flex-col items-end gap-1 text-xs">
              <span class="inline-flex items-center rounded-full px-2 py-0.5
                           {% if row['status']=='completed' %}bg-emerald-50 text-emerald-700
                           {% elif row['status']=='no_show' %}bg-rose-50 text-rose-700
                           {% else %}bg-gray-100 text-gray-700{% endif %}">
                Status: {{ row['status'] or 'assigned' }}
              </span>
              <span class="inline-flex items-center rounded-full px-2 py-0.5
                           {% if row['arrived'] %}bg-sky-50 text-sky-700{% else %}bg-gray-100 text-gray-700{% endif %}">
                Arrived: {{ 'Yes' if row['arrived'] else 'No' }}
              </span>
            </div>
          </div>

          <form method="post" action="{{ url_for('do') }}" class="grid gap-3">
            <input type="hidden" name="date" value="{{ date.isoformat() }}">
            <input type="hidden" name="role" value="{{ row['role'] }}">

            <button name="act" value="here"
                    class="w-full rounded-xl py-2.5 bg-emerald-600 hover:bg-emerald-700
                           text-white text-base font-semibold">
              Mark Arrived
            </button>

            <button name="act" value="read"
                    class="w-full rounded-xl py-2.5 bg-blue-600 hover:bg-blue-700
                           text-white text-base font-semibold">
              Mark Read
            </button>

            <div class="border rounded-xl p-3 bg-slate-50">
              <div class="text-sm mb-2 text-gray-800">
                Not here → choose a substitute:
              </div>
              <select name="sub_reader_id"
                      class="w-full border rounded-lg p-2 mb-2 bg-white">
                <option value="">(Optional) Choose substitute…</option>
                {% for r in readers %}
                  <option value="{{ r['id'] }}">{{ r['name'] }} ({{ r['phone'] }})</option>
                {% endfor %}
              </select>

              <button name="act" value="no_show"
                      class="w-full rounded-xl py-2.5 bg-rose-600 hover:bg-rose-700
                             text-white text-base font-semibold">
                No-show (assign sub)
              </button>
            </div>
          </form>
        </div>
      {% endfor %}
    </div>
  </div>
</div>
</body></html>
"""


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5001)
    args = parser.parse_args()
    app.run(host="0.0.0.0", port=args.port, debug=False)
