"""Track fixed local login checks and their latest results."""

from ipaddress import ip_address
from threading import Lock
from uuid import uuid4

from flask import request

_runs = {}
_latest = {}
_completed = {}
_lock = Lock()


def is_loopback_request():
    return bool(request.remote_addr and ip_address(request.remote_addr).is_loopback)


def begin_run(database, mode):
    token = uuid4().hex
    with _lock:
        _runs[database] = token
        _latest[database] = {
            "id": token, "mode": mode, "phase": "running", "check": None,
        }
    return token


def is_active(database, token):
    with _lock:
        return _runs.get(database) == token


def finish_run(database, token=None):
    with _lock:
        active_token = _runs.get(database)
        if active_token is None or (token is not None and active_token != token):
            return
        _runs.pop(database)
        run = _latest[database]
        if run["phase"] == "running":
            _latest[database] = {**run, "phase": "stopped"}


def publish_check(database, token, check, completed=False):
    with _lock:
        if _runs.get(database) != token:
            return False
        _latest[database] = {
            **_latest[database],
            "phase": "completed" if completed else "running",
            "check": check,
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
