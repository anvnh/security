"""Verify login credentials and apply the active login policy."""

import sqlite3
from dataclasses import dataclass

from flask import current_app

from app.db import get_db
from app.login_limits import (
    LoginLock,
    clear_login_state,
    login_window,
    record_login_failure,
)
from app.security import is_secure_mode, verify_password


@dataclass(frozen=True)
class LoginResult:
    user: sqlite3.Row | None = None
    retry_after: int = 0
    database_error: str | None = None
    lock: LoginLock | None = None


def _verify_user(user: sqlite3.Row | None, password: str) -> LoginResult:
    if user is not None and verify_password(user["password_hash"], password):
        return LoginResult(user=user)
    return LoginResult()


def authenticate(username: str, password: str) -> LoginResult:
    """Check one credential pair using the security mode stored in SQLite."""
    db = get_db()
    if is_secure_mode():
        clock = current_app.config.get("LOGIN_LOCK_CLOCK")
        with login_window(db, username, clock=clock) as lock:
            if lock:
                return LoginResult(retry_after=lock.retry_after, lock=lock)

            user = db.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            result = _verify_user(user, password)
            if result.user is not None:
                clear_login_state(db, username)
                return result
            lock = record_login_failure(
                db, username, account_exists=user is not None, clock=clock
            )
            return LoginResult(lock=lock)

    # Preserve the existing Vulnerable Mode SQL injection demonstration.
    raw_sql = (
        "SELECT id, username, password_hash FROM users "
        f"WHERE username = '{username}'"
    )
    try:
        user = db.execute(raw_sql).fetchone()
    except sqlite3.OperationalError as error:
        return LoginResult(database_error=str(error))
    return _verify_user(user, password)
