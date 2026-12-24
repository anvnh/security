"""Authentication routes demonstrating SQL Injection Authentication Bypass via UNION."""

from urllib.parse import urlparse
from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
)
from app.authentication import authenticate
from app.db import get_db
from app.login_demo_events import is_loopback_request, monitor_run
from app.security import (
    get_security_mode,
    hash_password,
    login_user,
    logout_user,
)

auth_bp = Blueprint("auth", __name__)
INVALID_CREDENTIALS = "Invalid username or password."
LOGIN_LOCKED = "Too many failed login attempts."


def _get_safe_next_url(target: str | None) -> str | None:
    """Validate that a post-auth redirect target is a safe local relative path."""
    if not target:
        return None
    candidate = target.strip()
    if not candidate.startswith("/") or candidate.startswith(("//", "/\\")):
        return None
    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc or "\\" in parsed.netloc:
        return None
    return candidate


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user account."""
    next_url = _get_safe_next_url(
        request.form.get("next") if request.method == "POST" else request.args.get("next")
    )

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        bio = request.form.get("bio", "").strip()

        if not username or not password:
            flash("Username and password are required.", "danger")
            return render_template("auth/register.html", next_url=next_url), 400

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()

        if existing:
            flash("Username is already taken.", "danger")
            return render_template("auth/register.html", next_url=next_url), 409

        password_hash = hash_password(password)
        cursor = db.execute(
            "INSERT INTO users (username, password_hash, bio) VALUES (?, ?, ?)",
            (username, password_hash, bio),
        )
        db.commit()

        login_user(cursor.lastrowid)
        flash("Registration successful. Welcome!", "success")
        return redirect(next_url or url_for("blog.index"))

    return render_template("auth/register.html", next_url=next_url)


def _demo_alerts_enabled():
    return is_loopback_request() and current_app.config.get(
        "LOGIN_DEMO_ALERTS_ENABLED", True
    )


@auth_bp.get("/login/demo-alerts")
def login_demo_alerts():
    """Return presentation notifications from the isolated fixture."""
    if not _demo_alerts_enabled():
        abort(403)
    run = monitor_run(current_app.config["DATABASE"])
    alerts = []
    if run:
        for check in run["events"]:
            message = {401: INVALID_CREDENTIALS, 429: LOGIN_LOCKED}.get(check["status"])
            lock_html = ""
            if check["lock"]:
                lock_html = render_template(
                    "auth/login_lock.html",
                    login_lock={
                        "kind": check["lock"],
                        "retry_after": check["lock_remaining"],
                        "unlock_at": check["unlock_at"],
                        "observed_at": check["lock_observed_at"],
                    },
                    demo_lock=True,
                )
            alerts.append({
                "message": message,
                "lock_html": lock_html,
            })
    response = jsonify(run_id=run["id"] if run else None, alerts=alerts)
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Login route demonstrating SQL Injection authentication bypass via UNION vs parameterized query."""
    next_url = _get_safe_next_url(
        request.form.get("next") if request.method == "POST" else request.args.get("next")
    )

    # A submitted form already carries the real response alerts.
    show_demo_alerts = request.method == "GET" and _demo_alerts_enabled()
    context = {
        "next_url": next_url,
        "show_demo_alerts": show_demo_alerts,
    }
    if show_demo_alerts:
        run = monitor_run(current_app.config["DATABASE"])
        if run and run["phase"] not in {"running", "paused"}:
            context["previous_demo_run"] = run["id"]

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Please provide both username and password.", "danger")
            return render_template("auth/login.html", **context), 400

        result = authenticate(username, password)
        lock_headers = {}
        if result.lock:
            context["login_lock"] = result.lock
            lock_headers["X-Login-Lock"] = result.lock.kind
            lock_headers["X-Login-Lock-Remaining"] = str(result.lock.retry_after)
            lock_headers["X-Login-Lock-Expires-At"] = str(result.lock.unlock_at)
            lock_headers["X-Login-Lock-Observed-At"] = str(result.lock.observed_at)

        if result.retry_after:
            flash(LOGIN_LOCKED, "danger")
            lock_headers["Retry-After"] = str(result.retry_after)
            return render_template("auth/login.html", **context), 429, lock_headers

        if result.database_error is not None:
            flash(f"Database Error: {result.database_error}", "danger")
            return render_template("auth/login.html", **context), 400

        if result.user is not None:
            login_user(result.user["id"])
            flash(f"Logged in successfully as {result.user['username']}.", "success")
            return redirect(next_url or url_for("blog.index"))

        flash(INVALID_CREDENTIALS, "danger")
        return render_template("auth/login.html", **context), 401, lock_headers

    return render_template("auth/login.html", **context)


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    """Log out current user while preserving security mode."""
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("blog.index"))


@auth_bp.route("/profile")
def profile():
    """View the authenticated user's profile."""
    user_id = session.get("user_id")
    if not user_id:
        flash("Please sign in to view your profile.", "warning")
        return redirect(url_for("auth.login", next=url_for("auth.profile")))

    db = get_db()
    user = db.execute(
        "SELECT id, username, bio, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if not user:
        logout_user()
        flash("Please sign in to view your profile.", "warning")
        return redirect(url_for("auth.login", next=url_for("auth.profile")))

    posts = db.execute(
        "SELECT id, title, created_at FROM posts WHERE user_id = ? ORDER BY created_at DESC",
        (user["id"],),
    ).fetchall()
    comments = db.execute(
        "SELECT c.id, c.post_id, c.content, c.created_at, p.title AS post_title "
        "FROM comments c JOIN posts p ON c.post_id = p.id "
        "WHERE c.user_id = ? ORDER BY c.created_at DESC",
        (user["id"],),
    ).fetchall()

    return render_template(
        "auth/profile.html",
        user=user,
        posts=posts,
        comments=comments,
    )
