"""Demonstration guide route for presenters, attacker control panel, and lab reset."""

from flask import (
    abort,
    Blueprint,
    Response,
    render_template,
    redirect,
    url_for,
    flash,
    current_app,
    request,
    jsonify,
)
from app.db import reset_db, get_db
from app.login_demo_events import (
    begin_run,
    clear_results,
    comparison,
    finish_run,
    is_loopback_request,
)
from app.login_limits import FAILURE_LIMIT, TEMPORARY_LOCK_SECONDS, WINDOW_SECONDS
from app.security import MODE_SECURE, get_security_mode

lab_bp = Blueprint("lab", __name__)


@lab_bp.after_request
def add_cors_headers(response):
    """Allow cross-origin credential exfiltration requests from the :5000 blog origin."""
    if request.path.startswith("/lab/api/"):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@lab_bp.route("/lab/guide")
def guide():
    """Presenter demonstration guide detailing root causes, test steps, and defenses."""
    return render_template(
        "lab/guide.html",
        login_failure_limit=FAILURE_LIMIT,
        login_window_seconds=WINDOW_SECONDS,
        temporary_lock_seconds=TEMPORARY_LOCK_SECONDS,
    )


def require_loopback():
    """Restrict the login check interface to local connections."""
    if not is_loopback_request():
        abort(403)


@lab_bp.get("/lab/attacker/login-checks")
def login_check_comparison():
    """Return completed results from each security mode."""
    require_loopback()
    response = jsonify(comparison(current_app.config["DATABASE"]))
    response.headers["Cache-Control"] = "no-store"
    return response


@lab_bp.post("/lab/attacker/login-checks")
def login_checks():
    """Stream a fixed regression suite using a disposable database."""
    require_loopback()
    if request.headers.get("X-Lab-Check") != "1" or request.get_data():
        abort(400)

    from app.login_checks import stream_login_checks

    mode = get_security_mode()
    scenario = request.args.get("scenario", "standard")
    if scenario not in {"standard", "temporary", "extended"}:
        abort(400)
    if scenario != "standard" and mode != MODE_SECURE:
        abort(409)
    database = current_app.config["DATABASE"]
    token = begin_run(database, mode)

    def run_checks():
        try:
            yield from stream_login_checks(mode, database, token, scenario)
        finally:
            finish_run(database, token)

    return Response(
        run_checks(),
        mimetype="application/x-ndjson",
        headers={"Cache-Control": "no-store"},
    )


@lab_bp.post("/lab/attacker/login-checks/control")
def login_checks_control():
    """Stop the active demo or clear the latest observations."""
    require_loopback()
    if request.headers.get("X-Lab-Check") != "1":
        abort(400)
    action = request.form.get("action")
    if action not in {"stop", "reset"}:
        abort(400)
    database = current_app.config["DATABASE"]
    if action == "reset":
        clear_results(database)
    else:
        finish_run(database)
    return "", 204


@lab_bp.route("/lab/attacker")
def attacker_panel():
    """Display the credential listener or the local password guessing model."""
    if request.args.get("tab") == "brute-force":
        require_loopback()
        return render_template(
            "lab/attacker.html",
            brute_force=True,
            login_failure_limit=FAILURE_LIMIT,
            login_window_seconds=WINDOW_SECONDS,
        )

    db = get_db()
    logs = db.execute(
        "SELECT * FROM captured_credentials ORDER BY created_at DESC"
    ).fetchall()
    return render_template("lab/attacker.html", logs=logs)


@lab_bp.route("/lab/api/captured-credentials", methods=["GET", "POST", "OPTIONS"])
def captured_credentials():
    """API endpoint to receive exfiltrated credentials from XSS or query active logs."""
    if request.method == "OPTIONS":
        return "", 204
    db = get_db()
    if request.method == "POST":
        data = request.get_json(silent=True) or request.form
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()
        source_page = data.get("source_page", "").strip() or request.referrer or ""
        user_agent = request.headers.get("User-Agent", "")

        if username or password:
            cursor = db.execute(
                "INSERT INTO captured_credentials (username, password, source_page, user_agent) VALUES (?, ?, ?, ?)",
                (username, password, source_page, user_agent),
            )
            db.commit()
            return jsonify({
                "status": "success",
                "message": "Credential captured by attacker listener",
                "id": cursor.lastrowid,
            }), 201
        return jsonify({"status": "error", "message": "Missing username or password"}), 400

    # GET: return list of captured credentials
    rows = db.execute(
        "SELECT id, username, password, source_page, user_agent, created_at FROM captured_credentials ORDER BY id DESC"
    ).fetchall()
    events = [
        {
            "id": row["id"],
            "username": row["username"],
            "password": row["password"],
            "source_page": row["source_page"],
            "user_agent": row["user_agent"],
            "created_at": str(row["created_at"]),
        }
        for row in rows
    ]
    return jsonify({"events": events, "count": len(events)})


@lab_bp.route("/lab/api/captured-credentials/clear", methods=["POST"])
def clear_captured_credentials():
    """Clear all captured logs from the demonstration listener."""
    db = get_db()
    db.execute("DELETE FROM captured_credentials")
    db.commit()
    if request.is_json:
        return jsonify({"status": "cleared", "count": 0})
    flash("Attacker demonstration logs have been cleared.", "info")
    return redirect(url_for("lab.attacker_panel"))


@lab_bp.route("/lab/reset", methods=["POST"])
def reset_laboratory():
    """Reset the database to initial demonstration state."""
    reset_db(current_app.config["DATABASE"])
    clear_results(current_app.config["DATABASE"])
    flash(
        "Laboratory database has been reset to its initial demonstration state.",
        "success",
    )
    return redirect(url_for("lab.guide"))
