"""Server-side login throttling and account lockout for Secure Mode."""

from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil
from time import time

FAILURE_LIMIT = 5
WINDOW_SECONDS = 60
TEMPORARY_LOCK_SECONDS = 60
EXTENDED_FAILURE_LIMIT = 10
EXTENDED_LOCK_SECONDS = 24 * 60 * 60

CREATE_LOGIN_FAILURES = """
CREATE TABLE IF NOT EXISTS login_failures (
    username TEXT NOT NULL,
    failed_at REAL NOT NULL
)
"""
CREATE_LOGIN_LOCKS = """
CREATE TABLE IF NOT EXISTS login_locks (
    username TEXT PRIMARY KEY,
    consecutive_failures INTEGER NOT NULL,
    lock_kind TEXT,
    unlock_at REAL
)
"""


@dataclass(frozen=True)
class LoginLock:
    kind: str
    retry_after: int


@contextmanager
def login_window(db, username, clock=None):
    """Serialize lock checks and password verification across requests."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(CREATE_LOGIN_FAILURES)
        db.execute(CREATE_LOGIN_LOCKS)
        now = (clock or time)()
        db.execute(
            "DELETE FROM login_failures WHERE failed_at <= ?",
            (now - WINDOW_SECONDS,),
        )
        db.execute(
            "DELETE FROM login_locks WHERE unlock_at <= ? "
            "AND (consecutive_failures = 0 OR lock_kind = 'extended')",
            (now,),
        )
        lock = db.execute(
            "SELECT lock_kind, unlock_at FROM login_locks "
            "WHERE username = ? AND unlock_at > ?",
            (username, now),
        ).fetchone()
        yield LoginLock(lock[0], ceil(lock[1] - now)) if lock else None


def clear_login_state(db, username):
    """Clear the rolling history, consecutive counter and active lock."""
    db.execute("DELETE FROM login_failures WHERE username = ?", (username,))
    db.execute("DELETE FROM login_locks WHERE username = ?", (username,))


def record_login_failure(db, username, account_exists, clock=None):
    """Record a rejected credential check and start any newly triggered lock."""
    now = (clock or time)()
    db.execute(
        "INSERT INTO login_failures (username, failed_at) VALUES (?, ?)",
        (username, now),
    )
    recent = db.execute(
        "SELECT COUNT(*) FROM login_failures WHERE username = ? AND failed_at > ?",
        (username, now - WINDOW_SECONDS),
    ).fetchone()[0]
    previous = db.execute(
        "SELECT consecutive_failures FROM login_locks WHERE username = ?",
        (username,),
    ).fetchone()
    consecutive = (previous[0] if previous else 0) + 1 if account_exists else 0

    lock = None
    if consecutive >= EXTENDED_FAILURE_LIMIT:
        lock = LoginLock("extended", EXTENDED_LOCK_SECONDS)
    elif recent >= FAILURE_LIMIT:
        lock = LoginLock("temporary", TEMPORARY_LOCK_SECONDS)

    if account_exists or lock:
        db.execute(
            "INSERT INTO login_locks VALUES (?, ?, ?, ?) "
            "ON CONFLICT(username) DO UPDATE SET "
            "consecutive_failures = excluded.consecutive_failures, "
            "lock_kind = excluded.lock_kind, unlock_at = excluded.unlock_at",
            (username, consecutive, lock.kind if lock else None,
             now + lock.retry_after if lock else None),
        )
    return lock


def recover_login(db, username):
    """Clear lock state for an existing account through a trusted operator."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(CREATE_LOGIN_FAILURES)
        db.execute(CREATE_LOGIN_LOCKS)
        if db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            clear_login_state(db, username)
            return True
        return False
