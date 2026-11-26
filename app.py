import os
import sqlite3
from datetime import date, timedelta
from flask import Flask, render_template, request, redirect, session, url_for, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Try loading .env if present
env_file = os.path.join(BASE_DIR, ".env")
if os.path.exists(env_file):
    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
    static_url_path="/static"
)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-this-key-scpt-2026")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# PostgreSQL vs SQLite detection
USE_POSTGRES = bool(DATABASE_URL and (DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")))

if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row


class DBConnection:
    """Unified wrapper around SQLite3 and PostgreSQL connections."""
    def __init__(self, raw_conn, is_sqlite=True):
        self.raw_conn = raw_conn
        self.is_sqlite = is_sqlite

    def execute(self, query, params=None):
        if self.is_sqlite:
            # Adapt query for SQLite:
            # 1. Convert parameter markers %s -> ?
            query = query.replace("%s", "?")
            # 2. Convert PostgreSQL cast created_at::date to DATE(created_at)
            query = query.replace("created_at::date", "DATE(created_at)")
            
            cur = self.raw_conn.cursor()
            if params is not None:
                cur.execute(query, params)
            else:
                cur.execute(query)
            return cur
        else:
            cur = self.raw_conn.cursor()
            if params is not None:
                cur.execute(query, params)
            else:
                cur.execute(query)
            return cur

    def commit(self):
        self.raw_conn.commit()

    def rollback(self):
        self.raw_conn.rollback()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        self.raw_conn.close()


def get_db_connection():
    if USE_POSTGRES:
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10)
        return DBConnection(conn, is_sqlite=False)
    else:
        if os.environ.get("VERCEL"):
            db_path = "/tmp/tracker.db"
        else:
            db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker.db")
        conn = sqlite3.connect(db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return DBConnection(conn, is_sqlite=True)


def init_db():
    with get_db_connection() as conn:
        if conn.is_sqlite:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fullname TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    username TEXT NOT NULL UNIQUE,
                    password TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS admins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS practice (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL REFERENCES users(username)
                        ON UPDATE CASCADE ON DELETE CASCADE,
                    language TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    difficulty TEXT NOT NULL DEFAULT 'Medium',
                    duration INTEGER NOT NULL CHECK (duration > 0),
                    status TEXT NOT NULL CHECK (status IN ('Completed', 'Pending')),
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id BIGSERIAL PRIMARY KEY,
                    fullname VARCHAR(100) NOT NULL,
                    email VARCHAR(150) NOT NULL UNIQUE,
                    username VARCHAR(50) NOT NULL UNIQUE,
                    password VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS admins (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(50) NOT NULL UNIQUE,
                    password VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS practice (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(50) NOT NULL REFERENCES users(username)
                        ON UPDATE CASCADE ON DELETE CASCADE,
                    language VARCHAR(50) NOT NULL,
                    topic VARCHAR(120) NOT NULL,
                    difficulty VARCHAR(20) NOT NULL DEFAULT 'Medium',
                    duration INTEGER NOT NULL CHECK (duration > 0),
                    status VARCHAR(20) NOT NULL CHECK (status IN ('Completed', 'Pending')),
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        conn.execute("CREATE INDEX IF NOT EXISTS idx_practice_username ON practice(username)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_practice_created_at ON practice(created_at)")

        # Create or update default admin account
        admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        if admin_username and admin_password:
            conn.execute(
                """INSERT INTO admins(username, password) VALUES(%s, %s)
                   ON CONFLICT(username) DO UPDATE SET password=EXCLUDED.password""",
                (admin_username, generate_password_hash(admin_password))
            )

        # Seed demo data matching screenshots if database is fresh
        user_count_row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
        user_count = user_count_row["c"] if user_count_row else 0
        if user_count == 0:
            demo_users = [
                ("Mathesh M", "mathesh56@gmail.com", "matheshganga", generate_password_hash("password123"), "2026-11-11 08:29:12.380390"),
                ("magisha", "magi369@gmail.com", "Magi", generate_password_hash("password123"), "2026-11-10 12:13:13.265175"),
                ("Kamal", "kamal27@gmail.com", "Kamalesh", generate_password_hash("password123"), "2026-11-10 12:11:43.740213"),
            ]
            for u in demo_users:
                conn.execute(
                    "INSERT INTO users(fullname, email, username, password, created_at) VALUES(%s, %s, %s, %s, %s)",
                    u
                )

        practice_count_row = conn.execute("SELECT COUNT(*) AS c FROM practice").fetchone()
        practice_count = practice_count_row["c"] if practice_count_row else 0
        if practice_count == 0:
            demo_practices = [
                ("matheshganga", "MongoDB", "Pipeline operations", "Easy", 30, "Completed", "Practiced aggregation pipeline stages like $match and $group.", "2026-11-11 08:31:57.803631"),
                ("Magi", "HTML", "aggregate functions", "Easy", 40, "Completed", "Practiced semantic tags, tables and forms in HTML.", "2026-11-10 12:14:27.730007")
            ]
            for p in demo_practices:
                conn.execute(
                    """INSERT INTO practice(username, language, topic, difficulty, duration, status, notes, created_at)
                       VALUES(%s, %s, %s, %s, %s, %s, %s, %s)""",
                    p
                )


def login_required():
    return "username" in session


# Route to serve CSS from either static/css or public/css seamlessly
@app.route("/css/<path:filename>")
def serve_css(filename):
    static_css = os.path.join(app.root_path, "static", "css")
    public_css = os.path.join(app.root_path, "public", "css")
    if os.path.exists(os.path.join(static_css, filename)):
        return send_from_directory(static_css, filename)
    elif os.path.exists(os.path.join(public_css, filename)):
        return send_from_directory(public_css, filename)
    return "CSS file not found", 404


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/health")
def health():
    with get_db_connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "database": "connected", "engine": "postgresql" if USE_POSTGRES else "sqlite"}


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        fullname = request.form.get("fullname", "").strip()
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not all([fullname, email, username, password]):
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))
        if confirm and password != confirm:
            flash("Passwords do not match.", "error")
            return redirect(url_for("register"))
        try:
            with get_db_connection() as conn:
                conn.execute(
                    "INSERT INTO users(fullname, email, username, password) VALUES(%s, %s, %s, %s)",
                    (fullname, email, username, generate_password_hash(password))
                )
        except Exception:
            flash("Username or email already exists.", "error")
            return redirect(url_for("register"))
        flash("Account created successfully. Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with get_db_connection() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE username=%s OR email=%s",
                (username, username.lower())
            ).fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session["username"] = user["username"]
            session["fullname"] = user["fullname"]
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/dashboard")
def dashboard():
    if not login_required():
        return redirect(url_for("login"))
    username = session["username"]
    with get_db_connection() as conn:
        total_topics = conn.execute(
            "SELECT COUNT(*) AS n FROM practice WHERE username=%s", (username,)
        ).fetchone()["n"]
        total_time = conn.execute(
            "SELECT COALESCE(SUM(duration), 0) AS n FROM practice WHERE username=%s", (username,)
        ).fetchone()["n"]
        completed = conn.execute(
            "SELECT COUNT(*) AS n FROM practice WHERE username=%s AND status='Completed'", (username,)
        ).fetchone()["n"]
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM practice WHERE username=%s AND status='Pending'", (username,)
        ).fetchone()["n"]
        practice_list = conn.execute(
            "SELECT * FROM practice WHERE username=%s ORDER BY id DESC", (username,)
        ).fetchall()
        recent_activity = conn.execute(
            "SELECT language, topic, status, created_at FROM practice WHERE username=%s ORDER BY id DESC LIMIT 5",
            (username,)
        ).fetchall()
        language_data = conn.execute(
            "SELECT language, COUNT(*) AS total FROM practice WHERE username=%s GROUP BY language ORDER BY total DESC",
            (username,)
        ).fetchall()
        date_rows = conn.execute(
            "SELECT DISTINCT DATE(created_at) AS day FROM practice WHERE username=%s", (username,)
        ).fetchall()

    dates = set()
    for r in date_rows:
        d_val = r["day"]
        if hasattr(d_val, "isoformat"):
            dates.add(d_val.isoformat())
        else:
            dates.add(str(d_val)[:10])

    progress = round((completed / total_topics) * 100) if total_topics else 0
    check_day = date.today()
    streak = 0
    if check_day.isoformat() not in dates:
        check_day -= timedelta(days=1)
    while check_day.isoformat() in dates:
        streak += 1
        check_day -= timedelta(days=1)

    labels = [r["language"] for r in language_data]
    values = [r["total"] for r in language_data]
    return render_template(
        "dashboard.html",
        fullname=session.get("fullname", ""),
        total_topics=total_topics,
        total_time=total_time,
        completed=completed,
        pending=pending,
        practice_list=practice_list,
        recent_activity=recent_activity,
        progress=progress,
        streak=streak,
        labels=labels,
        values=values
    )


@app.route("/add_practice", methods=["GET", "POST"])
def add_practice():
    if not login_required():
        return redirect(url_for("login"))
    if request.method == "POST":
        try:
            duration = int(request.form.get("duration", "0"))
        except ValueError:
            duration = 0
        language = request.form.get("language", "").strip()
        topic = request.form.get("topic", "").strip()
        if duration <= 0 or not language or not topic:
            flash("Enter a language, topic and a duration greater than zero.", "error")
            return redirect(url_for("add_practice"))
        data = (
            session["username"],
            language,
            topic,
            request.form.get("difficulty", "Medium"),
            duration,
            request.form.get("status", "Pending"),
            request.form.get("notes", "").strip()
        )
        with get_db_connection() as conn:
            conn.execute(
                """INSERT INTO practice(username, language, topic, difficulty, duration, status, notes)
                   VALUES(%s, %s, %s, %s, %s, %s, %s)""",
                data
            )
        return redirect(url_for("dashboard"))
    return render_template("add_practice.html")


@app.route("/view_practice/<int:id>")
def view_practice(id):
    if not login_required():
        return redirect(url_for("login"))
    with get_db_connection() as conn:
        practice = conn.execute(
            "SELECT * FROM practice WHERE id=%s AND username=%s", (id, session["username"])
        ).fetchone()
    if practice is None:
        return "Practice record not found", 404
    return render_template("view_practice.html", practice=practice)


@app.route("/edit/<int:id>", methods=["GET", "POST"])
@app.route("/edit_practice/<int:id>", methods=["GET", "POST"])
def edit_practice(id):
    if not login_required():
        return redirect(url_for("login"))
    with get_db_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM practice WHERE id=%s AND username=%s", (id, session["username"])
        ).fetchone()
        if existing is None:
            return "Practice record not found", 404
        if request.method == "POST":
            try:
                duration = int(request.form.get("duration", "0"))
            except ValueError:
                duration = 0
            if duration <= 0:
                flash("Practice duration must be greater than zero.", "error")
                return redirect(url_for("edit_practice", id=id))
            conn.execute(
                """UPDATE practice SET language=%s, topic=%s, difficulty=%s, duration=%s,
                   status=%s, notes=%s WHERE id=%s AND username=%s""",
                (
                    request.form.get("language", "").strip(),
                    request.form.get("topic", "").strip(),
                    request.form.get("difficulty", "Medium"),
                    duration,
                    request.form.get("status", "Pending"),
                    request.form.get("notes", "").strip(),
                    id,
                    session["username"]
                )
            )
            return redirect(url_for("dashboard"))
    return render_template("edit_practice.html", practice=existing)


@app.route("/delete/<int:id>", methods=["POST", "GET"])
@app.route("/delete_practice/<int:id>", methods=["POST", "GET"])
def delete_practice(id):
    if not login_required():
        return redirect(url_for("login"))
    with get_db_connection() as conn:
        conn.execute("DELETE FROM practice WHERE id=%s AND username=%s", (id, session["username"]))
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ------------------------- ADMIN AUTH & MANAGEMENT -------------------------

def admin_required():
    return "admin_id" in session


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with get_db_connection() as conn:
            admin = conn.execute(
                "SELECT id, username, password FROM admins WHERE username=%s",
                (username,)
            ).fetchone()

        if admin and check_password_hash(admin["password"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            return redirect(url_for("admin_dashboard"))

        flash("Invalid admin username or password.", "error")

    return render_template("admin_login.html")


@app.route("/admin/dashboard")
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("admin_login"))

    with get_db_connection() as conn:
        total_users = conn.execute(
            "SELECT COUNT(*) AS n FROM users"
        ).fetchone()["n"]
        total_practices = conn.execute(
            "SELECT COUNT(*) AS n FROM practice"
        ).fetchone()["n"]
        completed = conn.execute(
            "SELECT COUNT(*) AS n FROM practice WHERE status='Completed'"
        ).fetchone()["n"]
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM practice WHERE status='Pending'"
        ).fetchone()["n"]
        language_stats = conn.execute(
            """SELECT language, COUNT(*) AS total
               FROM practice GROUP BY language ORDER BY total DESC, language"""
        ).fetchall()
        latest_users = conn.execute(
            """SELECT fullname, username, email, created_at
               FROM users ORDER BY created_at DESC, id DESC LIMIT 10"""
        ).fetchall()

    return render_template(
        "admin_dashboard.html",
        total_users=total_users,
        total_practices=total_practices,
        completed=completed,
        pending=pending,
        language_stats=language_stats,
        latest_users=latest_users
    )


@app.route("/admin/users")
def admin_users():
    if not admin_required():
        return redirect(url_for("admin_login"))

    with get_db_connection() as conn:
        users = conn.execute(
            """SELECT u.id, u.fullname, u.username, u.email, u.created_at,
                      COUNT(p.id) AS practice_count
               FROM users u
               LEFT JOIN practice p ON p.username = u.username
               GROUP BY u.id, u.fullname, u.username, u.email, u.created_at
               ORDER BY u.created_at DESC, u.id DESC"""
        ).fetchall()

    return render_template("admin_users.html", users=users)


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
def admin_delete_user(user_id):
    if not admin_required():
        return redirect(url_for("admin_login"))

    with get_db_connection() as conn:
        deleted = conn.execute(
            "DELETE FROM users WHERE id=%s RETURNING username", (user_id,)
        ).fetchone()

    if deleted:
        flash("User and their practice records were deleted.", "success")
    else:
        flash("User not found.", "error")
    return redirect(url_for("admin_users"))


@app.route("/admin/practices")
def admin_practices():
    if not admin_required():
        return redirect(url_for("admin_login"))

    with get_db_connection() as conn:
        practices = conn.execute(
            """SELECT p.id, p.username, u.fullname, p.language, p.topic,
                      p.difficulty, p.duration, p.status, p.created_at
               FROM practice p
               LEFT JOIN users u ON u.username = p.username
               ORDER BY p.created_at DESC, p.id DESC"""
        ).fetchall()

    return render_template("admin_practices.html", practices=practices)


@app.route("/admin/practices/<int:practice_id>/delete", methods=["POST"])
def admin_delete_practice(practice_id):
    if not admin_required():
        return redirect(url_for("admin_login"))

    with get_db_connection() as conn:
        deleted = conn.execute(
            "DELETE FROM practice WHERE id=%s RETURNING id", (practice_id,)
        ).fetchone()

    if deleted:
        flash("Practice record deleted.", "success")
    else:
        flash("Practice record not found.", "error")
    return redirect(url_for("admin_practices"))


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


_db_initialized = False


@app.before_request
def ensure_database():
    global _db_initialized
    if request.path.startswith("/static") or request.path.startswith("/css"):
        return
    if not _db_initialized:
        try:
            init_db()
            _db_initialized = True
        except Exception as e:
            app.logger.warning(f"Database initialization deferred: {e}")
            if request.path in ("/", "/favicon.ico"):
                return
            raise


if __name__ == "__main__":
    init_db()
    print("=================================================================")
    print(" Smart Coding Practice Tracker is running!")
    print(" Local URL: http://127.0.0.1:5000")
    print(" Admin Login: http://127.0.0.1:5000/admin/login")
    print(" Default Admin: admin / admin123")
    print(" Default User: matheshganga / password123 (or Magi / password123)")
    print(" Database Engine:", "PostgreSQL" if USE_POSTGRES else "SQLite (tracker.db)")
    print("=================================================================")
    app.run(debug=True, port=5000)
