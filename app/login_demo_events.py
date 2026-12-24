"""Track fixed local login checks and their latest results."""

from ipaddress import ip_address
from threading import Condition
from time import monotonic
from uuid import uuid4

from flask import request

_runs = {}
_latest = {}
_completed = {}
_lock = Condition()


def is_loopback_request():
    return bool(request.remote_addr and ip_address(request.remote_addr).is_loopback)


def begin_run(database, mode):
    token = uuid4().hex
    with _lock:
        _runs[database] = token
        _latest[database] = {
            "id": token, "mode": mode, "phase": "running", "check": None, "events": [],
        }
        _lock.notify_all()
    return token


def await_check(database, token, delay):
    """Wait before the next fixed check and honor pause or cancellation."""
    with _lock:
        deadline = monotonic() + delay
        while _runs.get(database) == token:
            if _latest[database]["phase"] == "paused":
                _lock.wait()
                deadline = monotonic() + delay
            else:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return True
                _lock.wait(remaining)
        return False


def set_paused(database, paused):
    with _lock:
        if database not in _runs:
            return False
        run = _latest[database]
        if run["phase"] not in {"running", "paused"}:
            return False
        _latest[database] = {**run, "phase": "paused" if paused else "running"}
        _lock.notify_all()
        return True


def finish_run(database, token=None):
    with _lock:
        active_token = _runs.get(database)
        if active_token is None or (token is not None and active_token != token):
            return
        _runs.pop(database)
        run = _latest[database]
        _lock.notify_all()
        if run["phase"] in {"running", "paused"}:
            _latest[database] = {**run, "phase": "stopped"}


def publish_check(database, token, check, completed=False):
    with _lock:
        if _runs.get(database) != token:
            return False
        _latest[database] = {
            **_latest[database],
            "phase": "completed" if completed else _latest[database]["phase"],
            "check": check,
            "events": [*_latest[database]["events"], check],
        }
        if check["status"] == 429:
            _latest[database]["last_block"] = check
        if completed and check["scenario"] == "standard":
            _completed.setdefault(database, {})[check["mode"]] = check
        return True


def monitor_run(database):
    with _lock:
        return _latest.get(database)


def comparison(database):
    with _lock:
        return dict(_completed.get(database, {}))


def clear_results(database):
    with _lock:
        _runs.pop(database, None)
        _latest.pop(database, None)
        _completed.pop(database, None)
        _lock.notify_all()
