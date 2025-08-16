# access.py
import os
from datetime import datetime, date
from functools import wraps

from flask import Blueprint, request, session, redirect, url_for, render_template_string, abort
from flask_sqlalchemy import SQLAlchemy
import bcrypt

# ---- single SQLAlchemy instance (imported by app.py) ----
db = SQLAlchemy()

# -------------------- Models --------------------
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, index=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    role = db.Column(db.String(16), default="user")

    # Quotas
    daily_limit   = db.Column(db.Integer, default=1800)   # واحد مصرف: ثانیه صوت یا تعداد درخواست
    monthly_limit = db.Column(db.Integer, default=36000)
    used_today    = db.Column(db.Integer, default=0)
    used_month    = db.Column(db.Integer, default=0)
    last_reset_date  = db.Column(db.Date, default=date.today)
    last_reset_month = db.Column(db.String(7), default=lambda: datetime.now().strftime("%Y-%m"))

    created_at    = db.Column(db.DateTime, default=datetime.utcnow)
    last_login_at = db.Column(db.DateTime)

    # ---- password helpers ----
    def set_password(self, plain: str):
        self.password_hash = bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def check_password(self, plain: str) -> bool:
        return bcrypt.checkpw(plain.encode("utf-8"), self.password_hash.encode("utf-8"))

    # ---- quota helpers ----
    def lazy_reset(self):
        # daily reset
        today = date.today()
        if self.last_reset_date != today:
            self.used_today = 0
            self.last_reset_date = today
        # monthly reset
        ym_now = datetime.now().strftime("%Y-%m")
        if self.last_reset_month != ym_now:
            self.used_month = 0
            self.last_reset_month = ym_now


class Job(db.Model):
    __tablename__ = "jobs"

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    units      = db.Column(db.Integer, nullable=False)  # مثلا مدت فایل (ثانیه)
    model_name = db.Column(db.String(64))
    language   = db.Column(db.String(16))
    status     = db.Column(db.String(16), default="ok")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", backref=db.backref("jobs", lazy="dynamic"))

# -------------------- Blueprint (UI/Auth/Admin) --------------------
bp = Blueprint("access", __name__)

@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(username=username).first()
        if not user or not user.check_password(password):
            return render_template_string(LOGIN_HTML, error="نام کاربری یا رمز عبور نادرست است.")
        session["uid"] = user.id
        user.last_login_at = datetime.utcnow()
        db.session.commit()
        nxt = request.args.get("next") or url_for("index")
        return redirect(nxt)
    return render_template_string(LOGIN_HTML, error=None)

@bp.route("/logout", methods=["GET", "POST"])
def logout():
    session.pop("uid", None)
    return redirect(url_for("index"))

LOGIN_HTML = """
<!doctype html><html lang="fa" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>ورود</title>
<style>
  body{font-family:sans-serif;max-width:420px;margin:40px auto;padding:0 16px}
  form{border:1px solid #ddd;border-radius:12px;padding:16px}
  label{display:block;margin-top:10px}
  input{width:100%;padding:10px;border:1px solid #bbb;border-radius:8px}
  button{margin-top:14px;padding:10px 14px;border:0;border-radius:10px;background:#111;color:#fff;cursor:pointer}
  .err{color:#b00020;margin:10px 0}
  a{display:inline-block;margin-top:12px}
</style></head><body>
  <h2>ورود</h2>
  {% if error %}<div class="err">{{ error }}</div>{% endif %}
  <form method="POST">
    <label>نام کاربری</label>
    <input name="username" placeholder="reza" required>
    <label>رمز عبور</label>
    <input name="password" type="password" placeholder="••••••••" required>
    <button type="submit">ورود</button>
  </form>
  <a href="{{ url_for('index') }}">بازگشت</a>
</body></html>
"""

# ---- session helpers / decorators ----
def get_current_user():
    uid = session.get("uid")
    return User.query.get(uid) if uid else None

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("access.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped

# ---- quota helpers ----
def ensure_quota(user: User, units: int):
    user.lazy_reset()
    if user.used_today + units > user.daily_limit:
        abort(429, description="سهمیه روزانه شما تمام شده است.")
    if user.used_month + units > user.monthly_limit:
        abort(429, description="سهمیه ماهانه شما تمام شده است.")

def charge_quota(user: User, units: int):
    user.used_today += units
    user.used_month += units
    db.session.commit()

def log_job(user: User, units: int, model_name: str = None, language: str = None, status: str = "ok"):
    j = Job(user_id=user.id, units=units, model_name=model_name, language=language, status=status)
    db.session.add(j)
    db.session.commit()

def extract_units(req) -> int:
    """
    واحد مصرف را از درخواست می‌خواند:
      - اگر فرم/JSON فیلد 'duration_sec' داشت، همان.
      - در غیر این صورت 60 (ثانیه) به‌عنوان پیش‌فرض.
    """
    val = None
    if req.is_json and isinstance(req.get_json(silent=True), dict):
        val = req.get_json().get("duration_sec")
    if val is None:
        val = req.form.get("duration_sec", "60")
    try:
        u = int(val)
    except Exception:
        u = 60
    return max(1, u)

# ---- user dashboard ----
@bp.route("/dashboard")
@login_required
def dashboard():
    me = get_current_user()
    me.lazy_reset()
    db.session.commit()

    jobs = (Job.query.filter_by(user_id=me.id)
            .order_by(Job.created_at.desc())
            .limit(10).all())

    items = "".join([
        f"<li>{j.created_at.strftime('%Y-%m-%d %H:%M:%S')} — units={j.units} — status={j.status}</li>"
        for j in jobs
    ]) or "<li style='color:#666'>بدون سابقه.</li>"

    html = f"""
    <!doctype html><html lang="fa" dir="rtl"><head>
    <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"/>
    <title>داشبورد</title>
    <style>
      body{{font-family:sans-serif;max-width:800px;margin:24px auto;padding:0 16px}}
      .card{{border:1px solid #ddd;border-radius:12px;padding:16px;margin:12px 0}}
      a.button{{display:inline-block;padding:8px 12px;background:#111;color:#fff;border-radius:10px;text-decoration:none}}
    </style></head><body>
      <div class="card">
        <h3>مصرف شما</h3>
        <p>روزانه: {me.used_today} / {me.daily_limit} — ماهانه: {me.used_month} / {me.monthly_limit}</p>
        <p style="color:#666">آخرین ریست روزانه: {me.last_reset_date} — دوره ماهانه: {me.last_reset_month}</p>
        <p><a class="button" href="{url_for('access.logout')}">خروج</a></p>
      </div>
      <div class="card">
        <h3>۱۰ مصرف آخر</h3>
        <ul>{items}</ul>
      </div>
    </body></html>
    """
    return html

# ---- very simple admin (read/set quotas) ----
@bp.route("/admin/users")
@login_required
def admin_users():
    users = User.query.order_by(User.username.asc()).all()
    rows = []
    for u in users:
        u.lazy_reset()
        rows.append(
            f"<tr><td>{u.username}</td>"
            f"<td>{u.used_today}/{u.daily_limit}</td>"
            f"<td>{u.used_month}/{u.monthly_limit}</td>"
            f"<td><a href='{url_for('access.set_quota', username=u.username)}'>تنظیم سهمیه</a></td></tr>"
        )
    db.session.commit()
    table = (
        "<table border=1 cellpadding=8>"
        "<tr><th>کاربر</th><th>روزانه</th><th>ماهانه</th><th>ویرایش</th></tr>"
        + "".join(rows) + "</table>"
    )
    return f"<!doctype html><meta charset='utf-8'><div style='max-width:720px;margin:24px auto;font-family:sans-serif'>{table}</div>"

@bp.route("/admin/user/<username>/quota", methods=["GET", "POST"])
@login_required
def set_quota(username):
    u = User.query.filter_by(username=username).first()
    if not u:
        return "User not found", 404

    if request.method == "POST":
        try:
            u.daily_limit = int(request.form.get("daily_limit", u.daily_limit))
            u.monthly_limit = int(request.form.get("monthly_limit", u.monthly_limit))
            db.session.commit()
            return redirect(url_for("access.admin_users"))
        except Exception as e:
            return f"Error: {e}", 400

    return f"""
    <!doctype html><meta charset='utf-8'>
    <div style='max-width:420px;margin:24px auto;font-family:sans-serif'>
      <h3>تنظیم سهمیه برای {u.username}</h3>
      <form method="POST" style="display:grid;gap:12px">
        <label>سقف روزانه:
          <input type="number" name="daily_limit" value="{u.daily_limit}" required>
        </label>
        <label>سقف ماهانه:
          <input type="number" name="monthly_limit" value="{u.monthly_limit}" required>
        </label>
        <button type="submit">ذخیره</button>
      </form>
      <p><a href="{url_for('access.admin_users')}">بازگشت</a></p>
    </div>
    """

# -------------------- Bootstrap / Init --------------------
def init_access(app):
    # DB config
    app.config.setdefault("SQLALCHEMY_DATABASE_URI", os.environ.get("DATABASE_URL", "sqlite:///app.db"))
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")

    db.init_app(app)
    app.register_blueprint(bp)

    # Create tables + seed (edit this list as you wish)
    with app.app_context():
        db.create_all()
        if User.query.count() == 0:
            seed = [
                ("reza",  "reza123",  2000, 40000),
                ("sara",  "sara123",  1500, 30000),
                ("mahdi", "mahdi123", 1000, 20000),
            ]
            for u, p, dlim, mlim in seed:
                user = User(username=u, daily_limit=dlim, monthly_limit=mlim)
                user.set_password(p)
                db.session.add(user)
            db.session.commit()
