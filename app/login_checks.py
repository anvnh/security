"""Run fixed authentication regression checks in an isolated Flask application."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.parse import urljoin, urlsplit

from app import create_app
from app.config import TestConfig, SCHEMA_PATH
from app.db import execute_sql_file, get_db
from app.login_demo_events import await_check, publish_check
from app.login_limits import (
    EXTENDED_FAILURE_LIMIT,
    EXTENDED_LOCK_SECONDS,
    FAILURE_LIMIT,
    TEMPORARY_LOCK_SECONDS,
    WINDOW_SECONDS,
)
from app.security import MODE_SECURE, hash_password, set_security_mode

USERNAME = "login-check-fixture"
VALID_PASSWORD = "fixture-control-password"
INVALID_PASSWORD = "fixture-known-invalid"


def _login_cases(scenario):
    checks = [
        (0, "Valid credential control", VALID_PASSWORD),
        *[(0, "Invalid credential control", INVALID_PASSWORD)] * FAILURE_LIMIT,
        (0, "Valid credential after failures", VALID_PASSWORD),
    ]
    if scenario == "extended":
        checks.extend([
            (TEMPORARY_LOCK_SECONDS, "Invalid credential after temporary expiry", INVALID_PASSWORD),
            *[(0, "Invalid credential control", INVALID_PASSWORD)]
            * (EXTENDED_FAILURE_LIMIT - FAILURE_LIMIT - 1),
            (0, "Valid credential during extended lock", VALID_PASSWORD),
            (EXTENDED_LOCK_SECONDS - 1, "One second before extended expiry", VALID_PASSWORD),
            (1, "At extended expiry", VALID_PASSWORD),
        ])
    return checks


def _homepage_status(client, response):
    """Follow only a same-origin redirect to the sandbox homepage."""
    if response.status_code != 302 or not response.location:
        return None
    origin = urlsplit(response.request.url)
    target = urlsplit(urljoin(response.request.url, response.location))
    if (target.scheme, target.netloc, target.path) != (origin.scheme, origin.netloc, "/"):
        return None
    return client.get("/").status_code


def stream_login_checks(mode, database, token, scenario="standard", delay=0):
    """Yield measured /login responses for known valid and invalid controls."""
    with TemporaryDirectory(prefix="login-check-") as directory:
        now = 0
        initial_time = now

        class IsolatedConfig(TestConfig):
            LOGIN_LOCK_CLOCK = staticmethod(lambda: now)
            LOGIN_DEMO_ALERTS_ENABLED = False
            DATABASE = Path(directory) / "checks.sqlite"

        app = create_app(IsolatedConfig, role="blog")
        with app.app_context():
            db = get_db()
            execute_sql_file(db, SCHEMA_PATH)
            db.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (USERNAME, hash_password(VALID_PASSWORD)),
            )
            db.commit()
            set_security_mode(mode)

        checks = _login_cases(scenario)
        failures = 0
        blocked = 0
        successes = 0
        total_ms = 0.0
        for attempt, (advance, label, password) in enumerate(checks, start=1):
            if not await_check(database, token, delay):
                return
            now += advance
            client = app.test_client()
            started = perf_counter()
            response = client.post(
                "/login", data={"username": USERNAME, "password": password}
            )
            elapsed_ms = (perf_counter() - started) * 1000
            total_ms += elapsed_ms
            status = response.status_code
            with client.session_transaction() as session:
                authenticated = "user_id" in session
            failures += status == 401
            blocked += status == 429
            successes += status == 302 and authenticated
            if failures + blocked + successes != attempt:
                raise RuntimeError(f"Unexpected login check response: {status}")
            homepage_status = _homepage_status(client, response) if authenticated else None
            with app.app_context():
                stored_failures = get_db().execute(
                    "SELECT COUNT(*) FROM login_failures WHERE username = ?",
                    (USERNAME,),
                ).fetchone()[0]
            lock = response.headers.get("X-Login-Lock")
            outcome = {
                302: "Accepted by isolated backend",
                401: "Invalid credentials",
                429: "Account Locked" if lock == "extended" else "Rate Limited",
            }.get(status, "Unexpected response")
            check = {
                "mode": mode,
                "scenario": scenario,
                "simulated_elapsed_seconds": now - initial_time,
                "failure_threshold": (
                    f"{FAILURE_LIMIT} in {WINDOW_SECONDS} s / "
                    f"{EXTENDED_FAILURE_LIMIT} consecutive"
                    if mode == MODE_SECURE else "Disabled"
                ),
                "label": label,
                "status": status,
                "authenticated": authenticated,
                "retry_after": response.headers.get("Retry-After"),
                "lock": lock,
                "unlock_at": response.headers.get("X-Login-Lock-Expires-At"),
                "lock_observed_at": response.headers.get("X-Login-Lock-Observed-At"),
                "lock_remaining": int(
                    response.headers.get("X-Login-Lock-Remaining", "0")
                ),
                "elapsed_ms": round(elapsed_ms, 2),
                "total_ms": round(total_ms, 2),
                "attempts": attempt,
                "failures": failures,
                "blocked": blocked,
                "successes": successes,
                "homepage_status": homepage_status,
                "stored_failures": stored_failures,
                "outcome": outcome,
            }
            completed = attempt == len(checks)
            if completed:
                if blocked:
                    check["verdict"] = "Attack Blocked"
                elif homepage_status == 200:
                    check["verdict"] = "Backend control accepted"
                else:
                    check["verdict"] = "Check Failed"
            if not publish_check(database, token, check, completed):
                return
            yield json.dumps(check) + "\n"
